"""Pydantic v2 DTOs and LLM Structured Output schemas for AI Mock Interviews."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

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


class TurnFeedback(BaseModel):
    """Concise structured feedback attached to a candidate's answer turn."""

    score_hint: TurnScoreHint
    key_takeaway: str = Field(min_length=5, max_length=500)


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


class SummaryFeedback(BaseModel):
    """Actionable coaching summary emitted upon completing the final interview turn."""

    strengths: list[str] = Field(default_factory=list)
    improvements: list[str] = Field(default_factory=list)
    recommended_topics: list[str] = Field(default_factory=list)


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
