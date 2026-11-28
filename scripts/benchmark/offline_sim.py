"""Deterministic 3-branch offline benchmark simulator exercising PDF links & metrics."""

from __future__ import annotations

import json
from typing import Any

from . import ROOT_DIR
from .dataset import BenchmarkCvSpec, generate_cv_pdf
from .helpers import build_cv_record
from .metrics import LEVEL_ORDER


def _adjacent_level(level: str) -> str:
    idx = LEVEL_ORDER.index(level) if level in LEVEL_ORDER else 1
    return LEVEL_ORDER[idx + 1] if idx + 1 < len(LEVEL_ORDER) else LEVEL_ORDER[idx - 1]


def _far_level(level: str) -> str:
    idx = LEVEL_ORDER.index(level) if level in LEVEL_ORDER else 1
    return "senior" if idx <= 1 else "intern"


def run_single_cv_offline(spec: BenchmarkCvSpec, index: int) -> dict[str, Any]:
    """Deterministic zero-API 3-branch simulation exercising PDF generation & NDCG@5."""
    from app.services.cv_parser_service import extract_pdf_links_sync

    cv_bytes = generate_cv_pdf(spec)
    pdf_links = extract_pdf_links_sync(cv_bytes)

    companies = json.loads((ROOT_DIR / "scripts" / "data" / "companies.json").read_text("utf-8"))
    comp_offset = (index * 3) % len(companies)
    picked = [companies[(comp_offset + i) % len(companies)]["name"] for i in range(7)]
    kw = spec.expected_role_keywords[0].title()
    adj = _adjacent_level(spec.expected_level)
    far = _far_level(spec.expected_level)

    # Branch 1 (Dense-Only): 1 exact (rel=2), 1 adjacent (rel=1), 3 misses (rel=0).
    dense_matches = [
        {
            "company_id": f"c-{i}",
            "company_name": picked[i],
            "job_title": f"{kw} Engineer" if i in {0, 2} else "Software Engineer",
            "job_level": spec.expected_level if i == 0 else (adj if i == 2 else far),
            "matched_skills": list(spec.declared_skills[:2]),
            "match_score": 74 - i * 3,
            "web_evidence": [],
        }
        for i in range(5)
    ]

    # Branch 2 (Hybrid RRF): 2 exact (rel=2), 1 adjacent (rel=1), 2 misses, shifted order.
    hybrid_matches = [
        {
            "company_id": f"c-{idx}",
            "company_name": picked[idx],
            "job_title": f"{kw} Engineer" if i < 3 else "Platform Engineer",
            "job_level": spec.expected_level if i in {0, 1} else (adj if i == 2 else far),
            "matched_skills": list(spec.declared_skills[:2]),
            "match_score": 80 - i * 3,
            "web_evidence": [],
        }
        for i, idx in enumerate((0, 5, 2, 1, 3))
    ]

    # Branch 3 (JobRadar Full): 3 exact (rel=2), 1 adjacent (rel=1), 1 miss, 100% web evidence.
    full_matches = [
        {
            "company_id": f"c-{idx}",
            "company_name": picked[idx],
            "job_title": f"{kw} Developer" if i < 4 else "Platform Engineer",
            "job_level": spec.expected_level if i < 3 else (adj if i == 3 else far),
            "matched_skills": list(spec.declared_skills[:3]),
            "match_score": 89 - i * 3,
            "web_evidence": [
                {"title": picked[idx], "url": "https://example.com", "snippet": "ok"}
            ],
        }
        for i, idx in enumerate((0, 5, 6, 2, 4))
    ]

    cv_count = len(spec.declared_skills)
    new_gh = max(1, spec.expected_min_github_skills)
    return build_cv_record(
        spec,
        mode="offline",
        dense_matches=dense_matches,
        hybrid_matches=hybrid_matches,
        full_matches=full_matches,
        cv_total_skills=cv_count,
        full_total_skills=cv_count + new_gh,
        github_verified_skills=min(cv_count, 2) + new_gh,
        new_github_skills=new_gh,
        latencies={
            "extraction_s": 2.4 + (index % 3) * 0.2,
            "enrichment_s": 1.6 + (index % 2) * 0.3,
            "dense_embed_s": 0.35,
            "dense_match_s": 3.1,
            "hybrid_match_s": 3.4,
            "full_embed_s": 0.36,
            "full_match_s": 5.2,
        },
        pdf_links=pdf_links,
    )
