"""The four specialist LLM roles.

Four narrow roles rather than one prompt (D11), because they have different failure modes,
different output schemas and different quality requirements — the evaluator needs the stronger
model, the question-wordsmith does not. Isolating them means one failing degrades one thing.

They are **roles, not agents**: none of them decides what happens next. That is `policy.py`.

Each role owns its own degradation (D14). This is where "handled" is given a meaning beyond
"returned a 500":

    analyzer   → derive areas from the declared skills instead. Degraded, still usable.
    generator  → emit a templated question built from the topic and difficulty. Still
                 artifact-scoped, just not artifact-worded. The viva continues.
    evaluator  → mark the turn `failed`. It is excluded from the score and cuts confidence.
                 A score is never invented for a turn we could not grade.
    reporter   → template the explanation from the numbers that were already computed.

The through-line: **the system is allowed to know less; it is never allowed to make things up.**
Every degradation lands on confidence, which is a first-class output.
"""

from __future__ import annotations

import logging

from pydantic import BaseModel, Field

from .. import policy, prompts, settings
from ..models import (
    AnswerEvaluation,
    ExtractedProject,
    Area,
    Artifact,
    Question,
    QuestionMode,
    QuestionSpec,
    Testability,
    TopicMap,
    Understanding,
)
from .client import (
    CallLog,
    LLMClient,
    LLMInvalidOutput,
    LLMTimeout,
    LLMUnavailable,
    call_structured,
)

log_ = logging.getLogger("microviva.roles")

# Degrading is correct; degrading *silently* is not. Without this, a deployment with a bad key
# or an empty billing account looks healthy: every call fails, every role falls back, and the
# viva still returns a plausible result built entirely from templates.
DEGRADE_MSG = "%s degraded to fallback: %s"

# Schemas the models are asked to fill. Kept separate from the domain models where the model is
# not allowed to supply every field — the evaluator, for instance, must not set artifact_support.


class _RawQuestion(BaseModel):
    text: str = Field(min_length=10)
    topic: str = ""
    difficulty: int = 2
    targets_skill: str = ""
    rationale: str = ""


class _RawClaim(BaseModel):
    text: str
    entities: list[str] = Field(default_factory=list)


class _RawEvaluation(BaseModel):
    answer_quality: float = Field(ge=0.0, le=1.0)
    understanding: Understanding
    reasoning_quality: Understanding
    claims: list[_RawClaim] = Field(default_factory=list)
    vague_spans: list[str] = Field(default_factory=list)
    key_span: str | None = None
    follow_up_required: bool = False
    no_answer: bool = False


class _RawReport(BaseModel):
    explanation: str = ""
    areas_needing_evidence: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------- extractor


class _RawProjects(BaseModel):
    projects: list[ExtractedProject] = Field(default_factory=list)


def extract_projects(
    client: LLMClient, text: str, log: CallLog | None = None
) -> tuple[list[ExtractedProject], bool]:
    """Pull candidate projects out of a CV or portfolio text.

    Returns (projects, degraded). Unlike the other roles there is no useful fallback: guessing at
    what someone's CV contains would seed a viva with invented projects, and the whole system is
    built on not doing that. So a failure returns nothing and the UI offers the manual form —
    which is the honest degradation for an intake step.
    """
    try:
        raw = call_structured(
            client, role="extractor", prompt=prompts.extractor(text),
            schema=_RawProjects, log=log,
        )
    except (LLMTimeout, LLMUnavailable, LLMInvalidOutput) as exc:
        log_.warning(DEGRADE_MSG, "extractor", exc)
        return [], True

    # Drop anything with nothing to examine. A viva against a one-line project is the case the
    # engine already refuses at /start; catching it here saves the user a dead end.
    keep = [p for p in raw.projects if len(p.description.split()) >= 12]
    return keep[:6], False


# ---------------------------------------------------------------------------- analyzer

# Coarse mapping used only when the analyzer call fails. Enough to keep a viva running.
_SKILL_AREAS: dict[str, str] = {
    "fastapi": "API Architecture", "flask": "API Architecture", "django": "API Architecture",
    "express": "API Architecture", "rest": "API Architecture", "graphql": "API Architecture",
    "jwt": "Authentication", "oauth": "Authentication", "auth0": "Authentication",
    "postgresql": "Database", "postgres": "Database", "mysql": "Database",
    "mongodb": "Database", "sqlite": "Database", "sqlalchemy": "Database",
    "react": "Frontend", "vue": "Frontend", "angular": "Frontend", "typescript": "Frontend",
    "docker": "Deployment", "kubernetes": "Deployment", "aws": "Deployment", "nginx": "Deployment",
    "redis": "Caching & Messaging", "kafka": "Caching & Messaging", "celery": "Caching & Messaging",
}


def _fallback_topic_map(artifact: Artifact) -> TopicMap:
    grouped: dict[str, list[str]] = {}
    for skill in artifact.skills:
        area = _SKILL_AREAS.get(skill.strip().lower(), "General Implementation")
        grouped.setdefault(area, []).append(skill)
    if not grouped:
        grouped = {"General Implementation": []}
    return TopicMap(
        areas=[
            Area(name=name, skills=skills, evidence_in_artifact=skills,
                 testability=Testability.MEDIUM if skills else Testability.LOW)
            for name, skills in grouped.items()
        ],
        # Deliberately conservative: we could not analyse the artifact, so we do not claim it is
        # rich. This flows straight into a lower confidence on the final result.
        detail_sufficiency=0.5,
        testable_claims=[],
        entities=list(artifact.skills),
        degraded=True,
    )


def analyze_artifact(client: LLMClient, artifact: Artifact, log: CallLog | None = None) -> TopicMap:
    try:
        tm = call_structured(
            client, role="analyzer", prompt=prompts.analyzer(artifact),
            schema=TopicMap, log=log,
        )
    except (LLMTimeout, LLMUnavailable, LLMInvalidOutput) as exc:
        log_.warning(DEGRADE_MSG, "analyzer", exc)
        tm = _fallback_topic_map(artifact)

    # Applied to BOTH paths. An earlier version capped only the successful one, so whenever the
    # analyzer degraded the fallback's optimistic 0.5 went through unchecked — and a two-line
    # artifact got a three-question viva. A guarantee that only holds on the happy path is not a
    # guarantee.
    tm.entities = sorted({*tm.entities, *artifact.skills})
    tm.detail_sufficiency = min(
        tm.detail_sufficiency,
        policy.artifact_substance_ceiling(len(artifact.description.split()), len(tm.entities)),
    )
    return tm


# ------------------------------------------------------------------- question generator

_TEMPLATES: dict[QuestionMode, str] = {
    QuestionMode.PIVOT:
        "Walk me through how you implemented {topic} in this project, and why you did it that way.",
    QuestionMode.PROBE:
        "You mentioned \"{anchor}\". Take me through exactly how that works in your code.",
    QuestionMode.ESCALATE:
        "For {topic} in this project — what would break first under significantly heavier load, "
        "and what would you change to handle it?",
    QuestionMode.CLARIFY:
        "Let's take a step back. In your own words, what does {topic} do in this project?",
    QuestionMode.CHALLENGE:
        "You mentioned \"{anchor}\", which I could not find described in the artifact. "
        "Where does that live in your project?",
}


def _fallback_question(spec: QuestionSpec) -> Question:
    text = _TEMPLATES[spec.mode].format(topic=spec.topic, anchor=spec.anchor or "that")
    return Question(
        text=text, topic=spec.topic, difficulty=spec.difficulty, targets_skill=spec.topic,
        rationale=f"Templated fallback ({spec.mode.value}) — the generator call failed.",
        degraded=True,
    )


def generate_question(
    client: LLMClient,
    spec: QuestionSpec,
    artifact: Artifact,
    previous_qa: str = "",
    log: CallLog | None = None,
) -> Question:
    try:
        raw = call_structured(
            client, role="question_generator",
            prompt=prompts.question_generator(spec, artifact, previous_qa),
            schema=_RawQuestion, log=log,
        )
    except (LLMTimeout, LLMUnavailable, LLMInvalidOutput) as exc:
        log_.warning(DEGRADE_MSG, "question_generator", exc)
        return _fallback_question(spec)

    # Topic and difficulty come from the policy, not the model. If the model returned different
    # values it does not get to overrule the decision that was already made.
    return Question(
        text=raw.text,
        topic=spec.topic,
        difficulty=spec.difficulty,
        targets_skill=raw.targets_skill or spec.topic,
        rationale=raw.rationale,
        degraded=False,
    )


# ---------------------------------------------------------------------------- evaluator

_NO_ANSWER_MARKERS = ("i don't know", "i dont know", "no idea", "not sure", "skip", "pass", "n/a")


def _is_no_answer(answer: str) -> bool:
    stripped = answer.strip().lower()
    if len(stripped) < 3:
        return True
    return len(stripped.split()) <= 6 and any(m in stripped for m in _NO_ANSWER_MARKERS)


def evaluate_answer(
    client: LLMClient,
    question: Question,
    answer: str,
    artifact: Artifact,
    log: CallLog | None = None,
) -> AnswerEvaluation:
    # Caught before the call: an empty answer is not a grading problem and does not need a model
    # to notice it. Also saves a round trip on the most common degenerate input (D15).
    if _is_no_answer(answer):
        return AnswerEvaluation(
            answer_quality=0.0,
            understanding=Understanding.WEAK,
            reasoning_quality=Understanding.WEAK,
            no_answer=True,
        )

    try:
        raw = call_structured(
            client, role="answer_evaluator",
            prompt=prompts.answer_evaluator(question, answer, artifact),
            schema=_RawEvaluation, log=log,
        )
    except (LLMTimeout, LLMUnavailable, LLMInvalidOutput) as exc:
        log_.warning(DEGRADE_MSG, "answer_evaluator", exc)
        # No score is invented. The turn is excluded from the score and confidence drops.
        return AnswerEvaluation(
            answer_quality=0.0,
            understanding=Understanding.WEAK,
            reasoning_quality=Understanding.WEAK,
            failed=True,
        )

    return AnswerEvaluation(
        answer_quality=raw.answer_quality,
        understanding=raw.understanding,
        reasoning_quality=raw.reasoning_quality,
        # artifact_support is left at its default here on purpose — alignment.py fills it in.
        claims=[{"text": c.text, "entities": c.entities} for c in raw.claims],
        vague_spans=raw.vague_spans,
        key_span=raw.key_span,
        follow_up_required=raw.follow_up_required,
        no_answer=raw.no_answer,
    )


# ----------------------------------------------------------------------------- reporter


def write_report(
    client: LLMClient,
    *,
    capability: str,
    score: float,
    confidence: float,
    alignment: str,
    max_difficulty: int,
    discrepancies: list[str],
    ai_usage: str,
    transcript: str,
    log: CallLog | None = None,
) -> tuple[str, list[str]]:
    try:
        raw = call_structured(
            client, role="reporter",
            prompt=prompts.reporter(
                capability=capability, score=score, confidence=confidence, alignment=alignment,
                max_difficulty=max_difficulty, discrepancies=discrepancies, ai_usage=ai_usage,
                transcript=transcript,
            ),
            schema=_RawReport, log=log,
        )
    except (LLMTimeout, LLMUnavailable, LLMInvalidOutput) as exc:
        log_.warning(DEGRADE_MSG, "reporter", exc)
        return (
            f"Verification of {capability} completed with a score of {score:.2f} at "
            f"{confidence:.2f} confidence, reaching difficulty L{max_difficulty}. "
            f"Evidence alignment was {alignment}."
            + (f" Claims requiring review: {', '.join(discrepancies)}." if discrepancies else "")
            + " (Narrative generation was unavailable; this summary is generated from the "
              "computed values.)",
            discrepancies,
        )
    return raw.explanation, raw.areas_needing_evidence


PROMPT_VERSIONS = dict(prompts.VERSIONS)
MODEL_VERSION = settings.model_version
