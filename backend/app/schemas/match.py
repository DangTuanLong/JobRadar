"""Pydantic v2 schemas for LangGraph matching evaluations and match_results DTOs."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

from app.core.constants import (
    MATCH_WEIGHT_EXPERIENCE,
    MATCH_WEIGHT_PROJECTS,
    MATCH_WEIGHT_SKILLS,
)
from app.schemas.match_explainability import (
    KeyClaimItem,
    LLMSkillAssessmentItem,
    MatchExplanationDetails,
    PillarExplanation,
    PillarExplanations,
    SkillAssessmentItem,
)

__all__ = [
    "KeyClaimItem",
    "LLMMatchBatchResponse",
    "LLMMatchEvaluationItem",
    "LLMSkillAssessmentItem",
    "MatchExplanationDetails",
    "MatchResultCreate",
    "MatchResultResponse",
    "PillarExplanation",
    "PillarExplanations",
    "ScoreBreakdown",
    "SkillAssessmentItem",
    "WebEvidenceItem",
    "compute_weighted_match_score",
]


class ScoreBreakdown(BaseModel):
    """Transparent 3-pillar match score components (0-100 each)."""

    skills: int = Field(ge=0, le=100)
    experience: int = Field(ge=0, le=100)
    projects: int = Field(ge=0, le=100)


class WebEvidenceItem(BaseModel):
    """Verified web snippet retrieved from Tavily search."""

    title: str
    url: str
    snippet: str = ""


class LLMMatchEvaluationItem(BaseModel):
    """Single company/JD evaluation emitted by Gemini Structured Output."""

    job_posting_id: str = Field(min_length=1)
    company_id: str = Field(min_length=1)
    match_score: int = Field(default=0, ge=0, le=100)
    score_breakdown: ScoreBreakdown
    matched_skills: list[str] = Field(default_factory=list)
    missing_skills: list[str] = Field(default_factory=list)
    reasoning: str = Field(min_length=1)
    pillar_explanations: PillarExplanations = Field(default_factory=PillarExplanations)
    skill_assessments: list[LLMSkillAssessmentItem] = Field(default_factory=list)
    key_claims: list[KeyClaimItem] = Field(default_factory=list)


class LLMMatchBatchResponse(BaseModel):
    """Batch structured output schema used directly as Gemini response_schema."""

    evaluations: list[LLMMatchEvaluationItem] = Field(default_factory=list)


class MatchResultCreate(BaseModel):
    """Validated payload ready to persist into match_results table."""

    job_id: str
    profile_id: str
    company_id: str
    job_posting_id: str | None = None
    match_score: int = Field(ge=0, le=100)
    score_breakdown: ScoreBreakdown
    matched_skills: list[str] = Field(default_factory=list)
    missing_skills: list[str] = Field(default_factory=list)
    reasoning: str
    web_evidence: list[WebEvidenceItem] = Field(default_factory=list)
    explanation_details: MatchExplanationDetails = Field(default_factory=MatchExplanationDetails)


class MatchResultResponse(BaseModel):
    """Public match result DTO matching match_results columns and joined metadata."""

    id: str
    job_id: str
    profile_id: str
    company_id: str
    job_posting_id: str | None = None
    match_score: int = Field(ge=0, le=100)
    score_breakdown: ScoreBreakdown
    matched_skills: list[str] = Field(default_factory=list)
    missing_skills: list[str] = Field(default_factory=list)
    reasoning: str | None = None
    web_evidence: list[WebEvidenceItem] = Field(default_factory=list)
    explanation_details: MatchExplanationDetails = Field(default_factory=MatchExplanationDetails)
    company_name: str | None = None
    company_website: str | None = None
    company_location: str | None = None
    company_industry: str | None = None
    company_size_range: str | None = None
    job_title: str | None = None
    job_level: str | None = None
    job_source_url: str | None = None
    companies: dict[str, Any] | None = None
    job_postings: dict[str, Any] | None = None
    created_at: str | None = None

    @field_validator("web_evidence", mode="before")
    @classmethod
    def coerce_web_evidence_list(cls, value: Any) -> list[Any]:
        return value if isinstance(value, list) else []

    @field_validator("explanation_details", mode="before")
    @classmethod
    def coerce_explanation_details(cls, value: Any) -> Any:
        if isinstance(value, (MatchExplanationDetails, dict)):
            return value
        return {}

    @model_validator(mode="after")
    def populate_joined_summary_fields(self) -> MatchResultResponse:
        if isinstance(self.companies, dict):
            self.company_name = self.company_name or self.companies.get("name")
            self.company_website = self.company_website or self.companies.get("website")
            self.company_location = self.company_location or self.companies.get("location")
            self.company_industry = self.company_industry or self.companies.get("industry")
            self.company_size_range = self.company_size_range or self.companies.get("size_range")
        if isinstance(self.job_postings, dict):
            self.job_title = self.job_title or self.job_postings.get("title")
            self.job_level = self.job_level or self.job_postings.get("level")
            self.job_source_url = self.job_source_url or self.job_postings.get("source_url")
        return self


def compute_weighted_match_score(breakdown: ScoreBreakdown) -> int:
    """Deterministically compute 0-100 match_score using 50/25/25 pillar weights."""
    weighted = (
        MATCH_WEIGHT_SKILLS * breakdown.skills
        + MATCH_WEIGHT_EXPERIENCE * breakdown.experience
        + MATCH_WEIGHT_PROJECTS * breakdown.projects
    )
    return max(0, min(100, round(weighted)))
