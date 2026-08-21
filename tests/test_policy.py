"""Adaptive branching — one test per row of the transition table in policy.next_action.

These run with no LLM, no network and no I/O, which is the point: the adaptive logic is a pure
function, so "how does the next question depend on the previous answer" has a test, not an
anecdote.
"""

import pytest

from backend.app.models import (
    AlignmentLevel,
    AlignmentResult,
    AnswerEvaluation,
    Area,
    QuestionMode,
    QuestionSpec,
    Terminate,
    Testability,
    Understanding,
)
from backend.app.policy import (
    OPENING_DIFFICULTY,
    PolicyState,
    TurnSummary,
    next_action,
)

AREAS = tuple(
    Area(name=n, skills=[], evidence_in_artifact=[], testability=Testability.HIGH)
    for n in ("Authentication", "Database", "Deployment")
)


def ev(quality, *, no_answer=False, key="the token is checked in middleware"):
    return AnswerEvaluation(
        answer_quality=quality,
        understanding=Understanding.PARTIAL,
        reasoning_quality=Understanding.PARTIAL,
        key_span=key,
        no_answer=no_answer,
    )


def turn(topic="Authentication", difficulty=2, mode=QuestionMode.PIVOT, quality=0.5,
         challenged=()):
    return TurnSummary(topic=topic, difficulty=difficulty, mode=mode, quality=quality,
                       no_answer=False, challenged_entities=challenged)


class TestOpening:
    def test_first_question_pivots_at_opening_difficulty(self):
        action = next_action(PolicyState(areas=AREAS))
        assert isinstance(action, QuestionSpec)
        assert action.mode is QuestionMode.PIVOT
        assert action.difficulty == OPENING_DIFFICULTY

    def test_opening_is_not_recall_level(self):
        """'What is FastAPI?' is the failure mode the brief opens with. L1 is not an entry point."""
        assert OPENING_DIFFICULTY > 1

    def test_prefers_the_most_testable_area(self):
        areas = (
            Area(name="Sparse", skills=[], evidence_in_artifact=[], testability=Testability.LOW),
            Area(name="Rich", skills=[], evidence_in_artifact=[], testability=Testability.HIGH),
        )
        assert next_action(PolicyState(areas=areas)).topic == "Rich"


class TestQualityBranching:
    def test_strong_answer_escalates(self):
        action = next_action(PolicyState(areas=AREAS, history=(turn(),)), ev(0.8))
        assert action.mode is QuestionMode.ESCALATE
        assert action.difficulty == 3

    def test_partial_answer_probes_their_own_words(self):
        action = next_action(PolicyState(areas=AREAS, history=(turn(),)), ev(0.5))
        assert action.mode is QuestionMode.PROBE
        assert action.difficulty == 2, "probing should not change difficulty"
        assert action.anchor == "the token is checked in middleware"

    def test_weak_answer_clarifies_one_level_down(self):
        action = next_action(PolicyState(areas=AREAS, history=(turn(),)), ev(0.2))
        assert action.mode is QuestionMode.CLARIFY
        assert action.difficulty == 1

    def test_difficulty_never_leaves_the_scale(self):
        top = next_action(PolicyState(areas=AREAS, history=(turn(difficulty=5),)), ev(0.9))
        assert 1 <= top.difficulty <= 5
        bottom = next_action(PolicyState(areas=AREAS, history=(turn(difficulty=1),)), ev(0.1))
        assert 1 <= bottom.difficulty <= 5


class TestNoAnswer:
    def test_no_answer_clarifies_first(self):
        action = next_action(PolicyState(areas=AREAS, history=(turn(),)), ev(0.0, no_answer=True))
        assert action.mode is QuestionMode.CLARIFY

    def test_no_answer_after_a_clarification_pivots(self):
        """One clarifier, then move on. Interrogating someone who has said they don't know is
        neither humane nor informative."""
        history = (turn(), turn(mode=QuestionMode.CLARIFY, difficulty=1, quality=0.0))
        action = next_action(PolicyState(areas=AREAS, history=history), ev(0.0, no_answer=True))
        assert action.mode is QuestionMode.PIVOT
        assert action.topic != "Authentication"


class TestChallenge:
    def test_unsupported_claim_outranks_a_strong_answer(self):
        """A fluent answer describing something not in the artifact is the case worth stopping for."""
        alignment = AlignmentResult(level=AlignmentLevel.LOW, discrepancies=["Kafka"],
                                    needs_review=True)
        action = next_action(PolicyState(areas=AREAS, history=(turn(),)), ev(0.95), alignment)
        assert action.mode is QuestionMode.CHALLENGE
        assert action.anchor == "Kafka"

    def test_the_same_entity_is_not_challenged_twice(self):
        alignment = AlignmentResult(level=AlignmentLevel.LOW, discrepancies=["Kafka"],
                                    needs_review=True)
        history = (turn(mode=QuestionMode.CHALLENGE, challenged=("Kafka",)),)
        action = next_action(PolicyState(areas=AREAS, history=history), ev(0.8), alignment)
        assert action.mode is not QuestionMode.CHALLENGE


class TestTopicBudget:
    def test_pivots_once_a_topic_has_had_its_turns(self):
        """Without this, a run of mediocre answers keeps the viva on one topic forever and
        coverage never grows — which silently caps confidence."""
        history = (turn(), turn(mode=QuestionMode.PROBE))
        action = next_action(PolicyState(areas=AREAS, history=history), ev(0.5))
        assert action.mode is QuestionMode.PIVOT
        assert action.topic != "Authentication"

    def test_pivot_difficulty_carries_the_last_signal(self):
        history = (turn(), turn(mode=QuestionMode.PROBE))
        strong = next_action(PolicyState(areas=AREAS, history=history), ev(0.9))
        weak = next_action(PolicyState(areas=AREAS, history=history), ev(0.1))
        assert strong.difficulty > weak.difficulty


class TestTermination:
    def test_thin_artifact_terminates_before_asking_anything(self):
        action = next_action(PolicyState(areas=AREAS, detail_sufficiency=0.15))
        assert isinstance(action, Terminate)
        assert action.reason == "insufficient_artifact_detail"

    def test_budget_exhausted(self):
        action = next_action(PolicyState(areas=AREAS, history=tuple(turn() for _ in range(5))),
                             ev(0.8))
        assert isinstance(action, Terminate)
        assert action.reason == "budget_exhausted"

    def test_early_stop_on_high_confidence(self):
        state = PolicyState(areas=AREAS, history=tuple(turn() for _ in range(3)), confidence=0.95)
        action = next_action(state, ev(0.8))
        assert isinstance(action, Terminate)
        assert action.reason == "confidence_reached"

    def test_high_confidence_does_not_stop_below_the_minimum(self):
        state = PolicyState(areas=AREAS, history=(turn(),), confidence=0.99)
        assert isinstance(next_action(state, ev(0.8)), QuestionSpec)


class TestDeterminism:
    def test_same_state_same_decision(self):
        state = PolicyState(areas=AREAS, history=(turn(),))
        a, b = next_action(state, ev(0.5)), next_action(state, ev(0.5))
        assert a.model_dump() == b.model_dump()

    @pytest.mark.parametrize("quality", [0.0, 0.2, 0.4, 0.5, 0.66, 0.8, 1.0])
    def test_every_quality_produces_an_action(self, quality):
        """No input silently falls through the branch table."""
        action = next_action(PolicyState(areas=AREAS, history=(turn(),)), ev(quality))
        assert isinstance(action, (QuestionSpec, Terminate))

    def test_every_spec_carries_a_reason(self):
        """The UI shows this; an unexplained decision is not much better than an LLM's."""
        action = next_action(PolicyState(areas=AREAS, history=(turn(),)), ev(0.5))
        assert action.reason


class TestArtifactSubstanceCeiling:
    """Regression from the first real-model run.

    The "refuse to run on a thin artifact" guarantee was resting entirely on the model's own
    `detail_sufficiency`. A real model gave a two-line portfolio description a comfortable score
    and the engine conducted a three-question viva about nothing. Word count cannot be talked up.
    """

    def test_a_two_line_artifact_is_capped_below_the_threshold(self):
        from backend.app.policy import artifact_substance_ceiling

        # "A personal portfolio website. Built with modern web technologies." — 9 words.
        assert artifact_substance_ceiling(9, 2) < 0.35

    def test_an_artifact_naming_no_technology_is_capped(self):
        from backend.app.policy import artifact_substance_ceiling

        assert artifact_substance_ceiling(200, 0) < 0.35

    def test_a_detailed_artifact_is_not_capped(self):
        from backend.app.policy import artifact_substance_ceiling

        assert artifact_substance_ceiling(85, 6) == 1.0

    def test_the_ceiling_terminates_the_viva(self):
        from backend.app.policy import artifact_substance_ceiling

        state = PolicyState(areas=AREAS, detail_sufficiency=artifact_substance_ceiling(9, 2))
        action = next_action(state)
        assert isinstance(action, Terminate)
        assert action.reason == "insufficient_artifact_detail"


class TestChallengeCap:
    """A candidate naming a new unsupported technology every turn got four consecutive
    challenges in a real run, and the viva never examined anything else. The discrepancies are
    already recorded and already force needs_review, so further interrogation learns nothing."""

    def test_challenges_stop_after_the_cap(self):
        from backend.app.policy import MAX_CONSECUTIVE_CHALLENGES

        alignment = AlignmentResult(level=AlignmentLevel.LOW, discrepancies=["Kafka"],
                                    needs_review=True)
        history = tuple(
            turn(mode=QuestionMode.CHALLENGE) for _ in range(MAX_CONSECUTIVE_CHALLENGES)
        )
        action = next_action(PolicyState(areas=AREAS, history=history), ev(0.5), alignment)
        assert action.mode is not QuestionMode.CHALLENGE

    def test_a_challenge_still_happens_when_under_the_cap(self):
        alignment = AlignmentResult(level=AlignmentLevel.LOW, discrepancies=["Kafka"],
                                    needs_review=True)
        action = next_action(PolicyState(areas=AREAS, history=(turn(),)), ev(0.5), alignment)
        assert action.mode is QuestionMode.CHALLENGE

    def test_the_cap_resets_after_a_non_challenge_turn(self):
        from backend.app.policy import MAX_CONSECUTIVE_CHALLENGES

        alignment = AlignmentResult(level=AlignmentLevel.LOW, discrepancies=["Redis"],
                                    needs_review=True)
        history = tuple(
            turn(mode=QuestionMode.CHALLENGE) for _ in range(MAX_CONSECUTIVE_CHALLENGES)
        ) + (turn(mode=QuestionMode.PROBE),)
        action = next_action(PolicyState(areas=AREAS, history=history), ev(0.5), alignment)
        assert action.mode is QuestionMode.CHALLENGE
