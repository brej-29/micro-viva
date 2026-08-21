"""Domain and API schemas.

These Pydantic models are the trust boundary: nothing reaches the rest of the system without
passing through one of them, including LLM output (D2 — we prompt-and-parse, so validation here
is the only thing standing between a malformed model response and the data model).
"""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

# --------------------------------------------------------------------------------------
# Artifact
# --------------------------------------------------------------------------------------


class AIUsageMode(str, Enum):
    """Descriptive provenance, never a penalty (brief §12)."""

    ASSISTED = "ai_assisted"
    GENERATED = "ai_generated"
    DEPENDENT = "ai_dependent"
    UNSPECIFIED = "not_specified"


class Artifact(BaseModel):
    """Shaped to match the proof-artifact structure in Option 1 (PROVE) so the two compose."""

    id: str
    title: str
    description: str
    skills: list[str] = Field(default_factory=list)
    repository_url: str | None = None
    files: list[str] = Field(default_factory=list)
    ai_usage_mode: AIUsageMode = AIUsageMode.UNSPECIFIED


class Testability(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Area(BaseModel):
    """One technical area of the artifact that questions can be drawn from."""

    name: str
    skills: list[str] = Field(default_factory=list)
    evidence_in_artifact: list[str] = Field(default_factory=list)
    testability: Testability = Testability.MEDIUM


class TopicMap(BaseModel):
    """Output of the Artifact Analyzer role."""

    areas: list[Area]
    detail_sufficiency: float = Field(ge=0.0, le=1.0)
    testable_claims: list[str] = Field(default_factory=list)
    entities: list[str] = Field(default_factory=list)
    degraded: bool = False

    @field_validator("areas")
    @classmethod
    def _at_least_one_area(cls, v: list[Area]) -> list[Area]:
        if not v:
            raise ValueError("topic map must contain at least one area")
        return v


# --------------------------------------------------------------------------------------
# Policy  (produced by policy.py — pure, no LLM)
# --------------------------------------------------------------------------------------


class QuestionMode(str, Enum):
    PROBE = "PROBE"          # drill into a specific phrase the candidate used
    ESCALATE = "ESCALATE"    # same topic, harder
    CLARIFY = "CLARIFY"      # easier, one chance to recover
    PIVOT = "PIVOT"          # move to an untested area
    CHALLENGE = "CHALLENGE"  # claim not found in artifact — ask them to locate it


class QuestionSpec(BaseModel):
    """WHAT to ask about. Decided by code. The LLM only turns this into a sentence."""

    topic: str
    difficulty: int = Field(ge=1, le=5)
    mode: QuestionMode
    anchor: str | None = None  # verbatim span from the candidate's last answer
    reason: str = ""           # human-readable; surfaced in the UI so adaptivity is visible


class Terminate(BaseModel):
    reason: Literal[
        "budget_exhausted",
        "confidence_reached",
        "insufficient_artifact_detail",
        "topics_exhausted",
    ]
    detail: str = ""


# --------------------------------------------------------------------------------------
# Question  (produced by the Question Generator role)
# --------------------------------------------------------------------------------------


class Question(BaseModel):
    text: str = Field(min_length=10)
    topic: str
    difficulty: int = Field(ge=1, le=5)
    targets_skill: str = ""
    rationale: str = ""       # why this question, for the debug panel
    degraded: bool = False    # True when the templated fallback produced it (D14)


# --------------------------------------------------------------------------------------
# Answer evaluation  (produced by the Answer Evaluator role + alignment.py)
# --------------------------------------------------------------------------------------


class Understanding(str, Enum):
    WEAK = "weak"
    PARTIAL = "partial"
    STRONG = "strong"


class Support(str, Enum):
    DIRECT = "direct"
    INDIRECT = "indirect"
    NOT_FOUND = "not_found"


class MatchMethod(str, Enum):
    """Which tier of the alignment cascade matched (D6/R4). Keeps the decision auditable."""

    EXACT = "exact"
    ALIAS = "alias"
    SEMANTIC = "semantic"
    NONE = "none"


class Claim(BaseModel):
    """A discrete technical claim extracted from the candidate's answer.

    `artifact_support` is filled in by alignment.py (code), NOT by the model. The model's job
    stops at pulling the claim and its entities out of free text.
    """

    text: str
    entities: list[str] = Field(default_factory=list)
    artifact_support: Support = Support.NOT_FOUND
    match_method: MatchMethod = MatchMethod.NONE
    match_score: float | None = None
    matched_entities: list[str] = Field(default_factory=list)
    unmatched_entities: list[str] = Field(default_factory=list)


class AlignmentLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class AlignmentResult(BaseModel):
    level: AlignmentLevel
    matched: list[str] = Field(default_factory=list)
    discrepancies: list[str] = Field(default_factory=list)
    needs_review: bool = False


class AnswerEvaluation(BaseModel):
    """Structured per-answer output. Deliberately not a paragraph (brief §9)."""

    answer_quality: float = Field(ge=0.0, le=1.0)
    understanding: Understanding
    reasoning_quality: Understanding
    claims: list[Claim] = Field(default_factory=list)
    vague_spans: list[str] = Field(default_factory=list)
    key_span: str | None = None      # the phrase worth probing next
    follow_up_required: bool = False
    no_answer: bool = False          # empty / "I don't know" (D15) — absent, not wrong
    failed: bool = False             # evaluator errored; excluded from score, cuts confidence


# --------------------------------------------------------------------------------------
# Session
# --------------------------------------------------------------------------------------


class Turn(BaseModel):
    idx: int
    spec: QuestionSpec
    question: Question
    answer: str | None = None
    evaluation: AnswerEvaluation | None = None
    alignment: AlignmentResult | None = None
    latency_ms: int = 0


class SessionStatus(str, Enum):
    ACTIVE = "active"
    COMPLETE = "complete"
    TERMINATED_EARLY = "terminated_early"


# --------------------------------------------------------------------------------------
# Result
# --------------------------------------------------------------------------------------


class Recommendation(str, Enum):
    V3 = "V3_candidate"
    V2 = "V2_candidate"
    NEEDS_REVIEW = "needs_review"
    INSUFFICIENT = "insufficient_evidence"


class AIFluency(str, Enum):
    """Derived from viva performance conditioned on declared AI use (D16). Never a penalty."""

    HIGH = "high"
    MODERATE = "moderate"
    UNCLEAR = "unclear"
    NOT_APPLICABLE = "not_applicable"


class VivaResult(BaseModel):
    session_id: str
    capability: str
    score: float = Field(ge=0.0, le=1.0)
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_alignment: AlignmentLevel
    max_difficulty_reached: int
    technical_reasoning: Understanding
    artifact_understanding: Understanding
    recommendation: Recommendation
    skills_verified: list[str] = Field(default_factory=list)
    areas_needing_evidence: list[str] = Field(default_factory=list)
    discrepancies: list[str] = Field(default_factory=list)
    ai_usage_mode: AIUsageMode = AIUsageMode.UNSPECIFIED
    ai_fluency_signal: AIFluency = AIFluency.NOT_APPLICABLE
    explanation: str = ""
    questions_asked: int = 0
    degraded_turns: int = 0
    duration_s: float = 0.0
    model_version: str = ""
    prompt_versions: dict[str, str] = Field(default_factory=dict)
    terminated_reason: str | None = None


# --------------------------------------------------------------------------------------
# API request / response
# --------------------------------------------------------------------------------------


class StartRequest(BaseModel):
    artifact_id: str | None = None
    artifact: Artifact | None = None

    @model_validator(mode="after")
    def _one_of(self) -> "StartRequest":
        if self.artifact is None and not self.artifact_id:
            raise ValueError("provide either artifact_id or artifact")
        return self


class AnswerRequest(BaseModel):
    answer: str = ""


class Progress(BaseModel):
    index: int
    max: int


class EvaluationSummary(BaseModel):
    """What the UI shows about the answer just given — enough to make adaptivity visible."""

    understanding: Understanding
    alignment: AlignmentLevel
    answer_quality: float
    flags: list[str] = Field(default_factory=list)
    no_answer: bool = False


class StartResponse(BaseModel):
    session_id: str
    artifact: Artifact
    topic_map: TopicMap
    status: SessionStatus
    # The opening decision, for the same reason /answer returns one: an unexplained first
    # question is the one a reviewer is most likely to assume was pre-written.
    spec: QuestionSpec | None = None
    question: Question | None = None
    progress: Progress | None = None
    result: VivaResult | None = None
    terminated_reason: str | None = None


class AnswerResponse(BaseModel):
    session_id: str
    status: SessionStatus
    evaluation: EvaluationSummary | None = None
    spec: QuestionSpec | None = None   # why the next question is what it is
    question: Question | None = None
    progress: Progress | None = None
    result: VivaResult | None = None


# --------------------------------------------------------------------------------------
# Intake — turning a CV or a form into something examinable
# --------------------------------------------------------------------------------------


class ExtractedProject(BaseModel):
    """A project the extractor found in a document, before the user confirms it.

    Deliberately separate from `Artifact`: this is a *draft*. It carries a confidence, it has no
    id yet, and the user is expected to edit it before anything is verified against it. Promoting
    it straight to an Artifact would mean conducting a viva against text a model wrote.
    """

    title: str = Field(min_length=2)
    description: str = ""
    skills: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)


class ExtractRequest(BaseModel):
    text: str = Field(min_length=40, max_length=40_000)


class ExtractResponse(BaseModel):
    projects: list[ExtractedProject] = Field(default_factory=list)
    degraded: bool = False
    note: str = ""
