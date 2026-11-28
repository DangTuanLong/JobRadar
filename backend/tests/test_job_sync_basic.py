"""Unit tests for Automated JD Sync, Semantic Deduplication, Soft Expiration, and Auth."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from google.genai import _transformers as genai_transformers

from app.api.v1.internal_jobs import get_job_sync_service
from app.core.config import settings
from app.main import app
from app.schemas.job_sync import (
    ExtractedJobPostingItem,
    JobSyncStats,
    LLMExtractedJobBatch,
)
from app.services.jd_collector_service import JdCollectorService, sanitize_extracted_jobs
from app.services.job_sync_service import JobSyncService, compute_jd_content_hash


class FakeJobSyncRepo:
    """In-memory fake repository simulating Supabase JD lifecycle and 3-condition dedup."""

    def __init__(self, companies: list[dict[str, Any]], postings: list[dict[str, Any]]) -> None:
        self.companies = companies
        self.postings = postings
        self.crawled_ids: list[str] = []

    async def get_companies_for_sync(self, limit: int = 6) -> list[dict[str, Any]]:
        ordered = sorted(
            self.companies,
            key=lambda c: (c.get("last_crawled_at") is not None, c.get("last_crawled_at") or ""),
        )
        return ordered[:limit]

    async def mark_company_crawled(
        self, company_id: str, crawled_at_iso: str | None = None
    ) -> None:
        self.crawled_ids.append(company_id)

    async def deactivate_expired_job_postings(self, now_iso: str | None = None) -> int:
        cutoff = now_iso or "2026-11-28T00:00:00+00:00"
        expired = [
            r for r in self.postings if r.get("is_active") and str(r.get("expires_at", "")) < cutoff
        ]
        for row in expired:
            row["is_active"] = False
        return len(expired)

    async def find_exact_or_hash_duplicate(
        self, company_id: str, title: str, level: str, content_hash: str
    ) -> dict[str, Any] | None:
        for row in self.postings:
            if row["company_id"] == company_id and (
                row.get("content_hash") == content_hash
                or (row["level"] == level and row["title"].lower() == title.lower())
            ):
                return row
        return None

    async def find_semantic_duplicate(
        self,
        company_id: str,
        level: str,
        embedding: list[float],
        similarity_threshold: float = 0.92,
    ) -> dict[str, Any] | None:
        for row in self.postings:
            if row.get("is_active") and row["company_id"] == company_id and row["level"] == level:
                vec = row.get("embedding") or []
                sim = sum(a * b for a, b in zip(vec, embedding, strict=False))
                if sim >= similarity_threshold:
                    return {"id": row["id"], "title": row["title"], "similarity": sim}
        return None

    async def refresh_duplicate_job_posting(
        self,
        job_posting_id: str,
        *,
        content_hash: str | None = None,
        source_url: str | None = None,
        now_dt: Any = None,
    ) -> dict[str, Any] | None:
        for row in self.postings:
            if row["id"] == job_posting_id:
                row["is_active"] = True
                row["refreshed"] = True
                if content_hash:
                    row["content_hash"] = content_hash
                return row
        return None

    async def insert_job_posting(self, payload: dict[str, Any]) -> dict[str, Any]:
        record = {"id": f"jp-{len(self.postings) + 1}", **payload}
        self.postings.append(record)
        return record


class FakeCollector:
    """Stub JD collector returning preset JDs or raising timeout per company id."""

    def __init__(self, mapping: dict[str, list[ExtractedJobPostingItem] | Exception]) -> None:
        self._mapping = mapping

    async def collect_company_jobs(self, company: Any) -> list[ExtractedJobPostingItem]:
        action = self._mapping.get(str(company["id"]), [])
        if isinstance(action, Exception):
            raise action
        return action


def test_llm_extracted_job_batch_gemini_schema_compatible() -> None:
    """Ensure LLMExtractedJobBatch converts cleanly through google-genai t_schema."""
    assert genai_transformers.t_schema(None, LLMExtractedJobBatch) is not None


def test_internal_sync_endpoint_secret_guardrails_and_202(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify X-Job-Secret constant-time auth guardrails and 202 Accepted background trigger."""
    calls: list[int] = []

    class StubSyncService:
        async def run_sync_batch(
            self, max_companies: int = 6, *, sync_run_id: str | None = None
        ) -> JobSyncStats:
            calls.append(max_companies)
            return JobSyncStats(companies_scanned=max_companies)

    app.dependency_overrides[get_job_sync_service] = lambda: StubSyncService()
    try:
        client = TestClient(app)

        monkeypatch.setattr(settings, "JOB_SYNC_SECRET", "")
        monkeypatch.setattr(settings, "APP_ENV", "development")
        res_unconf = client.post("/api/v1/internal/jobs/sync", headers={"X-Job-Secret": "abc"})
        assert res_unconf.status_code == 403
        assert res_unconf.json()["error"]["code"] == "INVALID_JOB_SECRET"

        monkeypatch.setattr(settings, "JOB_SYNC_SECRET", "change-me-in-production")
        monkeypatch.setattr(settings, "APP_ENV", "production")
        res_weak = client.post(
            "/api/v1/internal/jobs/sync", headers={"X-Job-Secret": "change-me-in-production"}
        )
        assert res_weak.status_code == 403

        monkeypatch.setattr(settings, "JOB_SYNC_SECRET", "super-secret-cron-token")
        monkeypatch.setattr(settings, "APP_ENV", "production")
        assert client.post("/api/v1/internal/jobs/sync").status_code == 401
        res_wrong = client.post(
            "/api/v1/internal/jobs/sync", headers={"X-Job-Secret": "wrong-secret"}
        )
        assert res_wrong.status_code == 403

        res_ok = client.post(
            "/api/v1/internal/jobs/sync", headers={"X-Job-Secret": "super-secret-cron-token"}
        )
        assert res_ok.status_code == 202
        body = res_ok.json()
        assert body["success"] is True
        assert body["data"]["status"] == "ACCEPTED"
        assert body["data"]["max_companies"] == 6
        assert calls == [6]
    finally:
        app.dependency_overrides.pop(get_job_sync_service, None)


def test_sync_batch_soft_expiration_semantic_dedup_and_fault_isolation() -> None:
    """Verify soft expiration, exact/semantic 3-condition dedup, and per-company isolation."""
    companies = [
        {"id": "c-fail", "name": "Timeout Corp", "last_crawled_at": None},
        {"id": "c-vng", "name": "VNG", "last_crawled_at": "2026-10-01T00:00:00+00:00"},
    ]
    fresher_job = ExtractedJobPostingItem(
        title="Android Developer (Fresher)",
        level="fresher",
        required_skills=["Kotlin", "Compose"],
        nice_to_have_skills=["Hilt"],
        description="Build native Android features in Kotlin and Jetpack Compose.",
        source_url="https://vng.com.vn/careers/android",
    )
    existing_exact_job = ExtractedJobPostingItem(
        title="Backend Python Engineer",
        level="junior",
        required_skills=["Python", "FastAPI"],
        description="Develop async FastAPI microservices on PostgreSQL.",
    )
    senior_same_desc = ExtractedJobPostingItem(
        title="Senior Android Engineer",
        level="senior",
        required_skills=["Kotlin", "Compose"],
        description="Build native Android features in Kotlin and Jetpack Compose.",
    )

    unit_vec = [1.0] + [0.0] * 767
    postings: list[dict[str, Any]] = [
        {
            "id": "jp-expired",
            "company_id": "c-vng",
            "title": "Legacy QA Role",
            "level": "junior",
            "is_active": True,
            "expires_at": "2020-01-01T00:00:00+00:00",
            "embedding": unit_vec,
        },
        {
            "id": "jp-exact",
            "company_id": "c-vng",
            "title": "Backend Python Engineer",
            "level": "junior",
            "content_hash": compute_jd_content_hash("c-vng", existing_exact_job),
            "is_active": False,
            "expires_at": "2026-12-30T00:00:00+00:00",
            "embedding": unit_vec,
        },
        {
            "id": "jp-fresher-existing",
            "company_id": "c-vng",
            "title": "Fresher Android Engineer",
            "level": "fresher",
            "content_hash": "different-hash",
            "is_active": True,
            "expires_at": "2026-12-30T00:00:00+00:00",
            "embedding": unit_vec,
        },
    ]

    repo = FakeJobSyncRepo(companies=companies, postings=postings)
    collector = FakeCollector(
        {
            "c-fail": httpx.ReadTimeout("Careers timeout after 10s"),
            "c-vng": [existing_exact_job, fresher_job, senior_same_desc],
        }
    )
    embed_calls = 0

    async def fake_embed(_text: str) -> list[float]:
        nonlocal embed_calls
        embed_calls += 1
        return unit_vec

    service = JobSyncService(
        sync_repo=repo,  # type: ignore[arg-type]
        collector=collector,  # type: ignore[arg-type]
        embedding_fn=fake_embed,
        pacing_seconds=0.0,
    )
    stats = asyncio.run(service.run_sync_batch(max_companies=6, sync_run_id="test-run"))

    assert stats.companies_scanned == 2
    assert stats.failed_companies == 1
    assert stats.expired_deactivated == 1
    assert postings[0]["is_active"] is False  # Soft deactivated, NOT deleted
    assert embed_calls == 2  # Exact match skipped embedding; fresher dup + senior new embedded
    assert stats.refreshed_duplicates == 2
    assert stats.inserted == 1
    assert postings[1]["is_active"] is True
    assert repo.crawled_ids == ["c-vng"]


def test_collector_blocks_linkedin_urls(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ensure LinkedIn websites and LinkedIn source_urls are strictly blocked."""
    monkeypatch.setattr(settings, "TAVILY_API_KEY", "")
    collector = JdCollectorService()
    result = asyncio.run(
        collector.collect_company_jobs(
            {"id": "c-li", "name": "LinkedIn Trap", "website": "https://www.linkedin.com/company/x"}
        )
    )
    assert result == []

    cleaned = sanitize_extracted_jobs(
        [
            ExtractedJobPostingItem(
                title="Backend Engineer",
                level="mid",
                required_skills=["Python"],
                description="Build scalable backend APIs with FastAPI and Postgres.",
                source_url="https://vn.linkedin.com/jobs/view/123456",
            )
        ],
        default_source_url="https://fptsoftware.com/careers",
    )
    assert len(cleaned) == 1
    assert cleaned[0].source_url == "https://fptsoftware.com/careers"
