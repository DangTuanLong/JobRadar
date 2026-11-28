"""Offline unit tests for 3-way benchmark dataset, NDCG@5 metrics, resume, and reporting."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from .dataset import BENCHMARK_DATASET, generate_cv_pdf
from .metrics import (
    aggregate_experiment_metrics,
    graded_relevance,
    has_role_keyword_match,
    is_level_compatible,
    mrr_at_k,
    ndcg_at_k,
    precision_at_k,
    rank_shift_metrics,
    web_evidence_coverage_at_k,
)
from .report_generator import generate_benchmark_reports
from .runner import append_checkpoint, run_benchmark


def test_dataset_covers_12_diverse_specs_and_pdf_hidden_links() -> None:
    from app.services.cv_parser_service import extract_pdf_links_sync

    assert len(BENCHMARK_DATASET) == 12
    levels = {spec.expected_level for spec in BENCHMARK_DATASET}
    assert levels == {"intern", "fresher", "junior", "mid"}

    first_three = BENCHMARK_DATASET[:3]
    assert len({s.domain for s in first_three}) == 3
    assert len({s.expected_level for s in first_three}) == 3

    for spec in BENCHMARK_DATASET:
        pdf_bytes = generate_cv_pdf(spec)
        assert pdf_bytes.startswith(b"%PDF-")
        links = extract_pdf_links_sync(pdf_bytes)
        assert spec.github_url in links


def test_precision_and_graded_relevance_rules() -> None:
    assert is_level_compatible("intern", "fresher")
    assert is_level_compatible("fresher", "junior")
    assert not is_level_compatible("intern", "mid")
    assert not is_level_compatible(None, "fresher")

    tailwind_match = {"job_title": "Frontend Developer", "matched_skills": ["Tailwind CSS"]}
    assert not has_role_keyword_match(tailwind_match, ("ai", "pytorch"))
    ai_match = {"job_title": "AI / Generative AI Engineer", "matched_skills": ["PyTorch"]}
    assert has_role_keyword_match(ai_match, ("ai", "pytorch"))

    exact = {"job_title": "Android Developer", "job_level": "fresher", "matched_skills": []}
    adjacent = {"job_title": "Android Engineer", "job_level": "junior", "matched_skills": []}
    far = {"job_title": "Senior Android", "job_level": "senior", "matched_skills": []}
    wrong_role = {"job_title": "Backend Java", "job_level": "fresher", "matched_skills": []}

    assert graded_relevance(exact, ("android", "kotlin"), "fresher") == 2
    assert graded_relevance(adjacent, ("android", "kotlin"), "fresher") == 1
    assert graded_relevance(far, ("android", "kotlin"), "fresher") == 0
    assert graded_relevance(wrong_role, ("android", "kotlin"), "fresher") == 0

    matches = [exact, adjacent, wrong_role, far, exact]
    assert precision_at_k(matches, ("android", "kotlin"), "fresher", k=5) == 0.6


def test_ndcg_at_k_rewards_exact_level_and_earlier_ranks() -> None:
    exact = {"job_title": "Python Backend", "job_level": "junior", "matched_skills": ["Python"]}
    adj = {"job_title": "Python Backend", "job_level": "mid", "matched_skills": ["Python"]}
    miss = {"job_title": "Frontend React", "job_level": "junior", "matched_skills": ["React"]}

    assert ndcg_at_k([exact] * 5, ("python", "backend"), "junior", k=5) == 1.0
    assert ndcg_at_k([adj] * 5, ("python", "backend"), "junior", k=5) == 0.3333
    assert ndcg_at_k([miss] * 5, ("python", "backend"), "junior", k=5) == 0.0
    assert ndcg_at_k([], ("python",), "junior", k=5) == 0.0

    # Putting rel=2 at rank 1 outperforms putting rel=1 at rank 1 and rel=2 at rank 2.
    better_order = ndcg_at_k([exact, adj, miss, miss, miss], ("python",), "junior", k=5)
    worse_order = ndcg_at_k([adj, exact, miss, miss, miss], ("python",), "junior", k=5)
    assert better_order > worse_order > 0.0


def test_mrr_at_k_and_rank_shift_metrics() -> None:
    misses_then_hit = [
        {"job_title": "DevOps Engineer", "job_level": "mid", "matched_skills": ["Docker"]},
        {"job_title": "QA Engineer", "job_level": "junior", "matched_skills": ["Selenium"]},
        {"job_title": "Backend Python", "job_level": "junior", "matched_skills": ["Python"]},
    ]
    assert mrr_at_k(misses_then_hit, ("python", "backend"), "junior", k=5) == 0.3333
    assert mrr_at_k([], ("python",), "junior", k=5) == 0.0

    baseline = [{"company_id": f"c{i}"} for i in range(1, 6)]
    full = [
        {"company_id": "c1"},
        {"company_id": "c6"},
        {"company_id": "c3"},
        {"company_id": "c2"},
        {"company_id": "c7"},
    ]
    shift = rank_shift_metrics(baseline, full, k=5)
    assert shift["top5_jaccard"] == 0.4286
    assert shift["new_companies_entered_top5"] == 2
    assert shift["avg_rank_delta"] == 1.4

    cov = web_evidence_coverage_at_k(
        [{"web_evidence": [{"title": "x"}]}, {"web_evidence": []}, {"web_evidence": [{"t": "y"}]}],
        k=5,
    )
    assert cov == 0.6667


def test_aggregate_experiment_metrics_3way_and_failed_resilience() -> None:
    records = [
        {
            "cv_id": "cv_1",
            "status": "completed",
            "dense_precision_at_5": 0.4,
            "hybrid_precision_at_5": 0.6,
            "full_precision_at_5": 0.8,
            "dense_mrr_at_5": 0.5,
            "hybrid_mrr_at_5": 1.0,
            "full_mrr_at_5": 1.0,
            "dense_ndcg_at_5": 0.4,
            "hybrid_ndcg_at_5": 0.65,
            "full_ndcg_at_5": 0.85,
            "dense_top1_score": 68,
            "hybrid_top1_score": 76,
            "full_top1_score": 88,
            "dense_web_evidence_ratio": 0.0,
            "hybrid_web_evidence_ratio": 0.0,
            "full_web_evidence_ratio": 1.0,
            "cv_total_skills": 4,
            "full_total_skills": 6,
            "github_verified_skills": 4,
            "new_github_skills": 2,
            "dense_vs_hybrid_jaccard": 0.6,
            "dense_vs_hybrid_new_top5": 2,
            "dense_vs_hybrid_rank_delta": 1.0,
            "top5_jaccard": 0.4286,
            "new_companies_in_top5": 2,
            "avg_rank_delta": 1.2,
            "extraction_s": 2.0,
            "enrichment_s": 1.5,
            "dense_embed_s": 0.3,
            "dense_match_s": 3.0,
            "dense_total_s": 5.3,
            "hybrid_match_s": 3.2,
            "hybrid_total_s": 5.5,
            "full_embed_s": 0.4,
            "full_match_s": 5.0,
            "full_total_s": 8.9,
        },
        {"cv_id": "cv_2", "status": "failed", "error": "rate_limit"},
    ]
    agg = aggregate_experiment_metrics(records)
    assert agg["total_cvs"] == 2
    assert agg["completed_cvs"] == 1
    assert agg["failed_cvs"] == 1
    assert agg["dense_ndcg_at_5"] == 0.4
    assert agg["hybrid_ndcg_at_5"] == 0.65
    assert agg["full_ndcg_at_5"] == 0.85
    assert agg["precision_at_5_delta"] == 0.4
    assert agg["precision_at_5_rel_pct"] == 100.0
    assert agg["github_verified_ratio"] == round(4 / 6, 4)


@pytest.mark.asyncio
async def test_offline_3way_runner_resume_skips_legacy_and_writes_reports(tmp_path: Path) -> None:
    ckpt_file = tmp_path / "checkpoint.jsonl"
    first_run = await run_benchmark(
        mode="offline",
        limit=2,
        output_dir=tmp_path,
        checkpoint_path=ckpt_file,
    )
    assert first_run["summary"]["completed_cvs"] == 2

    # Inject a legacy 2-way record for cv_03 (must be re-run) and a failed record for cv_04.
    append_checkpoint(
        ckpt_file,
        {
            "cv_id": BENCHMARK_DATASET[2].cv_id,
            "mode": "offline",
            "status": "completed",
            "baseline_precision_at_5": 0.5,
        },
    )
    append_checkpoint(
        ckpt_file,
        {"cv_id": BENCHMARK_DATASET[3].cv_id, "mode": "offline", "status": "failed", "error": "x"},
    )

    resumed_run = await run_benchmark(
        mode="offline",
        limit=4,
        resume=True,
        output_dir=tmp_path,
        checkpoint_path=ckpt_file,
    )
    assert resumed_run["summary"]["total_cvs"] == 4
    assert resumed_run["summary"]["completed_cvs"] == 4
    # Offline 3-way simulation must show progressive NDCG@5 improvement across branches.
    s = resumed_run["summary"]
    assert s["dense_ndcg_at_5"] < s["hybrid_ndcg_at_5"] < s["full_ndcg_at_5"]

    raw_lines = [json.loads(line) for line in ckpt_file.read_text(encoding="utf-8").splitlines()]
    assert len(raw_lines) == 6  # 2 initial + 2 injected + 2 re-run (cv_03 & cv_04)

    csv_path, md_path = generate_benchmark_reports(resumed_run, tmp_path)
    assert csv_path.is_file() and md_path.is_file()
    with csv_path.open("r", encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 4
    assert "hybrid_ndcg_at_5" in rows[0] and "dense_ndcg_at_5" in rows[0]
    md_text = md_path.read_text(encoding="utf-8")
    for label in ("Dense-Only", "Hybrid RRF", "JobRadar Full", "NDCG@5"):
        assert label in md_text
