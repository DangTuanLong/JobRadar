"""Helpers for candidate ranking, company deduplication, and backward-compatible repo calls."""

from __future__ import annotations

import inspect
from typing import Any

from app.core.constants import MATCH_MAX_CANDIDATES_FOR_LLM


def clean_skill_list(skills: list[str]) -> list[str]:
    """Strip whitespace and deduplicate skill names case-insensitively while preserving order."""
    cleaned: list[str] = []
    seen: set[str] = set()
    for skill in skills:
        text = skill.strip()
        if text and text.lower() not in seen:
            seen.add(text.lower())
            cleaned.append(text)
    return cleaned


def candidate_rank_key(item: dict[str, Any]) -> tuple[float, float]:
    """Rank candidates by RRF score when available, falling back to cosine similarity."""
    sim = float(item.get("similarity") or 0.0)
    rrf_raw = item.get("rrf_score")
    primary = float(rrf_raw) if rrf_raw is not None else sim
    return (primary, sim)


def deduplicate_by_company(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep at most one highest-ranked posting per company, capped for LLM context."""
    ordered = sorted(candidates, key=candidate_rank_key, reverse=True)
    selected: list[dict[str, Any]] = []
    seen_companies: set[str] = set()
    for item in ordered:
        company_id = str(item.get("company_id") or "")
        if not company_id or company_id in seen_companies:
            continue
        seen_companies.add(company_id)
        selected.append(item)
        if len(selected) >= MATCH_MAX_CANDIDATES_FOR_LLM:
            break
    return selected


async def invoke_job_search(
    match_repo: Any,
    *,
    query_embedding: list[float],
    query_text: str,
    match_threshold: float,
    match_count: int,
    filter_level: str | None,
    retrieval_mode: str | None,
) -> list[dict[str, Any]]:
    """Call match_repo.search_job_postings while staying compatible with v1 test doubles."""
    kwargs: dict[str, Any] = {
        "query_embedding": query_embedding,
        "match_threshold": match_threshold,
        "match_count": match_count,
        "filter_level": filter_level,
    }
    try:
        params = inspect.signature(match_repo.search_job_postings).parameters
    except (TypeError, ValueError):
        params = {}
    accepts_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    if accepts_var_kw or "query_text" in params:
        kwargs["query_text"] = query_text
    if accepts_var_kw or "retrieval_mode" in params:
        kwargs["retrieval_mode"] = retrieval_mode
    return await match_repo.search_job_postings(**kwargs)
