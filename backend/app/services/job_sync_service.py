"""Round-Robin JD sync orchestrator with SHA-256 hashing and 3-condition semantic dedup."""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Awaitable, Callable, Mapping
from datetime import timedelta
from typing import Any

from app.core.constants import EMBEDDING_TASK_DOCUMENT
from app.core.logging import get_logger
from app.db.repositories.job_sync_repository import (
    DEFAULT_SEMANTIC_DEDUP_THRESHOLD,
    JD_EXPIRATION_DAYS,
    JobSyncRepository,
    utc_now,
)
from app.schemas.job_sync import (
    DEFAULT_SYNC_MAX_COMPANIES,
    ExtractedJobPostingItem,
    JobSyncStats,
)
from app.services.embedding_service import generate_embedding
from app.services.jd_collector_service import JdCollectorService

logger = get_logger(__name__)

DEFAULT_COMPANY_PACING_SECONDS = 1.5

EmbeddingFn = Callable[[str], Awaitable[list[float]]]


async def _default_document_embedding(text: str) -> list[float]:
    return await generate_embedding(text, task_type=EMBEDDING_TASK_DOCUMENT)


def compute_jd_content_hash(company_id: str, job: ExtractedJobPostingItem) -> str:
    """Compute deterministic SHA-256 hash of normalized JD fields for fast exact dedup."""
    norm_title = " ".join(job.title.strip().lower().split())
    norm_level = job.level.strip().lower()
    req_skills = ",".join(sorted(s.strip().lower() for s in job.required_skills if s.strip()))
    nice_skills = ",".join(sorted(s.strip().lower() for s in job.nice_to_have_skills if s.strip()))
    norm_desc = " ".join(job.description.strip().lower().split())
    parts = (
        company_id.strip().lower(),
        norm_title,
        norm_level,
        req_skills,
        nice_skills,
        norm_desc,
    )
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def build_job_posting_embedding_text(
    company: Mapping[str, Any],
    job: ExtractedJobPostingItem,
) -> str:
    """Build 768-dim document embedding text matching scripts/seed_knowledge_base.py."""
    required = ", ".join(job.required_skills)
    nice = ", ".join(job.nice_to_have_skills)
    stack_raw = company.get("tech_stack")
    stack = ", ".join(str(s) for s in stack_raw) if isinstance(stack_raw, list) else ""
    return (
        f"Job Title: {job.title}\n"
        f"Level: {job.level}\n"
        f"Company: {company.get('name') or ''}\n"
        f"Industry: {company.get('industry') or ''}\n"
        f"Location: {company.get('location') or ''}\n"
        f"Required Skills: {required}\n"
        f"Nice-to-have Skills: {nice}\n"
        f"Job Description: {job.description}\n"
        f"Company Tech Stack: {stack}\n"
        f"Company Culture: {company.get('culture_summary') or ''}"
    )


class JobSyncService:
    """Coordinates soft expiration, Round-Robin collection, semantic dedup, and pacing."""

    def __init__(
        self,
        *,
        sync_repo: JobSyncRepository | None = None,
        collector: JdCollectorService | None = None,
        embedding_fn: EmbeddingFn | None = None,
        similarity_threshold: float = DEFAULT_SEMANTIC_DEDUP_THRESHOLD,
        pacing_seconds: float = DEFAULT_COMPANY_PACING_SECONDS,
    ) -> None:
        self._repo = sync_repo if sync_repo is not None else JobSyncRepository()
        self._collector = collector if collector is not None else JdCollectorService()
        self._embedding_fn = embedding_fn or _default_document_embedding
        self._similarity_threshold = similarity_threshold
        self._pacing_seconds = max(0.0, pacing_seconds)

    async def _upsert_or_refresh_job(
        self,
        company: Mapping[str, Any],
        job: ExtractedJobPostingItem,
        stats: JobSyncStats,
    ) -> None:
        company_id = str(company["id"])
        content_hash = compute_jd_content_hash(company_id, job)

        exact_dup = await self._repo.find_exact_or_hash_duplicate(
            company_id=company_id,
            title=job.title,
            level=job.level,
            content_hash=content_hash,
        )
        if exact_dup is not None:
            await self._repo.refresh_duplicate_job_posting(
                str(exact_dup["id"]),
                content_hash=content_hash,
                source_url=job.source_url,
            )
            stats.refreshed_duplicates += 1
            return

        embedding_text = build_job_posting_embedding_text(company, job)
        vector = await self._embedding_fn(embedding_text)

        semantic_dup = await self._repo.find_semantic_duplicate(
            company_id=company_id,
            level=job.level,
            embedding=vector,
            similarity_threshold=self._similarity_threshold,
        )
        if semantic_dup is not None:
            logger.info(
                "Semantic duplicate JD for company=%s level=%s ('%s' ~ '%s', sim=%.3f).",
                company_id,
                job.level,
                job.title,
                semantic_dup.get("title"),
                float(semantic_dup.get("similarity") or 0.0),
            )
            await self._repo.refresh_duplicate_job_posting(
                str(semantic_dup["id"]),
                content_hash=content_hash,
                source_url=job.source_url,
            )
            stats.refreshed_duplicates += 1
            return

        now = utc_now()
        expires = now + timedelta(days=JD_EXPIRATION_DAYS)
        await self._repo.insert_job_posting(
            {
                "company_id": company_id,
                "title": job.title,
                "level": job.level,
                "required_skills": job.required_skills,
                "nice_to_have_skills": job.nice_to_have_skills,
                "description": job.description,
                "source_url": job.source_url,
                "is_active": True,
                "content_hash": content_hash,
                "last_seen_at": now.isoformat(),
                "expires_at": expires.isoformat(),
                "embedding": vector,
            }
        )
        stats.inserted += 1

    async def run_sync_batch(
        self,
        max_companies: int = DEFAULT_SYNC_MAX_COMPANIES,
        *,
        sync_run_id: str | None = None,
    ) -> JobSyncStats:
        """Execute one Round-Robin JD sync cycle with per-company fault isolation."""
        run_tag = sync_run_id or "manual"
        stats = JobSyncStats()
        stats.expired_deactivated = await self._repo.deactivate_expired_job_postings()

        companies = await self._repo.get_companies_for_sync(limit=max_companies)
        stats.companies_scanned = len(companies)

        for idx, company in enumerate(companies):
            company_id = str(company.get("id") or "")
            company_name = str(company.get("name") or company_id)
            try:
                extracted_jobs = await self._collector.collect_company_jobs(company)
                for job in extracted_jobs:
                    await self._upsert_or_refresh_job(company, job, stats)
                if company_id:
                    await self._repo.mark_company_crawled(company_id)
            except Exception as exc:
                stats.failed_companies += 1
                logger.warning(
                    "JD sync failed for company='%s' (id=%s, run=%s): %s",
                    company_name,
                    company_id,
                    run_tag,
                    exc,
                )

            if self._pacing_seconds > 0 and idx < len(companies) - 1:
                await asyncio.sleep(self._pacing_seconds)

        logger.info(
            "JD sync run=%s completed: scanned=%d inserted=%d refreshed=%d expired=%d failed=%d.",
            run_tag,
            stats.companies_scanned,
            stats.inserted,
            stats.refreshed_duplicates,
            stats.expired_deactivated,
            stats.failed_companies,
        )
        return stats


async def run_job_sync_background_task(
    *,
    max_companies: int,
    sync_run_id: str,
    service: JobSyncService,
) -> None:
    """Safe wrapper for FastAPI BackgroundTasks execution."""
    try:
        await service.run_sync_batch(max_companies=max_companies, sync_run_id=sync_run_id)
    except Exception as exc:
        logger.exception("Unhandled error in JD sync background run=%s", sync_run_id, exc_info=exc)
