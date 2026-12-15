"""CSV and academic Vietnamese Markdown report generator for 3-Way Ablation Study."""

from __future__ import annotations

import csv
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from .explainability_metrics import build_explainability_audit_markdown

CSV_FIELDNAMES: tuple[str, ...] = (
    "schema_version",
    "cv_id",
    "domain",
    "expected_level",
    "mode",
    "status",
    "pdf_links_count",
    "cv_total_skills",
    "full_total_skills",
    "github_verified_skills",
    "new_github_skills",
    "extraction_s",
    "enrichment_s",
    "dense_embed_s",
    "dense_match_s",
    "dense_total_s",
    "hybrid_match_s",
    "hybrid_total_s",
    "full_embed_s",
    "full_match_s",
    "full_total_s",
    "dense_precision_at_5",
    "hybrid_precision_at_5",
    "full_precision_at_5",
    "dense_mrr_at_5",
    "hybrid_mrr_at_5",
    "full_mrr_at_5",
    "dense_ndcg_at_5",
    "hybrid_ndcg_at_5",
    "full_ndcg_at_5",
    "dense_vs_hybrid_jaccard",
    "dense_vs_hybrid_new_top5",
    "dense_vs_hybrid_rank_delta",
    "top5_jaccard",
    "new_companies_in_top5",
    "avg_rank_delta",
    "dense_web_evidence_ratio",
    "hybrid_web_evidence_ratio",
    "full_web_evidence_ratio",
    "dense_citation_coverage_rate",
    "hybrid_citation_coverage_rate",
    "full_citation_coverage_rate",
    "dense_evidence_faithfulness_rate",
    "hybrid_evidence_faithfulness_rate",
    "full_evidence_faithfulness_rate",
    "dense_specificity_pass_rate",
    "hybrid_specificity_pass_rate",
    "full_specificity_pass_rate",
    "dense_top1_company",
    "dense_top1_score",
    "hybrid_top1_company",
    "hybrid_top1_score",
    "full_top1_company",
    "full_top1_score",
    "error",
)


def _fmt_pct_change(rel_pct: float) -> str:
    sign = "+" if rel_pct > 0 else ""
    return f"{sign}{rel_pct:.2f}%"


def _fmt_delta(delta: float, unit: str = "") -> str:
    sign = "+" if delta > 0 else ""
    return f"{sign}{delta:.4f}{unit}" if abs(delta) < 10 else f"{sign}{delta:.2f}{unit}"


def _build_markdown_report(run_result: Mapping[str, Any]) -> str:
    s: Mapping[str, Any] = run_result["summary"]
    lat_mean: Mapping[str, Any] = s["latency_mean_s"]
    lat_med: Mapping[str, Any] = s["latency_median_s"]
    records = run_result["records"]

    dense_total = float(lat_mean["dense_total"])
    hybrid_total = float(lat_mean["hybrid_total"])
    full_total = float(lat_mean["full_total"])
    total_lat_delta = full_total - dense_total
    total_lat_pct = ((total_lat_delta / dense_total) * 100.0) if dense_total > 0 else 0.0

    lines: list[str] = [
        "# Báo cáo Thực nghiệm Định lượng 3 Nhánh (Ablation Study) — JobRadar",
        "",
        "## 1. Thiết lập & Điều kiện Thí nghiệm",
        f"- **Chế độ chạy (`mode`):** `{run_result['mode']}`",
        f"- **Model Trích xuất CV:** `{run_result['extraction_model']}`",
        f"- **Model Đánh giá & Chấm điểm:** `{run_result['matching_model']}`",
        (
            f"- **Số lượng hồ sơ CV:** {s['completed_cvs']}/{s['total_cvs']} hoàn tất "
            f"(lỗi: {s['failed_cvs']})"
        ),
        "- **Kho tri thức tuyển dụng:** Supabase `pgvector` + FTS Weighted `'simple'` + `pg_trgm`.",
        (
            "- **Thiết lập Ablation 3 nhánh công bằng:** Stage 1 (CV Extraction) chạy đúng 1 lần "
            "trên mỗi CV, sau đó đánh giá lần lượt: **(1) Dense-Only** (CV-Only + `pgvector`), "
            "**(2) Hybrid RRF** (CV-Only + `pgvector` + FTS/Trigram RRF), và "
            "**(3) JobRadar Full** (GitHub/Jina Enrichment + Hybrid RRF + Tavily Evidence)."
        ),
        (
            "- **Quy tắc Độ liên quan Phân bậc (`NDCG@5`):** `rel = 2` (khớp từ khóa chuyên môn "
            "VÀ đúng `expected_level`); `rel = 1` (khớp từ khóa chuyên môn VÀ lệch tối đa ±1 bậc "
            "liền kề trên thang `intern <-> fresher <-> junior <-> mid <-> senior`); `rel = 0` "
            "(sai chuyên môn hoặc lệch quá 1 bậc)."
        ),
        "",
        "## 2. Bảng So sánh Tổng hợp: Dense-Only vs Hybrid RRF vs JobRadar Full",
        "",
        (
            "| Chỉ số đánh giá | Dense-Only | Hybrid RRF | JobRadar Full | "
            "Full vs Dense |"
        ),
        "|---|---:|---:|---:|---:|",
        (
            f"| **Precision@5** | {s['dense_precision_at_5']:.4f} | "
            f"{s['hybrid_precision_at_5']:.4f} | {s['full_precision_at_5']:.4f} | "
            f"{_fmt_delta(s['precision_at_5_delta'])} "
            f"({_fmt_pct_change(s['precision_at_5_rel_pct'])}) |"
        ),
        (
            f"| **MRR@5** | {s['dense_mrr_at_5']:.4f} | "
            f"{s['hybrid_mrr_at_5']:.4f} | {s['full_mrr_at_5']:.4f} | "
            f"{_fmt_delta(s['mrr_at_5_delta'])} "
            f"({_fmt_pct_change(s['mrr_at_5_rel_pct'])}) |"
        ),
        (
            f"| **NDCG@5** | {s['dense_ndcg_at_5']:.4f} | "
            f"{s['hybrid_ndcg_at_5']:.4f} | {s['full_ndcg_at_5']:.4f} | "
            f"{_fmt_delta(s['ndcg_at_5_delta'])} "
            f"({_fmt_pct_change(s['ndcg_at_5_rel_pct'])}) |"
        ),
        (
            f"| **Điểm phù hợp Top-1 (TB)** | {s['dense_top1_score_mean']:.2f} | "
            f"{s['hybrid_top1_score_mean']:.2f} | {s['full_top1_score_mean']:.2f} | "
            f"{s['top1_score_delta']:+.2f} ({_fmt_pct_change(s['top1_score_rel_pct'])}) |"
        ),
        (
            "| **Độ phủ Web Evidence Top-5** | "
            f"{s['dense_web_evidence_top5_ratio'] * 100:.1f}% | "
            f"{s['hybrid_web_evidence_top5_ratio'] * 100:.1f}% | "
            f"{s['full_web_evidence_top5_ratio'] * 100:.1f}% | "
            f"{(s['full_web_evidence_top5_ratio'] - s['dense_web_evidence_top5_ratio']) * 100:+.1f}"
            "% |"
        ),
        (
            f"| **Số kỹ năng TB / hồ sơ** | {s['avg_cv_skills']:.2f} | "
            f"{s['avg_cv_skills']:.2f} | {s['avg_full_skills']:.2f} | "
            f"+{s['avg_new_github_skills']:.2f} từ GitHub |"
        ),
        (
            f"| **Kỹ năng xác thực GitHub (TB)** | 0.00 (0.0%) | 0.00 (0.0%) | "
            f"{s['avg_github_verified_skills']:.2f} ({s['github_verified_ratio'] * 100:.1f}%) | "
            f"+{s['avg_github_verified_skills']:.2f} |"
        ),
        (
            f"| **Tổng độ trễ trung bình (s)** | {dense_total:.2f}s | {hybrid_total:.2f}s | "
            f"{full_total:.2f}s | {total_lat_delta:+.2f}s ({_fmt_pct_change(total_lat_pct)}) |"
        ),
        "",
        "## 3. Phân tích Độ trễ theo Giai đoạn & Dịch chuyển Xếp hạng Top-5",
        "",
        "| Giai đoạn xử lý | Trung bình (Mean) | Trung vị (Median) |",
        "|---|---:|---:|",
        (
            f"| Stage 1 — Trích xuất CV (dùng chung) | "
            f"{lat_mean['extraction']:.2f}s | {lat_med['extraction']:.2f}s |"
        ),
        (
            f"| Stage 2 — Làm giàu GitHub / Jina (Full) | "
            f"{lat_mean['enrichment']:.2f}s | {lat_med['enrichment']:.2f}s |"
        ),
        (
            f"| Embedding (Dense / Hybrid CV-Only) | "
            f"{lat_mean['dense_embed']:.2f}s | {lat_med['dense_embed']:.2f}s |"
        ),
        (
            f"| Embedding (JobRadar Full) | "
            f"{lat_mean['full_embed']:.2f}s | {lat_med['full_embed']:.2f}s |"
        ),
        (
            f"| Matching Agent (Dense-Only) | "
            f"{lat_mean['dense_match']:.2f}s | {lat_med['dense_match']:.2f}s |"
        ),
        (
            f"| Matching Agent (Hybrid RRF) | "
            f"{lat_mean['hybrid_match']:.2f}s | {lat_med['hybrid_match']:.2f}s |"
        ),
        (
            f"| Matching Agent (JobRadar Full + Tavily) | "
            f"{lat_mean['full_match']:.2f}s | {lat_med['full_match']:.2f}s |"
        ),
        "",
        (
            f"- **Dense vs Hybrid RRF:** "
            f"Top-5 Jaccard TB = {s['mean_dense_vs_hybrid_jaccard']:.4f} | "
            f"Công ty mới vào Top-5 TB = {s['mean_dense_vs_hybrid_new_top5']:.2f} | "
            f"`avg_rank_delta` = {s['mean_dense_vs_hybrid_rank_delta']:.2f}"
        ),
        (
            f"- **Dense vs JobRadar Full:** Top-5 Jaccard TB = {s['mean_top5_jaccard']:.4f} | "
            f"Công ty mới vào Top-5 TB = {s['mean_new_companies_in_top5']:.2f} | "
            f"`avg_rank_delta` = {s['mean_rank_delta']:.2f}"
        ),
        "",
        *build_explainability_audit_markdown(s, records),
        "## 5. Kết quả Chi tiết Từng Hồ sơ CV",
        "",
        (
            "| CV ID | Bậc | Status | P@5 (D -> H -> F) | MRR@5 (D -> H -> F) | "
            "NDCG@5 (D -> H -> F) | GH Ver/New | Top-1 Full (Score) | Latency (D / H / F) |"
        ),
        "|---|---|---|---|---|---|---:|---|---|",
    ]

    for r in records:
        if r.get("status") != "completed":
            lines.append(
                f"| `{r['cv_id']}` | `{r['expected_level']}` | `failed` | — | — | — | "
                f"— | — | {r.get('error', '')} |"
            )
            continue
        p5_str = (
            f"{r['dense_precision_at_5']:.2f} -> {r['hybrid_precision_at_5']:.2f}"
            f" -> {r['full_precision_at_5']:.2f}"
        )
        mrr_str = (
            f"{r['dense_mrr_at_5']:.2f} -> {r['hybrid_mrr_at_5']:.2f}"
            f" -> {r['full_mrr_at_5']:.2f}"
        )
        ndcg_str = (
            f"{r['dense_ndcg_at_5']:.2f} -> {r['hybrid_ndcg_at_5']:.2f}"
            f" -> {r['full_ndcg_at_5']:.2f}"
        )
        lines.append(
            f"| `{r['cv_id']}` | `{r['expected_level']}` | `ok` | "
            f"{p5_str} | {mrr_str} | {ndcg_str} | "
            f"{r['github_verified_skills']} / +{r['new_github_skills']} | "
            f"{r['full_top1_company']} ({r['full_top1_score']}) | "
            f"{r['dense_total_s']:.1f}s / {r['hybrid_total_s']:.1f}s / {r['full_total_s']:.1f}s |"
        )

    lines.append("")
    return "\n".join(lines)


def generate_benchmark_reports(
    run_result: Mapping[str, Any],
    output_dir: Path,
) -> tuple[Path, Path]:
    """Write detailed 3-way CSV results and Vietnamese Markdown report to output_dir."""
    output_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    csv_path = output_dir / f"benchmark_results_{ts}.csv"
    md_path = output_dir / f"benchmark_summary_{ts}.md"

    with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDNAMES, extrasaction="ignore")
        writer.writeheader()
        for record in run_result["records"]:
            writer.writerow(record)

    md_path.write_text(_build_markdown_report(run_result), encoding="utf-8")
    return csv_path, md_path
