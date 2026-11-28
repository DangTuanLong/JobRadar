"""Async repository for Round-Robin JD synchronization, semantic dedup, and soft expiration."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from supabase import Client

from app.db.supabase_client import execute_supabase_query, get_supabase_client

TABLE_COMPANIES = "companies"
TABLE_JOB_POSTINGS = "job_postings"
RPC_FIND_DUPLICATE_JOB_POSTING = "find_duplicate_job_posting"

DEFAULT_SEMANTIC_DEDUP_THRESHOLD = 0.92
JD_EXPIRATION_DAYS = 30


def utc_now() -> datetime:
    """Return timezone-aware current UTC datetime."""
    return datetime.now(UTC)


class JobSyncRepository:
    """Data access layer for company Round-Robin scheduling and JD lifecycle management."""

    def __init__(self, client: Client | None = None) -> None:
        self._client = client

    @property
    def client(self) -> Client:
        return self._client if self._client is not None else get_supabase_client()

    async def get_companies_for_sync(self, limit: int = 6) -> list[dict[str, Any]]:
        """Fetch top N companies ordered by last_crawled_at ASC NULLS FIRST (Round-Robin)."""
        select_cols = (
            "id, name, website, industry, location, tech_stack, culture_summary, last_crawled_at"
        )
        response = await execute_supabase_query(
            "get_companies_for_sync",
            lambda: (
                self.client.table(TABLE_COMPANIES)
                .select(select_cols)
                .order("last_crawled_at", desc=False, nullsfirst=True)
                .limit(limit)
                .execute()
            ),
        )
        return list(response.data or [])

    async def mark_company_crawled(
        self,
        company_id: str,
        crawled_at_iso: str | None = None,
    ) -> None:
        """Update companies.last_crawled_at after completing a crawl cycle."""
        timestamp = crawled_at_iso or utc_now().isoformat()
        await execute_supabase_query(
            "mark_company_crawled",
            lambda: (
                self.client.table(TABLE_COMPANIES)
                .update({"last_crawled_at": timestamp})
                .eq("id", company_id)
                .execute()
            ),
        )

    async def deactivate_expired_job_postings(self, now_iso: str | None = None) -> int:
        """Soft-deactivate active job postings past expires_at (never hard DELETE)."""
        active_now = now_iso or utc_now().isoformat()
        response = await execute_supabase_query(
            "deactivate_expired_job_postings",
            lambda: (
                self.client.table(TABLE_JOB_POSTINGS)
                .update({"is_active": False})
                .eq("is_active", True)
                .lt("expires_at", active_now)
                .execute()
            ),
        )
        return len(response.data or [])

    async def find_exact_or_hash_duplicate(
        self,
        company_id: str,
        title: str,
        level: str,
        content_hash: str,
    ) -> dict[str, Any] | None:
        """Find existing JD by content_hash or exact (company_id, lower(title), level)."""
        response = await execute_supabase_query(
            "find_exact_or_hash_duplicate",
            lambda: (
                self.client.table(TABLE_JOB_POSTINGS)
                .select("id, title, level, content_hash, is_active")
                .eq("company_id", company_id)
                .execute()
            ),
        )
        rows = list(response.data or [])
        norm_title = title.strip().lower()
        norm_level = level.strip().lower()

        for row in rows:
            row_hash = str(row.get("content_hash") or "")
            if content_hash and row_hash == content_hash:
                return dict(row)
            row_title = str(row.get("title") or "").strip().lower()
            row_level = str(row.get("level") or "").strip().lower()
            if row_level == norm_level and row_title == norm_title:
                return dict(row)
        return None

    async def find_semantic_duplicate(
        self,
        company_id: str,
        level: str,
        embedding: list[float],
        similarity_threshold: float = DEFAULT_SEMANTIC_DEDUP_THRESHOLD,
    ) -> dict[str, Any] | None:
        """Call RPC find_duplicate_job_posting (same company_id + level + cosine >= 0.92)."""
        params: dict[str, Any] = {
            "p_company_id": company_id,
            "p_level": level,
            "p_embedding": embedding,
            "p_similarity_threshold": similarity_threshold,
        }
        response = await execute_supabase_query(
            "find_duplicate_job_posting",
            lambda: self.client.rpc(RPC_FIND_DUPLICATE_JOB_POSTING, params).execute(),
        )
        rows = list(response.data or [])
        return dict(rows[0]) if rows else None

    async def refresh_duplicate_job_posting(
        self,
        job_posting_id: str,
        *,
        content_hash: str | None = None,
        source_url: str | None = None,
        now_dt: datetime | None = None,
    ) -> dict[str, Any] | None:
        """Refresh last_seen_at, extend expires_at (+30d), and ensure is_active = TRUE."""
        current = now_dt or utc_now()
        expires = current + timedelta(days=JD_EXPIRATION_DAYS)
        update_payload: dict[str, Any] = {
            "is_active": True,
            "last_seen_at": current.isoformat(),
            "expires_at": expires.isoformat(),
        }
        if content_hash:
            update_payload["content_hash"] = content_hash
        if source_url:
            update_payload["source_url"] = source_url

        response = await execute_supabase_query(
            "refresh_duplicate_job_posting",
            lambda: (
                self.client.table(TABLE_JOB_POSTINGS)
                .update(update_payload)
                .eq("id", job_posting_id)
                .execute()
            ),
        )
        rows = list(response.data or [])
        return dict(rows[0]) if rows else None

    async def insert_job_posting(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Insert a new active job posting row with its 768-dim vector embedding."""
        response = await execute_supabase_query(
            "insert_job_posting",
            lambda: self.client.table(TABLE_JOB_POSTINGS).insert(payload).execute(),
        )
        rows = list(response.data or [])
        return dict(rows[0]) if rows else payload
