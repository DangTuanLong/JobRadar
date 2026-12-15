"""Shared dry-run repository, 3-way checkpointing, and per-CV record builder."""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .dataset import BenchmarkCvSpec
from .explainability_metrics import evaluate_explainability_at_k
from .metrics import (
    mrr_at_k,
    ndcg_at_k,
    precision_at_k,
    rank_shift_metrics,
    web_evidence_coverage_at_k,
)

logger = logging.getLogger("benchmark.helpers")

CHECKPOINT_SCHEMA_VERSION = "3way_v2"


class DryRunMatchRepository:
    """Executes live Supabase RPC (dense or hybrid) while keeping match_results in memory."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner

    async def search_job_postings(
        self, query_embedding: list[float], **kwargs: Any
    ) -> list[dict[str, Any]]:
        return await self._inner.search_job_postings(query_embedding=query_embedding, **kwargs)

    async def save_match_results(
        self, job_id: str, profile_id: str, results: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        return [
            {"id": f"dryrun-{idx}", "job_id": job_id, "profile_id": profile_id, **item}
            for idx, item in enumerate(results, start=1)
        ]


def _is_three_way_record(record: Mapping[str, Any]) -> bool:
    return record.get("schema_version") == CHECKPOINT_SCHEMA_VERSION or (
        "hybrid_ndcg_at_5" in record
        and "dense_ndcg_at_5" in record
        and "full_citation_coverage_rate" in record
    )


def load_completed_checkpoints(checkpoint_path: Path, mode: str) -> dict[str, dict[str, Any]]:
    """Load completed 3-way per-CV records from a JSONL checkpoint matching the active mode."""
    if not checkpoint_path.is_file():
        return {}
    completed: dict[str, dict[str, Any]] = {}
    skipped_legacy = 0
    for line in checkpoint_path.read_text(encoding="utf-8").splitlines():
        raw = line.strip()
        if not raw:
            continue
        try:
            record = json.loads(raw)
        except json.JSONDecodeError:
            logger.warning("Skipping malformed checkpoint line in %s.", checkpoint_path)
            continue
        if (
            isinstance(record, dict)
            and record.get("status") == "completed"
            and record.get("mode") == mode
            and record.get("cv_id")
        ):
            if _is_three_way_record(record):
                completed[str(record["cv_id"])] = record
            else:
                skipped_legacy += 1
    if skipped_legacy:
        logger.info(
            "Skipped %d legacy 2-way checkpoint record(s) in %s; they will re-run as 3-way.",
            skipped_legacy,
            checkpoint_path,
        )
    return completed


def append_checkpoint(checkpoint_path: Path, record: Mapping[str, Any]) -> None:
    """Append a single CV benchmark record as one JSON line."""
    checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
    with checkpoint_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def join_candidate_metadata(state: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Attach retrieved company/job metadata onto saved match records."""
    meta_by_jp = {
        str(c.get("job_posting_id")): c for c in (state.get("retrieved_candidates") or [])
    }
    joined: list[dict[str, Any]] = []
    for match in state.get("saved_matches") or []:
        meta = meta_by_jp.get(str(match.get("job_posting_id")), {})
        joined.append(
            {
                "company_name": meta.get("company_name", "Unknown"),
                "job_title": meta.get("job_title", ""),
                "job_level": meta.get("job_level", ""),
                "required_skills": meta.get("required_skills") or [],
                "nice_to_have_skills": meta.get("nice_to_have_skills") or [],
                "job_description": meta.get("job_description") or meta.get("description") or "",
                "company_tech_stack": (
                    meta.get("company_tech_stack") or meta.get("tech_stack") or []
                ),
                "company_website": meta.get("company_website") or meta.get("website") or "",
                "source_url": meta.get("source_url") or "",
                **match,
            }
        )
    return joined


def build_cv_record(
    spec: BenchmarkCvSpec,
    *,
    mode: str,
    dense_matches: Sequence[Mapping[str, Any]],
    hybrid_matches: Sequence[Mapping[str, Any]],
    full_matches: Sequence[Mapping[str, Any]],
    cv_total_skills: int,
    full_total_skills: int,
    github_verified_skills: int,
    new_github_skills: int,
    latencies: Mapping[str, float],
    pdf_links: Sequence[str],
    base_profile: Mapping[str, Any] | None = None,
    full_profile: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble standardized per-CV 3-way metrics (Dense-Only vs Hybrid RRF vs JobRadar Full)."""
    dense_vs_hybrid = rank_shift_metrics(dense_matches, hybrid_matches, k=5)
    dense_vs_full = rank_shift_metrics(dense_matches, full_matches, k=5)
    dense_exp = evaluate_explainability_at_k(dense_matches, candidate_profile=base_profile, k=5)
    hybrid_exp = evaluate_explainability_at_k(hybrid_matches, candidate_profile=base_profile, k=5)
    full_exp = evaluate_explainability_at_k(full_matches, candidate_profile=full_profile, k=5)
    dense_top1 = dense_matches[0] if dense_matches else {}
    hybrid_top1 = hybrid_matches[0] if hybrid_matches else {}
    full_top1 = full_matches[0] if full_matches else {}

    ext_s = latencies["extraction_s"]
    enr_s = latencies["enrichment_s"]
    dense_emb_s = latencies["dense_embed_s"]
    dense_match_s = latencies["dense_match_s"]
    hybrid_match_s = latencies["hybrid_match_s"]
    full_emb_s = latencies["full_embed_s"]
    full_match_s = latencies["full_match_s"]

    return {
        "schema_version": CHECKPOINT_SCHEMA_VERSION,
        "branches": ["dense_baseline", "hybrid_rrf", "jobradar_full"],
        "cv_id": spec.cv_id,
        "domain": spec.domain,
        "expected_level": spec.expected_level,
        "mode": mode,
        "status": "completed",
        "error": "",
        "pdf_links_count": len(pdf_links),
        "cv_total_skills": cv_total_skills,
        "full_total_skills": full_total_skills,
        "github_verified_skills": github_verified_skills,
        "new_github_skills": new_github_skills,
        "extraction_s": round(ext_s, 3),
        "enrichment_s": round(enr_s, 3),
        "dense_embed_s": round(dense_emb_s, 3),
        "dense_match_s": round(dense_match_s, 3),
        "dense_total_s": round(ext_s + dense_emb_s + dense_match_s, 3),
        "hybrid_match_s": round(hybrid_match_s, 3),
        "hybrid_total_s": round(ext_s + dense_emb_s + hybrid_match_s, 3),
        "full_embed_s": round(full_emb_s, 3),
        "full_match_s": round(full_match_s, 3),
        "full_total_s": round(ext_s + enr_s + full_emb_s + full_match_s, 3),
        "dense_precision_at_5": precision_at_k(
            dense_matches, spec.expected_role_keywords, spec.expected_level, k=5
        ),
        "hybrid_precision_at_5": precision_at_k(
            hybrid_matches, spec.expected_role_keywords, spec.expected_level, k=5
        ),
        "full_precision_at_5": precision_at_k(
            full_matches, spec.expected_role_keywords, spec.expected_level, k=5
        ),
        "dense_mrr_at_5": mrr_at_k(
            dense_matches, spec.expected_role_keywords, spec.expected_level, k=5
        ),
        "hybrid_mrr_at_5": mrr_at_k(
            hybrid_matches, spec.expected_role_keywords, spec.expected_level, k=5
        ),
        "full_mrr_at_5": mrr_at_k(
            full_matches, spec.expected_role_keywords, spec.expected_level, k=5
        ),
        "dense_ndcg_at_5": ndcg_at_k(
            dense_matches, spec.expected_role_keywords, spec.expected_level, k=5
        ),
        "hybrid_ndcg_at_5": ndcg_at_k(
            hybrid_matches, spec.expected_role_keywords, spec.expected_level, k=5
        ),
        "full_ndcg_at_5": ndcg_at_k(
            full_matches, spec.expected_role_keywords, spec.expected_level, k=5
        ),
        "dense_vs_hybrid_jaccard": dense_vs_hybrid["top5_jaccard"],
        "dense_vs_hybrid_new_top5": dense_vs_hybrid["new_companies_entered_top5"],
        "dense_vs_hybrid_rank_delta": dense_vs_hybrid["avg_rank_delta"],
        "top5_jaccard": dense_vs_full["top5_jaccard"],
        "new_companies_in_top5": dense_vs_full["new_companies_entered_top5"],
        "avg_rank_delta": dense_vs_full["avg_rank_delta"],
        "dense_web_evidence_ratio": web_evidence_coverage_at_k(dense_matches, k=5),
        "hybrid_web_evidence_ratio": web_evidence_coverage_at_k(hybrid_matches, k=5),
        "full_web_evidence_ratio": web_evidence_coverage_at_k(full_matches, k=5),
        "dense_citation_coverage_rate": dense_exp["citation_coverage_rate"],
        "hybrid_citation_coverage_rate": hybrid_exp["citation_coverage_rate"],
        "full_citation_coverage_rate": full_exp["citation_coverage_rate"],
        "dense_evidence_faithfulness_rate": dense_exp["evidence_faithfulness_rate"],
        "hybrid_evidence_faithfulness_rate": hybrid_exp["evidence_faithfulness_rate"],
        "full_evidence_faithfulness_rate": full_exp["evidence_faithfulness_rate"],
        "dense_specificity_pass_rate": dense_exp["specificity_pass_rate"],
        "hybrid_specificity_pass_rate": hybrid_exp["specificity_pass_rate"],
        "full_specificity_pass_rate": full_exp["specificity_pass_rate"],
        "dense_top1_company": str(dense_top1.get("company_name") or ""),
        "dense_top1_score": int(dense_top1.get("match_score") or 0),
        "hybrid_top1_company": str(hybrid_top1.get("company_name") or ""),
        "hybrid_top1_score": int(hybrid_top1.get("match_score") or 0),
        "full_top1_company": str(full_top1.get("company_name") or ""),
        "full_top1_score": int(full_top1.get("match_score") or 0),
    }


def run_single_cv_offline(spec: BenchmarkCvSpec, index: int) -> dict[str, Any]:
    """Re-export offline 3-way simulation for backward-compatible callers."""
    from .offline_sim import run_single_cv_offline as _run_offline

    return _run_offline(spec, index)
