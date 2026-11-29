"""Comprehensive unit tests for the Automated JD Sync & Semantic Deduplication pipeline."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from app.core.config import settings
from app.schemas.job_sync import ExtractedJobPostingItem, JobSyncStats, LLMExtractedJobBatch
from app.services.jd_collector_service import JdCollectorService
from app.services.job_sync_service import JobSyncService, compute_jd_content_hash


def _vec(x: float, y: float) -> list[float]:
    return [x, y] + [0.0] * 766


def _future_iso(days: int = 20) -> str:
    return (datetime.now(UTC) + timedelta(days=days)).isoformat()


def _posting(
    jp_id: str,
    company_id: str,
    title: str,
    level: str,
    *,
    content_hash: str = "h",
    expires_at: str | None = None,
    embedding: list[float] | None = None,
) -> dict[str, Any]:
    return dict(
        id=jp_id,
        company_id=company_id,
        title=title,
        level=level,
        content_hash=content_hash,
        is_active=True,
        expires_at=expires_at or _future_iso(),
        embedding=embedding or _vec(1.0, 0.0),
    )


class SpyJobSyncRepo:
    """In-memory spy repository tracking refresh, insert, expiration, and crawl order."""

    def __init__(self, companies: list[dict[str, Any]], postings: list[dict[str, Any]]) -> None:
        self.companies = companies
        self.postings = postings
        self.inserted_payloads: list[dict[str, Any]] = []
        self.refreshed_ids: list[str] = []
        self.crawled_ids: list[str] = []

    async def get_companies_for_sync(self, limit: int = 6) -> list[dict[str, Any]]:
        return sorted(
            self.companies,
            key=lambda c: (c.get("last_crawled_at") is not None, c.get("last_crawled_at") or ""),
        )[:limit]

    async def mark_company_crawled(self, company_id: str, **_kwargs: Any) -> None:
        self.crawled_ids.append(company_id)

    async def deactivate_expired_job_postings(self, now_iso: str | None = None) -> int:
        cutoff = now_iso or datetime.now(UTC).isoformat()
        expired = [r for r in self.postings if r["is_active"] and str(r["expires_at"]) < cutoff]
        for row in expired:
            row["is_active"] = False
        return len(expired)

    async def find_exact_or_hash_duplicate(
        self, company_id: str, title: str, level: str, content_hash: str
    ) -> dict[str, Any] | None:
        return next(
            (
                r
                for r in self.postings
                if r["company_id"] == company_id
                and (
                    r.get("content_hash") == content_hash
                    or (r["level"] == level and r["title"].lower() == title.lower())
                )
            ),
            None,
        )

    async def find_semantic_duplicate(
        self, company_id: str, level: str, embedding: list[float], similarity_threshold: float = 0.9
    ) -> dict[str, Any] | None:
        for r in self.postings:
            if r["is_active"] and r["company_id"] == company_id and r["level"] == level:
                sim = sum(a * b for a, b in zip(r["embedding"], embedding, strict=False))
                if sim >= similarity_threshold:
                    return {"id": r["id"], "title": r["title"], "similarity": sim}
        return None

    async def refresh_duplicate_job_posting(
        self, job_posting_id: str, **_kwargs: Any
    ) -> dict[str, Any] | None:
        self.refreshed_ids.append(job_posting_id)
        now = datetime.now(UTC)
        for row in self.postings:
            if row["id"] == job_posting_id:
                row.update(
                    is_active=True,
                    last_seen_at=now.isoformat(),
                    expires_at=(now + timedelta(days=30)).isoformat(),
                )
                return row
        return None

    async def insert_job_posting(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.inserted_payloads.append(payload)
        record = {"id": f"jp-new-{len(self.postings) + 1}", **payload}
        self.postings.append(record)
        return record


class StubCollector:
    """Stub collector returning configured JDs or raising an exception per company."""

    def __init__(self, plan: dict[str, list[ExtractedJobPostingItem] | Exception]) -> None:
        self._plan = plan

    async def collect_company_jobs(self, company: Any) -> list[ExtractedJobPostingItem]:
        outcome = self._plan.get(str(company["id"]), [])
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _run_batch(
    repo: SpyJobSyncRepo,
    plan: dict[str, list[ExtractedJobPostingItem] | Exception],
    embed_vec: list[float],
    max_companies: int = 6,
) -> tuple[JobSyncStats, int]:
    calls = 0

    async def fake_embed(_text: str) -> list[float]:
        nonlocal calls
        calls += 1
        return embed_vec

    svc = JobSyncService(
        sync_repo=repo,  # type: ignore[arg-type]
        collector=StubCollector(plan),  # type: ignore[arg-type]
        embedding_fn=fake_embed,
        pacing_seconds=0.0,
    )
    return asyncio.run(svc.run_sync_batch(max_companies=max_companies)), calls


def test_semantic_dedup_same_company_and_level_095_refreshes_without_insert() -> None:
    """Same company + same level + cosine=0.95 >= 0.92 refreshes existing JD without inserting."""
    existing_exp = _future_iso(days=2)
    postings = [
        _posting(
            "jp-fresher-1", "comp-1", "Fresher Android Engineer", "fresher", expires_at=existing_exp
        )
    ]
    incoming = ExtractedJobPostingItem(
        title="Android Developer (Fresher)",
        level="fresher",
        required_skills=["Kotlin", "Jetpack Compose"],
        description="Join MoMo mobile team building native Android Kotlin apps.",
        source_url="https://momo.vn/careers/android-fresher",
    )
    repo = SpyJobSyncRepo([{"id": "comp-1", "name": "MoMo", "last_crawled_at": None}], postings)
    stats, _ = _run_batch(repo, {"comp-1": [incoming]}, _vec(0.95, 0.31225))

    assert stats.inserted == 0 and stats.refreshed_duplicates == 1
    assert repo.inserted_payloads == [] and repo.refreshed_ids == ["jp-fresher-1"]
    assert len(postings) == 1 and postings[0]["expires_at"] > existing_exp


def test_semantic_dedup_same_company_different_level_inserts_independently() -> None:
    """Same company + cosine=0.98 but fresher vs senior MUST NOT merge; inserts new JD."""
    postings = [_posting("jp-fresher-1", "comp-1", "Android Engineer", "fresher")]
    senior_jd = ExtractedJobPostingItem(
        title="Android Engineer",
        level="senior",
        required_skills=["Kotlin", "Coroutines", "Architecture"],
        description="Lead Android engineering for flagship VNG consumer apps.",
    )
    repo = SpyJobSyncRepo([{"id": "comp-1", "name": "VNG", "last_crawled_at": None}], postings)
    stats, _ = _run_batch(repo, {"comp-1": [senior_jd]}, _vec(0.98, 0.199))

    assert stats.inserted == 1 and stats.refreshed_duplicates == 0
    assert repo.inserted_payloads[0]["level"] == "senior" and len(postings) == 2


def test_unchanged_content_hash_skips_embedding_and_refreshes_lifecycle() -> None:
    """Identical content_hash skips embedding generation completely and refreshes expires_at."""
    jd = ExtractedJobPostingItem(
        title="Backend Python Developer",
        level="junior",
        required_skills=["Python", "FastAPI", "PostgreSQL"],
        description="Build reliable order-processing APIs in Python and FastAPI.",
    )
    postings = [
        _posting(
            "jp-hash-1",
            "comp-2",
            "Backend Python Developer",
            "junior",
            content_hash=compute_jd_content_hash("comp-2", jd),
            expires_at=_future_iso(days=5),
        )
    ]
    repo = SpyJobSyncRepo([{"id": "comp-2", "name": "Tiki", "last_crawled_at": None}], postings)
    stats, embed_calls = _run_batch(repo, {"comp-2": [jd]}, _vec(1.0, 0.0))

    assert embed_calls == 0 and stats.inserted == 0 and stats.refreshed_duplicates == 1
    assert repo.refreshed_ids == ["jp-hash-1"]


def test_soft_expiration_and_per_company_timeout_fault_isolation() -> None:
    """Soft-deactivates expired active JDs (no DELETE) and isolates per-company timeouts."""
    companies = [
        {"id": "c-newest", "name": "Newest Co", "last_crawled_at": "2026-11-20T00:00:00+00:00"},
        {"id": "c-timeout", "name": "Slow Co", "last_crawled_at": None},
        {"id": "c-oldest", "name": "Oldest Co", "last_crawled_at": "2026-10-01T00:00:00+00:00"},
    ]
    postings = [
        _posting(
            "jp-expired", "c-oldest", "Old Intern", "intern", expires_at="2020-01-01T00:00:00+00:00"
        ),
        _posting("jp-valid", "c-oldest", "Current DevOps", "mid", embedding=_vec(0.0, 1.0)),
    ]
    new_jd = ExtractedJobPostingItem(
        title="Junior Data Engineer",
        level="junior",
        required_skills=["Python", "SQL", "Airflow"],
        description="Maintain ETL pipelines and analytics tables for product teams.",
    )
    repo = SpyJobSyncRepo(companies, postings)
    plan = {"c-timeout": httpx.ReadTimeout("Jina 10s"), "c-oldest": [new_jd], "c-newest": []}
    stats, _ = _run_batch(repo, plan, _vec(1.0, 0.0), max_companies=3)

    assert stats.companies_scanned == 3 and stats.expired_deactivated == 1
    assert stats.failed_companies == 1 and stats.inserted == 1
    assert postings[0]["is_active"] is False and postings[1]["is_active"] is True
    assert len(postings) == 3 and repo.crawled_ids == ["c-oldest", "c-newest"]


def test_collector_fallback_from_careers_404_and_tavily_429(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """JdCollectorService falls back to root URL on /careers 404 and survives Tavily 429."""
    monkeypatch.setattr(settings, "TAVILY_API_KEY", "fake-tavily-key")
    seen_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        seen_urls.append(url)
        if url.endswith("/careers"):
            return httpx.Response(404)
        if "r.jina.ai" in url:
            return httpx.Response(
                200, text="Hiring Junior Python Developers with FastAPI and PostgreSQL."
            )
        return httpx.Response(429, json={"error": "rate_limited"})

    item = ExtractedJobPostingItem(
        title="Junior Python Backend Developer",
        level="junior",
        required_skills=["Python", "FastAPI"],
        description="Build FastAPI backend services with PostgreSQL.",
        source_url="https://acme.vn/jobs/python",
    )

    class FakeModels:
        async def generate_content(self, **_kwargs: Any) -> Any:
            return type("Resp", (), {"parsed": LLMExtractedJobBatch(jobs=[item])})()

    fake_gemini = type("Gemini", (), {"aio": type("Aio", (), {"models": FakeModels()})()})()

    async def _run() -> list[ExtractedJobPostingItem]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            collector = JdCollectorService(http_client=client, gemini_client=fake_gemini)  # type: ignore[arg-type]
            return await collector.collect_company_jobs(
                {"id": "c-acme", "name": "Acme VN", "website": "https://acme.vn"}
            )

    jobs = asyncio.run(_run())
    assert len(jobs) == 1 and jobs[0].title == "Junior Python Backend Developer"
    assert any(u.endswith("/careers") for u in seen_urls)
    assert any(u == "https://r.jina.ai/https://acme.vn" for u in seen_urls)
