"""Pydantic v2 DTOs for Grounded CV Tailoring API and Gemini Structured Output."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

BulletSection = Literal["experience", "project", "summary"]
EvidenceSource = Literal["cv", "github_repo"]
JdSourceType = Literal["jd_required", "jd_nice_to_have", "jd_description", "company_tech_stack"]
TailorLanguage = Literal["auto", "vi", "en"]

MIN_EVIDENCE_EXCERPT_CHARS = 15
MAX_REWRITTEN_BULLETS = 4
MAX_PROJECT_RECOMMENDATIONS = 3


def _collapse_str(value: Any) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


class TailorCvRequest(BaseModel):
    """Optional request body for POST /api/v1/matches/{match_id}/tailor-cv."""

    language: TailorLanguage = "auto"
    focus_skills: list[str] = Field(default_factory=list, max_length=10)
    force_refresh: bool = False


class LLMBulletRewriteItem(BaseModel):
    """Raw bullet rewrite item emitted by Gemini before deterministic Python verification."""

    section: BulletSection
    original_text: str = Field(min_length=1)
    rewritten_text: str = Field(min_length=1)
    highlighted_keywords: list[str] = Field(default_factory=list)
    evidence_source: EvidenceSource
    evidence_ref: str = Field(min_length=1)
    evidence_excerpt: str = Field(min_length=1)
    jd_source_type: JdSourceType = "jd_required"
    jd_requirement_target: str = ""
    improvement_rationale: str = ""


class ProjectUpgradeSuggestion(BaseModel):
    """Actionable mini-project or repo upgrade recommendation for unverified missing skills."""

    title: str = Field(min_length=1)
    target_skills: list[str] = Field(default_factory=list)
    description: str = Field(min_length=1)
    reference_repo: str | None = None
    estimated_effort: str | None = None
    company_gap_rationale: str = ""

    @field_validator("company_gap_rationale", mode="before")
    @classmethod
    def clean_gap_rationale(cls, value: Any) -> str:
        return _collapse_str(value)


class LLMTailorCvOutput(BaseModel):
    """Top-level Gemini Structured Output schema for Grounded CV Tailoring."""

    rewritten_bullets: list[LLMBulletRewriteItem] = Field(default_factory=list)
    project_recommendations: list[ProjectUpgradeSuggestion] = Field(default_factory=list)


class GroundedBulletRewrite(BaseModel):
    """Deterministically verified CV bullet rewrite returned to Mobile clients."""

    section: BulletSection
    original_text: str = Field(min_length=1)
    rewritten_text: str = Field(min_length=1)
    highlighted_keywords: list[str] = Field(default_factory=list)
    evidence_source: EvidenceSource
    evidence_ref: str = Field(min_length=1)
    evidence_excerpt: str = Field(min_length=MIN_EVIDENCE_EXCERPT_CHARS)
    jd_source_type: JdSourceType = "jd_required"
    jd_requirement_target: str = ""
    improvement_rationale: str = ""
    grounding_verified: bool

    @field_validator("original_text", "rewritten_text", "evidence_ref", "evidence_excerpt")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Text field must not be blank.")
        return cleaned

    @field_validator("jd_requirement_target", "improvement_rationale", mode="before")
    @classmethod
    def clean_optional_explainability_text(cls, value: Any) -> str:
        return _collapse_str(value)


class TailorCvResponseData(BaseModel):
    """Standard Envelope data payload for POST /api/v1/matches/{match_id}/tailor-cv."""

    match_id: UUID
    company_name: str
    job_title: str
    rewritten_bullets: list[GroundedBulletRewrite] = Field(
        default_factory=list,
        max_length=MAX_REWRITTEN_BULLETS,
    )
    project_recommendations: list[ProjectUpgradeSuggestion] = Field(
        default_factory=list,
        max_length=MAX_PROJECT_RECOMMENDATIONS,
    )
