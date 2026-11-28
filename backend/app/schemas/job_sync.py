"""Pydantic v2 DTOs and LLM Structured Output schemas for Automated JD Sync."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

JobLevel = Literal["intern", "fresher", "junior", "mid", "senior"]

DEFAULT_SYNC_MAX_COMPANIES = 6
MAX_SYNC_COMPANIES_LIMIT = 20


class JobSyncRequest(BaseModel):
    """Optional request payload for triggering a Round-Robin JD sync batch."""

    max_companies: int = Field(
        default=DEFAULT_SYNC_MAX_COMPANIES,
        ge=1,
        le=MAX_SYNC_COMPANIES_LIMIT,
        description="Maximum number of companies to scan in this Round-Robin cycle.",
    )


class ExtractedJobPostingItem(BaseModel):
    """Normalized IT/Software job posting extracted from public careers content."""

    title: str = Field(min_length=2, max_length=160)
    level: JobLevel
    required_skills: list[str] = Field(default_factory=list)
    nice_to_have_skills: list[str] = Field(default_factory=list)
    description: str = Field(min_length=10, max_length=4000)
    source_url: str | None = None


class LLMExtractedJobBatch(BaseModel):
    """Structured output schema returned by Gemini during JD extraction."""

    jobs: list[ExtractedJobPostingItem] = Field(default_factory=list)


class JobSyncStats(BaseModel):
    """Execution metrics recorded for a completed JD sync batch."""

    companies_scanned: int = 0
    inserted: int = 0
    refreshed_duplicates: int = 0
    expired_deactivated: int = 0
    failed_companies: int = 0


class JobSyncTriggerResponse(BaseModel):
    """Immediate 202 Accepted response payload when scheduling a background JD sync."""

    sync_run_id: str
    status: Literal["ACCEPTED"] = "ACCEPTED"
    max_companies: int
    message: str
