"""The viva as a LangGraph state machine.

Why LangGraph is here at all (D3/R1) — it is load-bearing, not decorative. A micro-viva is a
human-in-the-loop workflow: the graph asks a question, then must pause mid-execution and wait an
arbitrary amount of wall-clock time for a human answer that arrives on a *separate HTTP request*,
then resume with full state intact. That is `interrupt()` + a checkpointer. Hand-rolling it means
hand-rolling resumable continuations and a state store.

What deliberately stays outside it:

  * **The decisions.** The conditional edge below delegates to `policy.next_action` — a pure,
    tested function. The branch condition is one line calling it, not logic buried in an edge.
  * **The model calls.** Nodes call our own `llm/` layer, never a LangChain model. Swapping
    provider touches one adapter and no graph code.
  * **The numbers.** `scoring.py` computes them. The graph moves data; it does not judge.

    START → analyze → decide ─┬─► ask → wait ─► evaluate ─┐
                              │                            │
                              │      (loop back to decide) ┘
                              └─► finalize → END

Graph state is plain JSON-able data, not Pydantic instances. Domain models are rehydrated at node
boundaries. That keeps checkpoints portable — a persisted session does not depend on the import
path of a class that might move — and makes the serialisation boundary explicit rather than
implicit in a library's default serialiser.
"""

from __future__ import annotations

import time
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from . import alignment, policy, prompts, scoring, settings
from .llm import roles
from .llm.client import CallLog, LLMClient
from .models import (
    AnswerEvaluation,
    Area,
    Artifact,
    Claim,
    Question,
    QuestionSpec,
    Recommendation,
    Terminate,
    TopicMap,
    VivaResult,
)


def _append(left: list, right: list) -> list:
    return (left or []) + (right or [])


class VivaGraphState(TypedDict, total=False):
    session_id: str
    artifact: dict[str, Any]
    topic_map: dict[str, Any]
    entity_index: list[str]
    turns: Annotated[list[dict[str, Any]], _append]
    pending_spec: dict[str, Any] | None
    pending_question: dict[str, Any] | None
    terminate: dict[str, Any] | None
    result: dict[str, Any] | None
    _answer: str | None
    started_at: float
    call_log: list[dict[str, Any]]


# --------------------------------------------------------------------------- helpers


def _artifact(state: VivaGraphState) -> Artifact:
    return Artifact.model_validate(state["artifact"])


def _topic_map(state: VivaGraphState) -> TopicMap:
    return TopicMap.model_validate(state["topic_map"])


def _policy_state(state: VivaGraphState) -> policy.PolicyState:
    """Project graph state onto the minimal shape the policy needs.

    The policy never sees the artifact, the transcript text or anything it should not be
    deciding on. This projection is the boundary.
    """
    tm = _topic_map(state)
    turns = state.get("turns") or []

    history = tuple(
        policy.TurnSummary(
            topic=t["spec"]["topic"],
            difficulty=t["spec"]["difficulty"],
            mode=t["spec"]["mode"],
            quality=(t.get("evaluation") or {}).get("answer_quality", 0.0),
            no_answer=(t.get("evaluation") or {}).get("no_answer", False),
            challenged_entities=tuple(
                [t["spec"]["anchor"]] if t["spec"].get("anchor") and
                t["spec"]["mode"] == "CHALLENGE" else []
            ),
        )
        for t in turns
    )

    return policy.PolicyState(
        areas=tuple(Area.model_validate(a) for a in tm.areas),
        history=history,
        detail_sufficiency=tm.detail_sufficiency,
        confidence=_confidence_so_far(state),
        min_questions=settings.MIN_QUESTIONS,
        max_questions=settings.MAX_QUESTIONS,
        confidence_early_stop=settings.CONFIDENCE_EARLY_STOP,
    )


def _turn_scores(state: VivaGraphState) -> list[scoring.TurnScore]:
    out = []
    for t in state.get("turns") or []:
        ev = t.get("evaluation") or {}
        out.append(
            scoring.TurnScore(
                difficulty=t["spec"]["difficulty"],
                quality=ev.get("answer_quality", 0.0),
                words=len((t.get("answer") or "").split()),
                no_answer=ev.get("no_answer", False),
                failed=ev.get("failed", False),
                degraded=(t.get("question") or {}).get("degraded", False),
            )
        )
    return out


def _confidence_so_far(state: VivaGraphState) -> float:
    """Confidence mid-session, so the policy can stop early once it is sure enough (D8)."""
    tm = _topic_map(state)
    turns = state.get("turns") or []
    if not turns:
        return 0.0
    return scoring.compute_confidence(
        _turn_scores(state),
        planned_questions=settings.MAX_QUESTIONS,
        topics_tested=len({t["spec"]["topic"] for t in turns}),
        topics_available=max(1, len(tm.areas)),
        artifact_sufficiency=tm.detail_sufficiency,
    )


def _transcript(state: VivaGraphState) -> str:
    lines = []
    for t in state.get("turns") or []:
        q = (t.get("question") or {}).get("text", "")
        lines.append(f"Q{t['idx']} (L{t['spec']['difficulty']}, {t['spec']['topic']}): {q}")
        lines.append(f"A{t['idx']}: {t.get('answer') or '(no answer)'}")
    return "\n".join(lines)


# ----------------------------------------------------------------------------- nodes


def build_graph(client: LLMClient, checkpointer):
    """Nodes close over the client. One graph instance per process; state lives in checkpoints."""

    def analyze(state: VivaGraphState) -> dict[str, Any]:
        log = CallLog()
        artifact = _artifact(state)
        tm = roles.analyze_artifact(client, artifact, log)
        # Include the artifact's own prose and file list: if a technology is named anywhere in
        # the artifact it IS in the artifact, regardless of whether the analyzer thought to
        # extract it. A real run flagged HDBSCAN as unsupported when the description says
        # "clustered with HDBSCAN" — the model had simply left it out of `entities`.
        index = alignment.build_index(
            artifact.skills, tm.entities, artifact.description.split(), artifact.files,
            [artifact.title],
        )
        return {
            "topic_map": tm.model_dump(mode="json"),
            "entity_index": sorted(index),
            "started_at": time.time(),
            "call_log": [c.__dict__ for c in log.calls],
        }

    def decide(state: VivaGraphState) -> dict[str, Any]:
        """The adaptive decision. All of it. Delegated to a pure function."""
        turns = state.get("turns") or []
        last_eval = None
        last_alignment = None
        if turns:
            t = turns[-1]
            if t.get("evaluation"):
                last_eval = AnswerEvaluation.model_validate(t["evaluation"])
            if t.get("alignment"):
                from .models import AlignmentResult

                last_alignment = AlignmentResult.model_validate(t["alignment"])

        action = policy.next_action(_policy_state(state), last_eval, last_alignment)

        if isinstance(action, Terminate):
            return {"terminate": action.model_dump(mode="json"), "pending_spec": None}
        return {"pending_spec": action.model_dump(mode="json"), "terminate": None}

    def ask(state: VivaGraphState) -> dict[str, Any]:
        """Word the question the policy asked for. Separate node from `wait` on purpose: a node
        containing an interrupt re-executes from the top on resume, which would duplicate the
        model call if generation lived here."""
        spec = QuestionSpec.model_validate(state["pending_spec"])
        turns = state.get("turns") or []
        previous = ""
        if turns:
            t = turns[-1]
            previous = (f"Q: {(t.get('question') or {}).get('text','')}\n"
                        f"A: {t.get('answer') or '(no answer)'}")
        log = CallLog()
        question = roles.generate_question(client, spec, _artifact(state), previous, log)
        return {
            "pending_question": question.model_dump(mode="json"),
            "call_log": (state.get("call_log") or []) + [c.__dict__ for c in log.calls],
        }

    def wait(state: VivaGraphState) -> dict[str, Any]:
        """Pause the graph until a human answer arrives on another request. Body is only the
        interrupt, so re-execution on resume costs nothing."""
        answer = interrupt({
            "question": state["pending_question"],
            "spec": state["pending_spec"],
            "index": len(state.get("turns") or []) + 1,
        })
        return {"_answer": answer}

    def evaluate(state: VivaGraphState) -> dict[str, Any]:
        started = time.perf_counter()
        log = CallLog()
        artifact = _artifact(state)
        question = Question.model_validate(state["pending_question"])
        spec = QuestionSpec.model_validate(state["pending_spec"])
        answer = state.get("_answer") or ""

        evaluation = roles.evaluate_answer(client, question, answer, artifact, log)

        # The model extracted the claims; code decides whether the artifact supports them.
        index = set(state.get("entity_index") or [])
        semantic = _semantic_matcher()
        resolved, align_result = alignment.align(
            [Claim(text=c.text, entities=c.entities) for c in evaluation.claims], index, semantic
        )
        evaluation = evaluation.model_copy(update={"claims": resolved})

        turn = {
            "idx": len(state.get("turns") or []) + 1,
            "spec": state["pending_spec"],
            "question": state["pending_question"],
            "answer": answer,
            "evaluation": evaluation.model_dump(mode="json"),
            "alignment": align_result.model_dump(mode="json"),
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }
        return {
            "turns": [turn],
            "pending_question": None,
            "_answer": None,
            "call_log": (state.get("call_log") or []) + [c.__dict__ for c in log.calls],
        }

    def finalize(state: VivaGraphState) -> dict[str, Any]:
        from .models import AlignmentResult

        tm = _topic_map(state)
        artifact = _artifact(state)
        turns = state.get("turns") or []
        term = state.get("terminate") or {}

        scores = _turn_scores(state)
        score = scoring.compute_score(scores)
        confidence = scoring.compute_confidence(
            scores,
            planned_questions=max(settings.MIN_QUESTIONS, len(turns)) or settings.MIN_QUESTIONS,
            topics_tested=len({t["spec"]["topic"] for t in turns}),
            topics_available=max(1, len(tm.areas)),
            artifact_sufficiency=tm.detail_sufficiency,
        )

        levels = [AlignmentResult.model_validate(t["alignment"]).level
                  for t in turns if t.get("alignment")]
        overall_alignment = scoring.alignment_overall(levels)
        discrepancies = sorted({
            d for t in turns if t.get("alignment")
            for d in AlignmentResult.model_validate(t["alignment"]).discrepancies
        })

        topics = [t["spec"]["topic"] for t in turns]
        seen: list[str] = []
        for x in topics:
            if x not in seen:
                seen.append(x)

        recommendation = scoring.recommend(
            score, confidence,
            has_discrepancies=bool(discrepancies),
            terminated_reason=term.get("reason"),
        )
        capability = scoring.capability_name(seen or [a.name for a in tm.areas])

        if turns:
            log = CallLog()
            explanation, needs_evidence = roles.write_report(
                client,
                capability=capability, score=score, confidence=confidence,
                alignment=overall_alignment.value,
                max_difficulty=max((t["spec"]["difficulty"] for t in turns), default=0),
                discrepancies=discrepancies,
                ai_usage=artifact.ai_usage_mode.value,
                transcript=_transcript(state), log=log,
            )
            extra_calls = [c.__dict__ for c in log.calls]
        else:
            explanation = term.get("detail") or "The viva could not be conducted."
            needs_evidence = [a.name for a in tm.areas]
            extra_calls = []

        untested = [a.name for a in tm.areas if a.name not in seen]
        result = VivaResult(
            session_id=state["session_id"],
            capability=capability,
            score=score,
            confidence=confidence,
            evidence_alignment=overall_alignment,
            max_difficulty_reached=max((t["spec"]["difficulty"] for t in turns), default=0),
            technical_reasoning=scoring.band(score),
            artifact_understanding=scoring.band(score),
            recommendation=recommendation,
            skills_verified=seen if recommendation in
            (Recommendation.V3, Recommendation.V2) else [],
            areas_needing_evidence=sorted({*needs_evidence, *untested}),
            discrepancies=discrepancies,
            ai_usage_mode=artifact.ai_usage_mode,
            ai_fluency_signal=scoring.ai_fluency(artifact.ai_usage_mode, score, confidence),
            explanation=explanation,
            questions_asked=len(turns),
            degraded_turns=sum(1 for s in scores if s.degraded or s.failed),
            duration_s=round(time.time() - state.get("started_at", time.time()), 1),
            model_version=settings.model_version(),
            prompt_versions=dict(prompts.VERSIONS),
            terminated_reason=term.get("reason"),
        )
        return {
            "result": result.model_dump(mode="json"),
            "call_log": (state.get("call_log") or []) + extra_calls,
        }

    def route(state: VivaGraphState) -> str:
        """One line, delegating to a tested pure function's output. The adaptive branch is not
        hidden in here — `decide` already made the call; this only reads the verdict."""
        return "finalize" if state.get("terminate") else "ask"

    g = StateGraph(VivaGraphState)
    g.add_node("analyze", analyze)
    g.add_node("decide", decide)
    g.add_node("ask", ask)
    g.add_node("wait", wait)
    g.add_node("evaluate", evaluate)
    g.add_node("finalize", finalize)

    g.add_edge(START, "analyze")
    g.add_edge("analyze", "decide")
    g.add_conditional_edges("decide", route, {"ask": "ask", "finalize": "finalize"})
    g.add_edge("ask", "wait")
    g.add_edge("wait", "evaluate")
    g.add_edge("evaluate", "decide")
    g.add_edge("finalize", END)

    return g.compile(checkpointer=checkpointer)


def _semantic_matcher():
    """Tier 3 of the alignment cascade (R4). Off by default; degrades to tiers 1-2 on any error."""
    if not settings.ALIGNMENT_SEMANTIC:
        return None
    try:
        from .llm.semantic import GeminiSemanticMatcher

        return GeminiSemanticMatcher()
    except Exception:
        return None
