"""Pydantic v2 DTOs and LLM Structured Output schemas for AI Mock Interviews."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

InterviewSessionStatus = Literal["IN_PROGRESS", "COMPLETED", "ABANDONED"]
InterviewTurnRole = Literal["interviewer", "candidate"]
InterviewInputMode = Literal["voice", "text"]
TurnScoreHint = Literal["good", "partial", "weak"]

DEFAULT_INTERVIEW_TOTAL_TURNS = 5
MIN_INTERVIEW_TURNS = 3
MAX_INTERVIEW_TURNS = 10

RUBRIC_WEIGHT_FUNDAMENTALS = 0.35
RUBRIC_WEIGHT_PROJECT_DEPTH = 0.40
RUBRIC_WEIGHT_COMMUNICATION = 0.25


def _clean_str(value: Any, max_len: int = 500) -> str:
    if value is None:
        return ""
    clean = " ".join(str(value).split())
    return clean[: max_len - 1].rstrip() + "…" if len(clean) > max_len else clean


def _clean_optional_str(value: Any, max_len: int = 500) -> str | None:
    clean = _clean_str(value, max_len=max_len)
    return clean or None


class TurnFeedback(BaseModel):
    """Structured technical feedback attached to a candidate's answer turn."""

    score_hint: TurnScoreHint
    key_takeaway: str = Field(min_length=5, max_length=500)
    demonstrated_proof: str | None = Field(default=None, max_length=500)
    missing_mechanics: str | None = Field(default=None, max_length=500)
    reference_anchor: str | None = Field(default=None, max_length=300)

    @field_validator("key_takeaway", mode="before")
    @classmethod
    def _normalize_takeaway(cls, value: Any) -> Any:
        return _clean_str(value, max_len=500) if isinstance(value, str) else value

    @field_validator("demonstrated_proof", "missing_mechanics", mode="before")
    @classmethod
    def _normalize_optional_500(cls, value: Any) -> str | None:
        return _clean_optional_str(value, max_len=500)

    @field_validator("reference_anchor", mode="before")
    @classmethod
    def _normalize_anchor(cls, value: Any) -> str | None:
        return _clean_optional_str(value, max_len=300)


class LLMPlannedTurnQuestion(BaseModel):
    """Planned core technical question for an upcoming interview turn (Turns 2..N)."""

    turn_number: int = Field(ge=2, le=MAX_INTERVIEW_TURNS)
    target_skill: str = Field(min_length=1, max_length=100)
    core_question: str = Field(min_length=15, max_length=1000)


class LLMOpeningQuestionOutput(BaseModel):
    """Gemini Structured Output for Turn 1 opening question and cohesive session question plan."""

    model_config = ConfigDict(
        json_schema_extra={
            "required": ["opening_question", "target_skill", "upcoming_questions"],
        }
    )

    opening_question: str = Field(min_length=15, max_length=1200)
    target_skill: str = Field(min_length=1, max_length=100)
    upcoming_questions: list[LLMPlannedTurnQuestion] = Field(default_factory=list)


class LLMTurnPlanOutput(BaseModel):
    """Gemini Structured Output evaluating an intermediate answer and planning next angle."""

    turn_feedback: TurnFeedback
    follow_up_angle: str = Field(min_length=5, max_length=400)


class RubricBreakdown(BaseModel):
    """3-pillar Mock Interview scoring rubric (0-100 per pillar)."""

    fundamentals: int = Field(ge=0, le=100)
    project_depth: int = Field(ge=0, le=100)
    communication: int = Field(ge=0, le=100)


class PillarEvaluationDetail(BaseModel):
    """Turn-cited explanation for one of the 3 Mock Interview Rubric pillars."""

    score: int = Field(default=0, ge=0, le=100)
    rationale: str = Field(default="", max_length=700)
    cited_turns: list[int] = Field(default_factory=list)
    turn_quotes: list[str] = Field(default_factory=list)

    @field_validator("rationale", mode="before")
    @classmethod
    def _normalize_rationale(cls, value: Any) -> str:
        return _clean_str(value, max_len=700)

    @field_validator("cited_turns", mode="before")
    @classmethod
    def _coerce_turns(cls, value: Any) -> Any:
        return [] if value is None else value

    @field_validator("turn_quotes", mode="before")
    @classmethod
    def _normalize_quotes(cls, value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        return [s for item in value if (s := _clean_str(item, max_len=320))]


class RubricPillarRationales(BaseModel):
    """Evidence-backed rationales for all 3 Mock Interview Rubric pillars."""

    fundamentals: PillarEvaluationDetail = Field(default_factory=PillarEvaluationDetail)
    project_depth: PillarEvaluationDetail = Field(default_factory=PillarEvaluationDetail)
    communication: PillarEvaluationDetail = Field(default_factory=PillarEvaluationDetail)


class CitedFeedbackItem(BaseModel):
    """Strength or improvement item explicitly grounded in specific candidate turns."""

    claim: str = Field(min_length=1, max_length=500)
    cited_turns: list[int] = Field(default_factory=list)
    evidence: str = Field(default="", max_length=500)
    target_context: str = Field(default="", max_length=300)

    @field_validator("claim", mode="before")
    @classmethod
    def _normalize_claim(cls, value: Any) -> Any:
        return _clean_str(value, max_len=500) if isinstance(value, str) else value

    @field_validator("cited_turns", mode="before")
    @classmethod
    def _coerce_cited_turns(cls, value: Any) -> Any:
        return [] if value is None else value

    @field_validator("evidence", mode="before")
    @classmethod
    def _normalize_evidence(cls, value: Any) -> str:
        return _clean_str(value, max_len=500)

    @field_validator("target_context", mode="before")
    @classmethod
    def _normalize_target_context(cls, value: Any) -> str:
        return _clean_str(value, max_len=300)


class SummaryFeedback(BaseModel):
    """Actionable coaching summary emitted upon completing the final interview turn."""

    strengths: list[str] = Field(default_factory=list)
    improvements: list[str] = Field(default_factory=list)
    recommended_topics: list[str] = Field(default_factory=list)
    pillar_rationales: RubricPillarRationales | None = None
    cited_strengths: list[CitedFeedbackItem] = Field(default_factory=list)
    cited_improvements: list[CitedFeedbackItem] = Field(default_factory=list)

    @field_validator(
        "strengths",
        "improvements",
        "recommended_topics",
        "cited_strengths",
        "cited_improvements",
        mode="before",
    )
    @classmethod
    def _coerce_list_fields(cls, value: Any) -> Any:
        return [] if value is None else value


class LLMFinalEvaluationOutput(BaseModel):
    """Gemini Structured Output for final turn evaluation and 3-pillar Rubric grading."""

    turn_feedback: TurnFeedback
    closing_message: str = Field(min_length=10, max_length=1000)
    rubric_breakdown: RubricBreakdown
    summary_feedback: SummaryFeedback


def compute_weighted_interview_score(rubric: RubricBreakdown) -> int:
    """Compute deterministic overall interview score (35% Fund / 40% Project / 25% Comm)."""
    weighted = (
        RUBRIC_WEIGHT_FUNDAMENTALS * rubric.fundamentals
        + RUBRIC_WEIGHT_PROJECT_DEPTH * rubric.project_depth
        + RUBRIC_WEIGHT_COMMUNICATION * rubric.communication
    )
    return max(0, min(100, round(weighted)))


class CreateInterviewSessionRequest(BaseModel):
    """Request payload to start or resume a personalized Mock Interview session."""

    match_id: UUID | None = None
    job_posting_id: UUID | None = None
    total_turns: int = Field(
        default=DEFAULT_INTERVIEW_TOTAL_TURNS,
        ge=MIN_INTERVIEW_TURNS,
        le=MAX_INTERVIEW_TURNS,
    )
    force_new: bool = False


class SubmitInterviewTurnRequest(BaseModel):
    """Request payload submitting a candidate's voice-transcribed or typed answer."""

    answer_text: str = Field(min_length=2, max_length=4000)
    input_mode: InterviewInputMode = "text"


class InterviewTurnResponse(BaseModel):
    """Serialized interview turn returned by REST endpoints."""

    id: UUID
    session_id: UUID
    turn_number: int
    role: InterviewTurnRole
    content: str
    target_skill: str | None = None
    turn_feedback: TurnFeedback | None = None
    created_at: datetime | None = None


class InterviewSessionResponse(BaseModel):
    """Serialized interview session with optional turn history and final rubric evaluation."""

    id: UUID
    user_id: UUID
    profile_id: UUID
    match_id: UUID | None = None
    job_posting_id: UUID | None = None
    company_name: str | None = None
    job_title: str | None = None
    status: InterviewSessionStatus
    total_turns: int
    current_turn: int
    focus_areas: list[str] = Field(default_factory=list)
    overall_score: int | None = None
    rubric_breakdown: RubricBreakdown | None = None
    summary_feedback: SummaryFeedback | None = None
    turns: list[InterviewTurnResponse] = Field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None
