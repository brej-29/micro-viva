"""Scoring — pure functions, every constant in one place.

The central design decision (D7):

    score      = how well they demonstrated the capability
    confidence = how sure we are that we actually measured it

**These are computed from different inputs and never from each other.** A candidate who gives
three excellent answers and then abandons the session gets a high score with low confidence, and
the system reports both. A system that cannot express that has only one way to describe a thin
viva — as a bad one — which is how you manufacture certainty from weak evidence, exactly what the
brief forbids.

Everything here is deterministic and unit-tested. No number on the final report is authored by a
model; the model writes the prose explanation and nothing else.

The constants below are a reasoned heuristic calibrated against the five evaluation scenarios —
not a model validated against human raters. That distinction is stated plainly in the README,
because claiming otherwise would be the same overreach this engine is built to detect.
"""

from __future__ import annotations

from dataclasses import dataclass

from .models import (
    AIFluency,
    AIUsageMode,
    AlignmentLevel,
    Recommendation,
    Understanding,
)

# --- score -----------------------------------------------------------------------------
# A question at L4 probes more than one at L1, so it carries more weight in the average.
# Linear in difficulty: simple, monotonic, and easy to defend out loud.
DIFFICULTY_WEIGHT = {1: 1.0, 2: 2.0, 3: 3.0, 4: 4.0, 5: 5.0}

# --- confidence ------------------------------------------------------------------------
CONF_WEIGHTS = {
    "answered": 0.30,      # did we get enough turns to judge anything?
    "coverage": 0.25,      # did we test breadth, or hammer one topic?
    "artifact": 0.20,      # was there enough in the artifact to test against?
    "substance": 0.25,     # were the answers substantive enough to grade?
}
DEGRADED_TURN_PENALTY = 0.12   # per turn where the LLM failed and we fell back
FAILED_EVAL_PENALTY = 0.18     # per turn we could not grade at all
SUBSTANCE_FULL_WORDS = 45      # words at which an answer counts as fully substantive

# --- recommendation thresholds ---------------------------------------------------------
MIN_CONFIDENCE_TO_RECOMMEND = 0.40
V3_SCORE, V3_CONFIDENCE = 0.70, 0.65
V2_SCORE, V2_CONFIDENCE = 0.50, 0.50


@dataclass(frozen=True)
class TurnScore:
    """The scoreable facts about one turn. Built by the orchestrator from a Turn."""

    difficulty: int
    quality: float
    words: int
    no_answer: bool = False
    failed: bool = False
    degraded: bool = False


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def compute_score(turns: list[TurnScore]) -> float:
    """Difficulty-weighted mean of answer quality.

    Turns that were never answered, or that the evaluator could not grade, are **excluded**
    rather than scored zero. Not answering is not the same as answering badly, and pretending
    otherwise would let a session's length distort what the score is supposed to mean. The cost
    of skipping questions lands on confidence instead, which is where it belongs.
    """
    scoreable = [t for t in turns if not t.no_answer and not t.failed]
    if not scoreable:
        return 0.0
    weights = [DIFFICULTY_WEIGHT.get(t.difficulty, float(t.difficulty)) for t in scoreable]
    return _clamp01(
        sum(t.quality * w for t, w in zip(scoreable, weights)) / sum(weights)
    )


def compute_confidence(
    turns: list[TurnScore],
    *,
    planned_questions: int,
    topics_tested: int,
    topics_available: int,
    artifact_sufficiency: float,
) -> float:
    """How much we trust the score. Shares no inputs with compute_score() except the turn list.

    Note what is absent: answer *quality* never enters this calculation. Confidence is about
    whether the measurement was adequate, not whether the candidate did well.
    """
    if planned_questions <= 0:
        return 0.0

    answered = [t for t in turns if not t.no_answer and not t.failed]

    answered_ratio = _clamp01(len(answered) / planned_questions)
    coverage = _clamp01(topics_tested / topics_available) if topics_available else 0.0
    artifact = _clamp01(artifact_sufficiency)
    # Averaged over ALL turns, not just answered ones: a session where three questions went
    # unanswered gave us less material to judge, and that must show up here. Averaging over
    # answered turns alone would let two wordy answers hide three silences.
    substance = (
        sum(_clamp01(t.words / SUBSTANCE_FULL_WORDS) for t in answered) / len(turns)
        if turns else 0.0
    )

    base = (
        CONF_WEIGHTS["answered"] * answered_ratio
        + CONF_WEIGHTS["coverage"] * coverage
        + CONF_WEIGHTS["artifact"] * artifact
        + CONF_WEIGHTS["substance"] * substance
    )

    # Every degradation reduces confidence. The system is allowed to know less; it is never
    # allowed to pretend it knows more (D14).
    penalty = (
        DEGRADED_TURN_PENALTY * sum(1 for t in turns if t.degraded)
        + FAILED_EVAL_PENALTY * sum(1 for t in turns if t.failed)
    )
    return _clamp01(base - penalty)


def recommend(
    score: float,
    confidence: float,
    *,
    has_discrepancies: bool,
    terminated_reason: str | None = None,
) -> Recommendation:
    """Reads BOTH numbers. A high score with low confidence is not a recommendation."""
    if terminated_reason == "insufficient_artifact_detail":
        return Recommendation.INSUFFICIENT
    if confidence < MIN_CONFIDENCE_TO_RECOMMEND:
        return Recommendation.INSUFFICIENT
    if has_discrepancies:
        # Something was claimed that the artifact does not show. A human decides, not this engine.
        return Recommendation.NEEDS_REVIEW
    if score >= V3_SCORE and confidence >= V3_CONFIDENCE:
        return Recommendation.V3
    if score >= V2_SCORE and confidence >= V2_CONFIDENCE:
        return Recommendation.V2
    return Recommendation.NEEDS_REVIEW


def band(value: float) -> Understanding:
    """Shared 0-1 → weak/partial/strong mapping so the report bands match the policy bands."""
    if value >= 0.66:
        return Understanding.STRONG
    if value >= 0.40:
        return Understanding.PARTIAL
    return Understanding.WEAK


def ai_fluency(mode: AIUsageMode, score: float, confidence: float) -> AIFluency:
    """Descriptive provenance signal (D16). Never subtracts from the score — it is not an input
    to compute_score() or compute_recommendation(), and it cannot be.

    The product idea: heavy declared AI use plus a strong viva is evidence of AI *fluency* — the
    candidate directed a tool and understands the result. That is a capability, not a deduction.
    """
    if mode is AIUsageMode.UNSPECIFIED:
        return AIFluency.NOT_APPLICABLE
    if confidence < MIN_CONFIDENCE_TO_RECOMMEND:
        return AIFluency.UNCLEAR
    if mode in (AIUsageMode.GENERATED, AIUsageMode.DEPENDENT):
        if score >= V3_SCORE:
            return AIFluency.HIGH
        return AIFluency.MODERATE if score >= V2_SCORE else AIFluency.UNCLEAR
    return AIFluency.HIGH if score >= V3_SCORE else AIFluency.MODERATE


def alignment_overall(levels: list[AlignmentLevel]) -> AlignmentLevel:
    """One low turn drags the whole viva down: an unsupported claim is not averaged away."""
    if not levels:
        return AlignmentLevel.MEDIUM
    if any(l is AlignmentLevel.LOW for l in levels):
        return AlignmentLevel.LOW
    if all(l is AlignmentLevel.HIGH for l in levels):
        return AlignmentLevel.HIGH
    return AlignmentLevel.MEDIUM


def capability_name(area_names: list[str]) -> str:
    """Human label for what was verified, derived from the areas actually examined."""
    if not area_names:
        return "General Software Engineering"
    if len(area_names) == 1:
        return area_names[0]
    return f"{area_names[0]} & {area_names[1]}" if len(area_names) == 2 else \
        f"{area_names[0]}, {area_names[1]} +{len(area_names) - 2} more"
