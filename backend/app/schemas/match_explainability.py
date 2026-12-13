"""Pydantic v2 schemas for Phase 7.3 Two-Way Matching Explainability (v1.2)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

CandidateSourceType = Literal["cv", "github", "portfolio", "linkedin_pdf", "none"]
CompanySourceType = Literal[
    "jd_required",
    "jd_nice_to_have",
    "jd_description",
    "company_tech_stack",
    "web_evidence",
]
SkillMatchStatus = Literal["matched", "missing"]


def _strip_text(value: Any) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


class PillarExplanation(BaseModel):
    """Concrete evidence-backed explanation for one scoring pillar (0-100)."""

    score: int = Field(default=0, ge=0, le=100)
    positive_factors: str = ""
    limiting_factors: str | None = None
    source_tags: list[str] = Field(default_factory=list)

    @field_validator("positive_factors", mode="before")
    @classmethod
    def clean_positive_factors(cls, value: Any) -> str:
        return _strip_text(value)

    @field_validator("limiting_factors", mode="before")
    @classmethod
    def clean_limiting_factors(cls, value: Any) -> str | None:
        cleaned = _strip_text(value)
        return cleaned or None

    @field_validator("source_tags", mode="before")
    @classmethod
    def clean_source_tags(cls, value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        return [t for raw in value if isinstance(raw, str) and (t := _strip_text(raw))]


class PillarExplanations(BaseModel):
    """Explanations across all three transparent scoring pillars."""

    skills: PillarExplanation = Field(default_factory=PillarExplanation)
    experience: PillarExplanation = Field(default_factory=PillarExplanation)
    projects: PillarExplanation = Field(default_factory=PillarExplanation)


class LLMSkillAssessmentItem(BaseModel):
    """Raw 2-way skill assessment emitted by Gemini before Python anchor verification."""

    skill_name: str = Field(min_length=1)
    status: SkillMatchStatus = "matched"
    candidate_anchor_id: str = ""
    candidate_source_type: CandidateSourceType = "none"
    candidate_source_label: str = ""
    candidate_proof: str = ""
    company_anchor_id: str = ""
    company_source_type: CompanySourceType = "jd_required"
    company_source_label: str = ""
    company_requirement_proof: str = ""
    fit_rationale: str = ""

    @field_validator("skill_name")
    @classmethod
    def strip_skill_name(cls, value: str) -> str:
        cleaned = _strip_text(value)
        if not cleaned:
            raise ValueError("skill_name must not be blank.")
        return cleaned


class SkillAssessmentItem(BaseModel):
    """Deterministically verified 2-way skill provenance record stored in match_results."""

    skill_name: str = Field(min_length=1)
    status: SkillMatchStatus = "matched"
    candidate_source_type: CandidateSourceType = "none"
    candidate_source_label: str = ""
    candidate_source_url: str | None = None
    candidate_proof: str = ""
    company_source_type: CompanySourceType = "jd_required"
    company_source_label: str = ""
    company_source_url: str | None = None
    company_requirement_proof: str = ""
    fit_rationale: str = ""
    grounding_verified: bool = False


class KeyClaimItem(BaseModel):
    """High-level technical claim backed by paired candidate and company citations."""

    claim: str = Field(min_length=1)
    candidate_cite: str = ""
    company_cite: str = ""

    @field_validator("claim")
    @classmethod
    def strip_claim(cls, value: str) -> str:
        cleaned = _strip_text(value)
        if not cleaned:
            raise ValueError("claim must not be blank.")
        return cleaned

    @field_validator("candidate_cite", "company_cite", mode="before")
    @classmethod
    def strip_cite(cls, value: Any) -> str:
        return _strip_text(value)


class MatchExplanationDetails(BaseModel):
    """Structured explainability payload stored in match_results.explanation_details JSONB."""

    pillar_explanations: PillarExplanations | None = None
    skill_assessments: list[SkillAssessmentItem] = Field(default_factory=list)
    key_claims: list[KeyClaimItem] = Field(default_factory=list)

    @field_validator("skill_assessments", "key_claims", mode="before")
    @classmethod
    def coerce_lists(cls, value: Any) -> list[Any]:
        return value if isinstance(value, list) else []
