"""Pure quantitative metrics for 3-way JobRadar Ablation Study.

Ground-Truth Graded Relevance Rule:
- rel = 2: `job_title` or `matched_skills` contains at least one keyword from
  `expected_role_keywords` AND `job_level` matches `expected_level` exactly (distance == 0).
- rel = 1: `job_title` or `matched_skills` contains at least one keyword from
  `expected_role_keywords` AND `job_level` is within +/- 1 adjacent tier along
  (intern, fresher, junior, mid, senior).
- rel = 0: specialization keyword missing OR level gap exceeds 1 tier.
"""

from __future__ import annotations

import math
import re
import statistics
from collections.abc import Mapping, Sequence
from typing import Any

from .aggregation import aggregate_experiment_metrics
from .explainability_metrics import (
    citation_coverage_rate,
    evaluate_explainability_at_k,
    evidence_faithfulness_rate,
    specificity_pass_rate,
)

LEVEL_ORDER: tuple[str, ...] = ("intern", "fresher", "junior", "mid", "senior")
_LEVEL_INDEX: dict[str, int] = {lvl: idx for idx, lvl in enumerate(LEVEL_ORDER)}

__all__ = [
    "LEVEL_ORDER",
    "aggregate_experiment_metrics",
    "citation_coverage_rate",
    "evaluate_explainability_at_k",
    "evidence_faithfulness_rate",
    "graded_relevance",
    "has_role_keyword_match",
    "is_level_compatible",
    "is_match_relevant",
    "mrr_at_k",
    "ndcg_at_k",
    "precision_at_k",
    "rank_shift_metrics",
    "specificity_pass_rate",
    "web_evidence_coverage_at_k",
]


def _level_distance(job_level: str | None, expected_level: str) -> int | None:
    norm_job = (job_level or "").strip().lower()
    norm_exp = expected_level.strip().lower()
    if norm_job not in _LEVEL_INDEX or norm_exp not in _LEVEL_INDEX:
        return None
    return abs(_LEVEL_INDEX[norm_job] - _LEVEL_INDEX[norm_exp])


def is_level_compatible(
    job_level: str | None,
    expected_level: str,
    *,
    max_distance: int = 1,
) -> bool:
    """Return True when job_level is within +/- max_distance tiers of expected_level."""
    dist = _level_distance(job_level, expected_level)
    return dist is not None and dist <= max_distance


def has_role_keyword_match(
    match: Mapping[str, Any],
    expected_role_keywords: Sequence[str],
) -> bool:
    """Check if job_title or matched_skills match any expected role keyword cleanly."""
    if not expected_role_keywords:
        return False
    haystack_parts = [str(match.get("job_title") or "")]
    skills = match.get("matched_skills") or []
    if isinstance(skills, Sequence) and not isinstance(skills, (str, bytes)):
        haystack_parts.extend(str(s) for s in skills)
    haystack = " | ".join(haystack_parts).lower()

    for keyword in expected_role_keywords:
        clean_kw = keyword.strip().lower()
        if not clean_kw:
            continue
        pattern = rf"(?<![a-z0-9]){re.escape(clean_kw)}(?![a-z0-9])"
        if re.search(pattern, haystack):
            return True
    return False


def graded_relevance(
    match: Mapping[str, Any],
    expected_role_keywords: Sequence[str],
    expected_level: str,
) -> int:
    """Return graded relevance score (2=exact level+role, 1=adjacent +/-1 level+role, 0=miss)."""
    if not has_role_keyword_match(match, expected_role_keywords):
        return 0
    dist = _level_distance(match.get("job_level"), expected_level)
    if dist is None or dist > 1:
        return 0
    return 2 if dist == 0 else 1


def is_match_relevant(
    match: Mapping[str, Any],
    expected_role_keywords: Sequence[str],
    expected_level: str,
) -> bool:
    """Evaluate binary ground-truth relevance (graded_relevance >= 1)."""
    return graded_relevance(match, expected_role_keywords, expected_level) >= 1


def precision_at_k(
    matches: Sequence[Mapping[str, Any]],
    expected_role_keywords: Sequence[str],
    expected_level: str,
    k: int = 5,
) -> float:
    """Compute Precision@K over the first k ranked matches."""
    if k <= 0 or not matches:
        return 0.0
    top_k = list(matches)[:k]
    relevant = sum(
        1
        for item in top_k
        if is_match_relevant(item, expected_role_keywords, expected_level)
    )
    return round(relevant / k, 4)


def mrr_at_k(
    matches: Sequence[Mapping[str, Any]],
    expected_role_keywords: Sequence[str],
    expected_level: str,
    k: int = 5,
) -> float:
    """Compute Mean Reciprocal Rank (1/rank of first relevant match) within Top-K."""
    if k <= 0 or not matches:
        return 0.0
    for rank, item in enumerate(list(matches)[:k], start=1):
        if is_match_relevant(item, expected_role_keywords, expected_level):
            return round(1.0 / rank, 4)
    return 0.0


def ndcg_at_k(
    matches: Sequence[Mapping[str, Any]],
    expected_role_keywords: Sequence[str],
    expected_level: str,
    k: int = 5,
) -> float:
    """Compute NDCG@K with graded relevance {0, 1, 2} against corpus-ideal k items at rel=2.

    Uses DCG@k = sum_{i=1..min(k,n)} (2**rel_i - 1) / log2(i + 1) divided by
    IDCG@k = sum_{i=1..k} (2**2 - 1) / log2(i + 1) so missing or merely adjacent
    matches are penalized consistently against an ideal Top-K of exact-tier matches.
    """
    if k <= 0 or not matches:
        return 0.0
    dcg = 0.0
    for rank, item in enumerate(list(matches)[:k], start=1):
        rel = graded_relevance(item, expected_role_keywords, expected_level)
        if rel > 0:
            dcg += ((2**rel) - 1) / math.log2(rank + 1)
    idcg = sum(((2**2) - 1) / math.log2(rank + 1) for rank in range(1, k + 1))
    return round(dcg / idcg, 4) if idcg > 0.0 else 0.0


def _company_key(match: Mapping[str, Any]) -> str:
    company_id = str(match.get("company_id") or "").strip().lower()
    if company_id:
        return company_id
    return str(match.get("company_name") or "").strip().lower()


def rank_shift_metrics(
    baseline_matches: Sequence[Mapping[str, Any]],
    full_matches: Sequence[Mapping[str, Any]],
    k: int = 5,
) -> dict[str, float | int]:
    """Measure Top-K Jaccard similarity, new Top-K entrants, and average rank shift."""
    if k <= 0:
        return {"top5_jaccard": 1.0, "new_companies_entered_top5": 0, "avg_rank_delta": 0.0}

    base_all_keys = [_company_key(m) for m in baseline_matches if _company_key(m)]
    full_all_keys = [_company_key(m) for m in full_matches if _company_key(m)]
    base_top = base_all_keys[:k]
    full_top = full_all_keys[:k]

    base_set, full_set = set(base_top), set(full_top)
    union = base_set | full_set
    jaccard = len(base_set & full_set) / len(union) if union else 1.0
    new_entrants = len(full_set - base_set)

    base_rank_map: dict[str, int] = {}
    for rank, key in enumerate(base_all_keys, start=1):
        base_rank_map.setdefault(key, rank)

    absent_rank = max(len(base_all_keys), k) + 1
    deltas = [
        abs(base_rank_map.get(key, absent_rank) - full_rank)
        for full_rank, key in enumerate(full_top, start=1)
    ]
    avg_delta = statistics.mean(deltas) if deltas else 0.0

    return {
        "top5_jaccard": round(jaccard, 4),
        "new_companies_entered_top5": new_entrants,
        "avg_rank_delta": round(avg_delta, 4),
    }


def web_evidence_coverage_at_k(
    matches: Sequence[Mapping[str, Any]],
    k: int = 5,
) -> float:
    """Compute the ratio of Top-K matches backed by at least one web_evidence snippet."""
    if k <= 0 or not matches:
        return 0.0
    top_k = list(matches)[:k]
    covered = sum(1 for item in top_k if bool(item.get("web_evidence")))
    return round(covered / len(top_k), 4)
