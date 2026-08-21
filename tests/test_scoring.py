"""Scoring — and specifically, that score and confidence are genuinely independent.

If a single test in this file matters most, it is
`test_strong_answers_then_abandonment_gives_high_score_low_confidence`. That behaviour is the
design decision the whole result model rests on.
"""

from backend.app.models import AIFluency, AIUsageMode, AlignmentLevel, Recommendation
from backend.app.scoring import (
    TurnScore,
    ai_fluency,
    alignment_overall,
    band,
    capability_name,
    compute_confidence,
    compute_score,
    recommend,
)


def ts(difficulty=3, quality=0.7, words=50, **kw):
    return TurnScore(difficulty=difficulty, quality=quality, words=words, **kw)


CONF = dict(planned_questions=5, topics_tested=3, topics_available=4, artifact_sufficiency=0.9)


class TestScore:
    def test_empty_session_scores_zero(self):
        assert compute_score([]) == 0.0

    def test_difficulty_weighting(self):
        """A strong L5 answer must outweigh a strong L1 answer paired with a weak one."""
        hard_good = compute_score([ts(difficulty=5, quality=0.9), ts(difficulty=1, quality=0.1)])
        easy_good = compute_score([ts(difficulty=1, quality=0.9), ts(difficulty=5, quality=0.1)])
        assert hard_good > easy_good

    def test_unanswered_turns_are_excluded_not_zeroed(self):
        """Not answering is not the same as answering badly; the cost lands on confidence."""
        answered_only = compute_score([ts(quality=0.8)])
        with_skip = compute_score([ts(quality=0.8), ts(quality=0.0, no_answer=True)])
        assert answered_only == with_skip

    def test_failed_evaluations_are_excluded(self):
        """A turn we could not grade never gets an invented score."""
        assert compute_score([ts(quality=0.8), ts(quality=0.0, failed=True)]) == \
            compute_score([ts(quality=0.8)])

    def test_all_turns_unscoreable_is_zero_not_an_error(self):
        assert compute_score([ts(no_answer=True), ts(failed=True)]) == 0.0

    def test_stays_in_range(self):
        assert 0.0 <= compute_score([ts(quality=1.0), ts(quality=0.0)]) <= 1.0


class TestConfidence:
    def test_more_answers_raises_confidence(self):
        one = compute_confidence([ts()], **CONF)
        four = compute_confidence([ts()] * 4, **CONF)
        assert four > one

    def test_broader_coverage_raises_confidence(self):
        narrow = compute_confidence([ts()] * 3, planned_questions=5, topics_tested=1,
                                    topics_available=5, artifact_sufficiency=0.9)
        broad = compute_confidence([ts()] * 3, planned_questions=5, topics_tested=4,
                                   topics_available=5, artifact_sufficiency=0.9)
        assert broad > narrow

    def test_thin_artifact_lowers_confidence(self):
        rich = compute_confidence([ts()] * 3, planned_questions=5, topics_tested=2,
                                  topics_available=3, artifact_sufficiency=1.0)
        thin = compute_confidence([ts()] * 3, planned_questions=5, topics_tested=2,
                                  topics_available=3, artifact_sufficiency=0.1)
        assert rich > thin

    def test_degraded_turns_lower_confidence(self):
        clean = compute_confidence([ts()] * 3, **CONF)
        degraded = compute_confidence([ts(), ts(), ts(degraded=True)], **CONF)
        assert clean > degraded

    def test_failed_evaluations_lower_confidence(self):
        clean = compute_confidence([ts()] * 3, **CONF)
        failed = compute_confidence([ts(), ts(), ts(failed=True)], **CONF)
        assert clean > failed

    def test_answer_quality_does_not_affect_confidence(self):
        """Confidence measures whether the measurement was adequate, not how well they did."""
        good = compute_confidence([ts(quality=0.95)] * 3, **CONF)
        bad = compute_confidence([ts(quality=0.05)] * 3, **CONF)
        assert good == bad

    def test_terse_answers_lower_confidence(self):
        wordy = compute_confidence([ts(words=60)] * 3, **CONF)
        terse = compute_confidence([ts(words=4)] * 3, **CONF)
        assert wordy > terse


class TestIndependence:
    def test_strong_answers_then_abandonment_gives_high_score_low_confidence(self):
        """The design decision the whole result model rests on (D7).

        Three excellent answers, then the candidate walks away. The score should reflect what
        they demonstrated; the confidence should reflect that we barely measured them. A system
        that cannot express this has to call a thin viva a bad one.
        """
        turns = [ts(quality=0.9, words=60)] * 2 + [ts(quality=0.0, words=0, no_answer=True)] * 3
        score = compute_score(turns)
        confidence = compute_confidence(turns, planned_questions=5, topics_tested=1,
                                        topics_available=5, artifact_sufficiency=0.6)
        assert score >= 0.85, "what they showed was strong"
        assert confidence < 0.5, "but we did not measure enough of them to be sure"


class TestRecommendation:
    def test_low_confidence_blocks_any_recommendation(self):
        assert recommend(0.95, 0.20, has_discrepancies=False) is Recommendation.INSUFFICIENT

    def test_discrepancies_force_human_review(self):
        assert recommend(0.9, 0.9, has_discrepancies=True) is Recommendation.NEEDS_REVIEW

    def test_thin_artifact_is_insufficient_regardless_of_score(self):
        assert recommend(0.9, 0.9, has_discrepancies=False,
                         terminated_reason="insufficient_artifact_detail") \
            is Recommendation.INSUFFICIENT

    def test_strong_and_confident_is_v3(self):
        assert recommend(0.85, 0.8, has_discrepancies=False) is Recommendation.V3

    def test_moderate_is_v2(self):
        assert recommend(0.6, 0.6, has_discrepancies=False) is Recommendation.V2

    def test_reads_both_numbers_not_just_the_score(self):
        assert recommend(0.9, 0.55, has_discrepancies=False) is not Recommendation.V3


class TestAIProvenance:
    def test_ai_generated_plus_strong_viva_is_high_fluency(self):
        """Declared AI use plus a strong defence is a capability, not a deduction."""
        assert ai_fluency(AIUsageMode.GENERATED, 0.85, 0.8) is AIFluency.HIGH

    def test_ai_use_never_changes_the_score(self):
        """Structural, not behavioural: ai_usage is not an argument to compute_score at all."""
        import inspect

        assert "ai" not in inspect.signature(compute_score).parameters

    def test_unspecified_is_not_applicable(self):
        assert ai_fluency(AIUsageMode.UNSPECIFIED, 0.9, 0.9) is AIFluency.NOT_APPLICABLE

    def test_low_confidence_makes_the_signal_unclear(self):
        assert ai_fluency(AIUsageMode.GENERATED, 0.9, 0.1) is AIFluency.UNCLEAR


class TestHelpers:
    def test_one_low_turn_drags_overall_alignment_low(self):
        assert alignment_overall([AlignmentLevel.HIGH, AlignmentLevel.HIGH,
                                  AlignmentLevel.LOW]) is AlignmentLevel.LOW

    def test_no_turns_is_medium_not_high(self):
        assert alignment_overall([]) is AlignmentLevel.MEDIUM

    def test_bands_match_the_policy_thresholds(self):
        from backend.app.policy import STRONG, WEAK

        assert band(STRONG).value == "strong"
        assert band(WEAK).value == "partial"
        assert band(WEAK - 0.01).value == "weak"

    def test_capability_name_handles_zero_one_and_many(self):
        assert capability_name([])
        assert capability_name(["Database"]) == "Database"
        assert "&" in capability_name(["Database", "Auth"])
        assert "+1 more" in capability_name(["A", "B", "C"])
