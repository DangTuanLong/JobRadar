"""Async repository for pgvector/hybrid job search RPC and match_results persistence."""

from __future__ import annotations

from typing import Any

from supabase import Client

from app.core.constants import (
    MATCH_HYBRID_RRF_K,
    MATCH_HYBRID_WEIGHT_FTS,
    MATCH_HYBRID_WEIGHT_VECTOR,
    MATCH_RETRIEVAL_MODE_DENSE,
)
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.db.repositories.hybrid_query import (
    build_hybrid_query_text,
    normalize_retrieval_mode,
)
from app.db.supabase_client import execute_supabase_query, get_supabase_client

logger = get_logger(__name__)

TABLE_ANALYSIS_JOBS = "analysis_jobs"
TABLE_CANDIDATE_PROFILES = "candidate_profiles"
TABLE_MATCH_RESULTS = "match_results"
RPC_MATCH_JOB_POSTINGS = "match_job_postings"
RPC_MATCH_JOB_POSTINGS_HYBRID = "match_job_postings_hybrid"
DEFAULT_MATCH_THRESHOLD = 0.45
DEFAULT_MATCH_COUNT = 15

__all__ = [
    "DEFAULT_MATCH_COUNT",
    "DEFAULT_MATCH_THRESHOLD",
    "MatchRepository",
    "RPC_MATCH_JOB_POSTINGS",
    "RPC_MATCH_JOB_POSTINGS_HYBRID",
    "TABLE_ANALYSIS_JOBS",
    "TABLE_MATCH_RESULTS",
    "build_hybrid_query_text",
    "normalize_retrieval_mode",
]


class MatchRepository:
    """Data access layer for vector/hybrid job retrieval and match_results."""

    def __init__(self, client: Client | None = None) -> None:
        self._client = client

    @property
    def client(self) -> Client:
        return self._client if self._client is not None else get_supabase_client()

    async def _search_dense_rpc(
        self,
        query_embedding: list[float],
        match_threshold: float,
        match_count: int,
        filter_level: str | None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "query_embedding": query_embedding,
            "match_threshold": match_threshold,
            "match_count": match_count,
            "filter_level": filter_level,
        }
        response = await execute_supabase_query(
            "search_job_postings",
            lambda: self.client.rpc(RPC_MATCH_JOB_POSTINGS, params).execute(),
        )
        return list(response.data or [])

    async def search_job_postings(
        self,
        query_embedding: list[float],
        match_threshold: float = DEFAULT_MATCH_THRESHOLD,
        match_count: int = DEFAULT_MATCH_COUNT,
        filter_level: str | None = None,
        *,
        query_text: str | None = None,
        retrieval_mode: str | None = None,
        rrf_k: int = MATCH_HYBRID_RRF_K,
        weight_vector: float = MATCH_HYBRID_WEIGHT_VECTOR,
        weight_fts: float = MATCH_HYBRID_WEIGHT_FTS,
    ) -> list[dict[str, Any]]:
        """Retrieve candidate job postings via Hybrid RRF RPC with dense pgvector fallback."""
        active_mode = normalize_retrieval_mode(retrieval_mode)
        clean_query_text = (query_text or "").strip()

        if active_mode == MATCH_RETRIEVAL_MODE_DENSE or not clean_query_text:
            return await self._search_dense_rpc(
                query_embedding, match_threshold, match_count, filter_level
            )

        hybrid_params: dict[str, Any] = {
            "query_embedding": query_embedding,
            "query_text": clean_query_text,
            "match_threshold": match_threshold,
            "match_count": match_count,
            "filter_level": filter_level,
            "rrf_k": rrf_k,
            "weight_vector": weight_vector,
            "weight_fts": weight_fts,
        }
        try:
            response = await execute_supabase_query(
                "search_job_postings_hybrid",
                lambda: self.client.rpc(RPC_MATCH_JOB_POSTINGS_HYBRID, hybrid_params).execute(),
            )
            return list(response.data or [])
        except AppException as exc:
            logger.warning(
                "Hybrid RPC %s failed (%s); falling back to dense %s.",
                RPC_MATCH_JOB_POSTINGS_HYBRID,
                exc.message,
                RPC_MATCH_JOB_POSTINGS,
            )
            return await self._search_dense_rpc(
                query_embedding, match_threshold, match_count, filter_level
            )

    async def save_match_results(
        self,
        job_id: str,
        profile_id: str,
        results: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Persist evaluated match results for an analysis job."""
        if not results:
            return []

        rows: list[dict[str, Any]] = []
        for item in results:
            row: dict[str, Any] = {
                "job_id": job_id,
                "profile_id": profile_id,
                "company_id": item["company_id"],
                "job_posting_id": item.get("job_posting_id"),
                "match_score": int(item["match_score"]),
                "score_breakdown": (
                    item["score_breakdown"] if item.get("score_breakdown") is not None else {}
                ),
                "matched_skills": (
                    item["matched_skills"] if item.get("matched_skills") is not None else []
                ),
                "missing_skills": (
                    item["missing_skills"] if item.get("missing_skills") is not None else []
                ),
                "reasoning": item.get("reasoning"),
                "web_evidence": (
                    item["web_evidence"] if item.get("web_evidence") is not None else {}
                ),
                "explanation_details": (
                    item["explanation_details"]
                    if isinstance(item.get("explanation_details"), dict)
                    else {}
                ),
            }
            rows.append(row)

        response = await execute_supabase_query(
            "save_match_results",
            lambda: self.client.table(TABLE_MATCH_RESULTS).insert(rows).execute(),
        )
        return list(response.data or [])

    async def get_match_results_by_job(
        self,
        job_id: str,
        user_id: str,
    ) -> list[dict[str, Any]]:
        """Fetch match results for a job owned by the user, sorted by match_score desc."""
        job_ownership = await execute_supabase_query(
            "verify_job_ownership",
            lambda: (
                self.client.table(TABLE_ANALYSIS_JOBS)
                .select("id")
                .eq("id", job_id)
                .eq("user_id", user_id)
                .limit(1)
                .execute()
            ),
        )
        if not job_ownership.data:
            return []

        select_query = (
            "*, "
            "companies(id, name, website, industry, size_range, location, tech_stack), "
            "job_postings(id, title, level, source_url)"
        )
        response = await execute_supabase_query(
            "get_match_results_by_job",
            lambda: (
                self.client.table(TABLE_MATCH_RESULTS)
                .select(select_query)
                .eq("job_id", job_id)
                .order("match_score", desc=True)
                .execute()
            ),
        )
        return list(response.data or [])

    async def get_match_detail_for_user(
        self,
        match_id: str,
        user_id: str,
    ) -> dict[str, Any] | None:
        """Fetch a single match_result with JD, company, and profile if owned by user_id."""
        select_query = (
            "*, "
            "companies(id, name, website, industry, size_range, location, tech_stack, "
            "description), "
            "job_postings(id, title, level, required_skills, nice_to_have_skills, "
            "description, source_url), "
            "candidate_profiles(id, user_id, full_name, headline, years_of_experience, "
            "skills, experiences, external_links, enrichment_summary, profile_summary, updated_at)"
        )
        response = await execute_supabase_query(
            "get_match_detail_for_user",
            lambda: (
                self.client.table(TABLE_MATCH_RESULTS)
                .select(select_query)
                .eq("id", match_id)
                .limit(1)
                .execute()
            ),
        )
        rows = list(response.data or [])
        if not rows:
            return None

        row = dict(rows[0])
        embedded_profile = row.get("candidate_profiles")
        if isinstance(embedded_profile, dict) and "user_id" in embedded_profile:
            if str(embedded_profile.get("user_id") or "") != user_id:
                return None
            return row

        profile_id = str(row.get("profile_id") or "")
        if not profile_id:
            return None

        prof_response = await execute_supabase_query(
            "verify_match_profile_ownership",
            lambda: (
                self.client.table(TABLE_CANDIDATE_PROFILES)
                .select("*")
                .eq("id", profile_id)
                .eq("user_id", user_id)
                .limit(1)
                .execute()
            ),
        )
        prof_rows = list(prof_response.data or [])
        if not prof_rows:
            return None

        row["candidate_profiles"] = dict(prof_rows[0])
        return row
