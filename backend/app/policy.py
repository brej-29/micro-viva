"""The adaptive policy — what to ask next, and when to stop.

This module is the answer to the brief's hardest discussion question: *"How do you prevent the
LLM from becoming the entire decision engine?"*

Every branch of the viva is decided here, in code, by a pure function of the session state and
the last evaluation. The model is never asked what to do next. It is handed the resulting
`QuestionSpec` and asked only to turn it into a sentence.

Consequences, all deliberate:
  * The whole control flow is testable with zero LLM calls and no network.
  * The same state always produces the same decision, so a session can be reasoned about after
    the fact.
  * "Why did it ask that?" has an answer that fits on one line — `QuestionSpec.reason`, which is
    surfaced in the UI.

This file imports nothing from the LLM layer or LangGraph, and a test asserts that it never does.
"""

from __future__ import annotations

from dataclasses import dataclass

from .models import (
    AlignmentResult,
    AnswerEvaluation,
    Area,
    QuestionMode,
    QuestionSpec,
    Terminate,
)

# Rubric bands. Single source of truth for "strong" and "weak" across the policy.
STRONG = 0.66
WEAK = 0.40

# Start at application level, not recall. "What is FastAPI?" is the failure mode the brief opens
# with, so difficulty 1 is reachable only by dropping down to it after a weak answer.
OPENING_DIFFICULTY = 2

MAX_TURNS_PER_TOPIC = 2

# No more than this many CHALLENGE questions in a row. Added after a real-model run where a
# candidate naming a different unsupported technology in every answer got four consecutive
# challenges and the viva never tested anything else. At some point a run of unsupported claims
# is itself the finding — the discrepancies are already recorded and already force needs_review,
# so continuing to interrogate them costs tokens and learns nothing new.
MAX_CONSECUTIVE_CHALLENGES = 2


def artifact_substance_ceiling(description_words: int, entity_count: int) -> float:
    """A deterministic upper bound on how testable an artifact can be claimed to be.

    The analyzer returns its own `detail_sufficiency`, and we take the MINIMUM of the two.

    Why: the whole "refuse to run on a thin artifact" guarantee was hanging on a model's
    self-assessment. A real-model run gave a two-line portfolio description a sufficiency well
    above the threshold and cheerfully conducted a three-question viva about nothing. Word count
    and entity count are crude, but they cannot be talked up — and this is exactly the class of
    decision that belongs in code rather than in a prompt.
    """
    if entity_count == 0 or description_words < 25:
        return 0.15
    if description_words < 60:
        return 0.6
    return 1.0


@dataclass(frozen=True)
class TurnSummary:
    """Just enough history for the policy. Deliberately not the full Turn model."""

    topic: str
    difficulty: int
    mode: QuestionMode
    quality: float
    no_answer: bool
    challenged_entities: tuple[str, ...] = ()


@dataclass(frozen=True)
class PolicyState:
    areas: tuple[Area, ...]
    history: tuple[TurnSummary, ...] = ()
    detail_sufficiency: float = 1.0
    confidence: float = 0.0
    min_questions: int = 3
    max_questions: int = 5
    confidence_early_stop: float = 0.85
    insufficient_detail_threshold: float = 0.35

    @property
    def asked(self) -> int:
        return len(self.history)

    @property
    def current_topic(self) -> str | None:
        return self.history[-1].topic if self.history else None

    @property
    def current_difficulty(self) -> int:
        return self.history[-1].difficulty if self.history else OPENING_DIFFICULTY

    def turns_on(self, topic: str) -> int:
        return sum(1 for t in self.history if t.topic == topic)

    def already_challenged(self, entity: str) -> bool:
        low = entity.lower()
        return any(low in (e.lower() for e in t.challenged_entities) for t in self.history)


def _clamp(d: int) -> int:
    return max(1, min(5, d))


def _untested_areas(state: PolicyState) -> list[Area]:
    tested = {t.topic for t in state.history}
    return [a for a in state.areas if a.name not in tested]


def _best_next_area(state: PolicyState) -> Area | None:
    """Highest-testability untested area. Ties broken by order, so behaviour is deterministic."""
    rank = {"high": 0, "medium": 1, "low": 2}
    candidates = _untested_areas(state)
    if not candidates:
        return None
    return sorted(candidates, key=lambda a: rank.get(a.testability.value, 3))[0]


def should_terminate(state: PolicyState) -> Terminate | None:
    """Stopping conditions, checked before any question is planned.

    Order matters: the artifact check comes first because refusing to run at all on a too-thin
    artifact (brief §16) is a different, more honest outcome than running and scoring badly.
    """
    if state.detail_sufficiency < state.insufficient_detail_threshold and state.asked == 0:
        return Terminate(
            reason="insufficient_artifact_detail",
            detail=(
                f"Artifact detail sufficiency {state.detail_sufficiency:.2f} is below the "
                f"{state.insufficient_detail_threshold:.2f} threshold — there is not enough "
                "implementation detail here to generate questions that test ownership."
            ),
        )
    if state.asked >= state.max_questions:
        return Terminate(reason="budget_exhausted",
                         detail=f"Asked the maximum of {state.max_questions} questions.")
    if state.asked >= state.min_questions and state.confidence >= state.confidence_early_stop:
        return Terminate(
            reason="confidence_reached",
            detail=(f"Confidence {state.confidence:.2f} reached the early-stop threshold after "
                    f"{state.asked} questions; further questions would not change the result."),
        )
    if state.asked >= state.min_questions and not _untested_areas(state):
        deep = all(state.turns_on(a.name) >= MAX_TURNS_PER_TOPIC for a in state.areas)
        if deep:
            return Terminate(reason="topics_exhausted",
                             detail="Every testable area of the artifact has been examined.")
    return None


def next_action(
    state: PolicyState,
    last: AnswerEvaluation | None = None,
    alignment: AlignmentResult | None = None,
) -> QuestionSpec | Terminate:
    """Decide what to test next. Never decides the wording — that is the generator's only job.

    Precedence, highest first:

    | Condition                          | Action    | Difficulty |
    |------------------------------------|-----------|------------|
    | stopping condition met             | Terminate | -          |
    | first question of the session      | PIVOT     | 2 (opening)|
    | claim not supported by artifact    | CHALLENGE | unchanged  |
    | no answer / "I don't know"         | CLARIFY,  | -1         |
    |   ...already clarified this topic  | PIVOT     | -1         |
    | topic budget spent, areas remain   | PIVOT     | ±1 by last |
    | strong answer at L5                | PIVOT     | unchanged  |
    | strong answer                      | ESCALATE  | +1         |
    | partial answer                     | PROBE     | unchanged  |
    | weak answer                        | CLARIFY,  | -1         |
    |   ...already clarified this topic  | PIVOT     | -1         |

    CHALLENGE outranks answer quality on purpose: a confident, well-reasoned answer describing
    something that is not in the artifact is exactly the case worth interrupting the flow for.
    """
    if (stop := should_terminate(state)) is not None:
        return stop

    # ---- opening question -------------------------------------------------------------
    if last is None or not state.history:
        area = _best_next_area(state) or (state.areas[0] if state.areas else None)
        if area is None:
            return Terminate(reason="insufficient_artifact_detail",
                             detail="No testable areas were derived from the artifact.")
        return QuestionSpec(
            topic=area.name,
            difficulty=OPENING_DIFFICULTY,
            mode=QuestionMode.PIVOT,
            reason=f"Opening on '{area.name}' — highest testability in the artifact.",
        )

    topic = state.current_topic or state.areas[0].name
    difficulty = state.current_difficulty

    # ---- unsupported claim outranks everything else -----------------------------------
    recent_challenges = 0
    for turn in reversed(state.history):
        if turn.mode is QuestionMode.CHALLENGE:
            recent_challenges += 1
        else:
            break

    if alignment and alignment.discrepancies and recent_challenges < MAX_CONSECUTIVE_CHALLENGES:
        fresh = [d for d in alignment.discrepancies if not state.already_challenged(d)]
        if fresh:
            return QuestionSpec(
                topic=topic,
                difficulty=difficulty,
                mode=QuestionMode.CHALLENGE,
                anchor=fresh[0],
                reason=f"'{fresh[0]}' does not appear in the artifact — asking them to locate it.",
            )

    clarified_here = any(
        t.topic == topic and t.mode is QuestionMode.CLARIFY for t in state.history
    )

    # ---- topic budget ------------------------------------------------------------------
    # A viva that spends every question on one area has not verified a capability, it has
    # verified a corner of one. Once a topic has had its turns, move on regardless of how the
    # candidate did — difficulty carries over the signal from the last answer.
    if state.turns_on(topic) >= MAX_TURNS_PER_TOPIC and _untested_areas(state):
        if last.answer_quality >= STRONG:
            delta, why = +1, f"Strong on '{topic}' — that area is established"
        elif last.answer_quality >= WEAK:
            delta, why = 0, f"'{topic}' examined without a clear result"
        else:
            delta, why = -1, f"Weak on '{topic}' — not worth a third question"
        return _pivot(state, difficulty + delta, f"{why}; moving to an untested area.")

    # ---- no answer --------------------------------------------------------------------
    if last.no_answer:
        if clarified_here:
            return _pivot(state, difficulty - 1,
                          f"No answer after a clarification on '{topic}' — moving on rather than "
                          "labouring the point.")
        return QuestionSpec(
            topic=topic, difficulty=_clamp(difficulty - 1), mode=QuestionMode.CLARIFY,
            reason=f"No answer on '{topic}' — one easier question before moving on.",
        )

    # ---- strong -----------------------------------------------------------------------
    if last.answer_quality >= STRONG:
        if difficulty >= 5 and _untested_areas(state):
            return _pivot(state, difficulty,
                          f"Strong on '{topic}' at the top of the difficulty scale — "
                          "nothing harder left to ask here.")
        return QuestionSpec(
            topic=topic, difficulty=_clamp(difficulty + 1), mode=QuestionMode.ESCALATE,
            reason=f"Strong answer on '{topic}' — escalating to L{_clamp(difficulty + 1)}.",
        )

    # ---- partial ----------------------------------------------------------------------
    if last.answer_quality >= WEAK:
        anchor = last.key_span or (last.vague_spans[0] if last.vague_spans else None)
        return QuestionSpec(
            topic=topic, difficulty=difficulty, mode=QuestionMode.PROBE, anchor=anchor,
            reason=(f"Correct but shallow on '{topic}' — probing their own phrasing "
                    f"before judging depth."),
        )

    # ---- weak -------------------------------------------------------------------------
    if clarified_here:
        return _pivot(state, difficulty - 1,
                      f"Still weak on '{topic}' after a clarification — pivoting to give them "
                      "a fair chance elsewhere.")
    return QuestionSpec(
        topic=topic, difficulty=_clamp(difficulty - 1), mode=QuestionMode.CLARIFY,
        anchor=last.key_span,
        reason=f"Weak answer on '{topic}' — dropping to L{_clamp(difficulty - 1)} to find the floor.",
    )


def _pivot(state: PolicyState, difficulty: int, reason: str) -> QuestionSpec | Terminate:
    area = _best_next_area(state)
    if area is None:
        # Nothing new to move to: stay put one level down rather than repeating a topic blindly.
        topic = state.current_topic or state.areas[0].name
        return QuestionSpec(
            topic=topic, difficulty=_clamp(difficulty), mode=QuestionMode.PROBE,
            reason="No untested areas remain — probing the current one instead.",
        )
    return QuestionSpec(
        topic=area.name, difficulty=_clamp(difficulty), mode=QuestionMode.PIVOT, reason=reason
    )
