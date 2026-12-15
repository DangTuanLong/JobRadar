"""Summary aggregation helpers for 3-way (Dense-Only vs Hybrid RRF vs JobRadar Full) benchmark."""

from __future__ import annotations

import statistics
from collections.abc import Mapping, Sequence
from typing import Any

from .explainability_metrics import aggregate_explainability_metrics


def _mean(values: Sequence[float]) -> float:
    return round(float(statistics.mean(values)), 4) if values else 0.0


def _median(values: Sequence[float]) -> float:
    return round(float(statistics.median(values)), 4) if values else 0.0


def _rel_pct(baseline: float, target: float) -> float:
    if baseline == 0.0:
        return 0.0 if target == 0.0 else 100.0
    return round(((target - baseline) / baseline) * 100.0, 2)


def _metric_vals(records: Sequence[Mapping[str, Any]], *keys: str) -> list[float]:
    values: list[float] = []
    for record in records:
        val: Any = 0.0
        for key in keys:
            if key in record and record[key] is not None:
                val = record[key]
                break
        values.append(float(val or 0.0))
    return values


def aggregate_experiment_metrics(records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Aggregate per-CV records into mean/median 3-way Ablation Study summary metrics."""
    completed = [r for r in records if r.get("status") == "completed"]
    failed_count = len(records) - len(completed)

    dense_p5 = _mean(_metric_vals(completed, "dense_precision_at_5", "baseline_precision_at_5"))
    hybrid_p5 = _mean(_metric_vals(completed, "hybrid_precision_at_5"))
    full_p5 = _mean(_metric_vals(completed, "full_precision_at_5"))

    dense_mrr = _mean(_metric_vals(completed, "dense_mrr_at_5", "baseline_mrr_at_5"))
    hybrid_mrr = _mean(_metric_vals(completed, "hybrid_mrr_at_5"))
    full_mrr = _mean(_metric_vals(completed, "full_mrr_at_5"))

    dense_ndcg = _mean(_metric_vals(completed, "dense_ndcg_at_5"))
    hybrid_ndcg = _mean(_metric_vals(completed, "hybrid_ndcg_at_5"))
    full_ndcg = _mean(_metric_vals(completed, "full_ndcg_at_5"))

    dense_top1 = _mean(_metric_vals(completed, "dense_top1_score", "baseline_top1_score"))
    hybrid_top1 = _mean(_metric_vals(completed, "hybrid_top1_score"))
    full_top1 = _mean(_metric_vals(completed, "full_top1_score"))

    total_full_skills = sum(int(r.get("full_total_skills") or 0) for r in completed)
    total_gh_verified = sum(int(r.get("github_verified_skills") or 0) for r in completed)
    gh_ratio = round(total_gh_verified / total_full_skills, 4) if total_full_skills > 0 else 0.0

    dense_total_s = _metric_vals(completed, "dense_total_s", "baseline_total_s")
    hybrid_total_s = _metric_vals(completed, "hybrid_total_s")
    full_total_s = _metric_vals(completed, "full_total_s")

    return {
        "total_cvs": len(records),
        "completed_cvs": len(completed),
        "failed_cvs": failed_count,
        "dense_precision_at_5": dense_p5,
        "hybrid_precision_at_5": hybrid_p5,
        "full_precision_at_5": full_p5,
        "baseline_precision_at_5": dense_p5,
        "hybrid_vs_dense_precision_delta": round(hybrid_p5 - dense_p5, 4),
        "hybrid_vs_dense_precision_rel_pct": _rel_pct(dense_p5, hybrid_p5),
        "precision_at_5_delta": round(full_p5 - dense_p5, 4),
        "precision_at_5_rel_pct": _rel_pct(dense_p5, full_p5),
        "dense_mrr_at_5": dense_mrr,
        "hybrid_mrr_at_5": hybrid_mrr,
        "full_mrr_at_5": full_mrr,
        "baseline_mrr_at_5": dense_mrr,
        "hybrid_vs_dense_mrr_delta": round(hybrid_mrr - dense_mrr, 4),
        "hybrid_vs_dense_mrr_rel_pct": _rel_pct(dense_mrr, hybrid_mrr),
        "mrr_at_5_delta": round(full_mrr - dense_mrr, 4),
        "mrr_at_5_rel_pct": _rel_pct(dense_mrr, full_mrr),
        "dense_ndcg_at_5": dense_ndcg,
        "hybrid_ndcg_at_5": hybrid_ndcg,
        "full_ndcg_at_5": full_ndcg,
        "hybrid_vs_dense_ndcg_delta": round(hybrid_ndcg - dense_ndcg, 4),
        "hybrid_vs_dense_ndcg_rel_pct": _rel_pct(dense_ndcg, hybrid_ndcg),
        "ndcg_at_5_delta": round(full_ndcg - dense_ndcg, 4),
        "ndcg_at_5_rel_pct": _rel_pct(dense_ndcg, full_ndcg),
        "dense_top1_score_mean": dense_top1,
        "hybrid_top1_score_mean": hybrid_top1,
        "full_top1_score_mean": full_top1,
        "top1_score_delta": round(full_top1 - dense_top1, 4),
        "top1_score_rel_pct": _rel_pct(dense_top1, full_top1),
        "dense_web_evidence_top5_ratio": _mean(
            _metric_vals(completed, "dense_web_evidence_ratio", "baseline_web_evidence_ratio")
        ),
        "hybrid_web_evidence_top5_ratio": _mean(
            _metric_vals(completed, "hybrid_web_evidence_ratio")
        ),
        "full_web_evidence_top5_ratio": _mean(_metric_vals(completed, "full_web_evidence_ratio")),
        "avg_cv_skills": _mean(_metric_vals(completed, "cv_total_skills")),
        "avg_full_skills": _mean(_metric_vals(completed, "full_total_skills")),
        "avg_github_verified_skills": _mean(_metric_vals(completed, "github_verified_skills")),
        "github_verified_ratio": gh_ratio,
        "avg_new_github_skills": _mean(_metric_vals(completed, "new_github_skills")),
        "mean_dense_vs_hybrid_jaccard": _mean(
            _metric_vals(completed, "dense_vs_hybrid_jaccard")
        ),
        "mean_dense_vs_hybrid_new_top5": _mean(
            _metric_vals(completed, "dense_vs_hybrid_new_top5")
        ),
        "mean_dense_vs_hybrid_rank_delta": _mean(
            _metric_vals(completed, "dense_vs_hybrid_rank_delta")
        ),
        "mean_top5_jaccard": _mean(_metric_vals(completed, "top5_jaccard")),
        "mean_new_companies_in_top5": _mean(_metric_vals(completed, "new_companies_in_top5")),
        "mean_rank_delta": _mean(_metric_vals(completed, "avg_rank_delta")),
        "latency_mean_s": {
            "extraction": _mean(_metric_vals(completed, "extraction_s")),
            "enrichment": _mean(_metric_vals(completed, "enrichment_s")),
            "dense_embed": _mean(_metric_vals(completed, "dense_embed_s", "baseline_embed_s")),
            "dense_match": _mean(_metric_vals(completed, "dense_match_s", "baseline_match_s")),
            "dense_total": _mean(dense_total_s),
            "hybrid_match": _mean(_metric_vals(completed, "hybrid_match_s")),
            "hybrid_total": _mean(hybrid_total_s),
            "full_embed": _mean(_metric_vals(completed, "full_embed_s")),
            "full_match": _mean(_metric_vals(completed, "full_match_s")),
            "full_total": _mean(full_total_s),
        },
        "latency_median_s": {
            "extraction": _median(_metric_vals(completed, "extraction_s")),
            "enrichment": _median(_metric_vals(completed, "enrichment_s")),
            "dense_embed": _median(_metric_vals(completed, "dense_embed_s", "baseline_embed_s")),
            "dense_match": _median(_metric_vals(completed, "dense_match_s", "baseline_match_s")),
            "dense_total": _median(dense_total_s),
            "hybrid_match": _median(_metric_vals(completed, "hybrid_match_s")),
            "hybrid_total": _median(hybrid_total_s),
            "full_embed": _median(_metric_vals(completed, "full_embed_s")),
            "full_match": _median(_metric_vals(completed, "full_match_s")),
            "full_total": _median(full_total_s),
        },
        **aggregate_explainability_metrics(completed),
    }
