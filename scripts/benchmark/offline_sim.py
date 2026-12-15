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


def _build_offline_profiles(
    spec: BenchmarkCvSpec, kw: str
) -> tuple[dict[str, Any], dict[str, Any], str, str]:
    project_title = f"Dự án {kw}"
    repo_name = f"{spec.cv_id}-app"
    skills = [{"name": s, "level": "intermediate"} for s in spec.declared_skills]
    base_profile: dict[str, Any] = {
        "profile_summary": f"Ứng viên {spec.domain} sử dụng {', '.join(spec.declared_skills[:3])}.",
        "skills": skills,
        "experiences": [
            {
                "title": project_title,
                "description": (
                    f"Triển khai hệ thống {spec.domain} với "
                    f"{', '.join(spec.declared_skills[:3])} và kiểm thử tự động."
                ),
                "technologies": list(spec.declared_skills[:3]),
            }
        ],
    }
    full_profile: dict[str, Any] = {
        **base_profile,
        "enrichment_summary": {
            "github_repos": [
                {
                    "name": repo_name,
                    "html_url": f"{spec.github_url.rstrip('/')}/{repo_name}",
                    "language": spec.declared_skills[0],
                    "stars": 15,
                    "topics": [s.lower() for s in spec.declared_skills[:3]],
                    "description": (
                        f"Production {spec.domain} repository using "
                        f"{', '.join(spec.declared_skills[:3])}."
                    ),
                }
            ]
        },
    }
    return base_profile, full_profile, f"CV: {project_title}", f"GitHub: {repo_name}"


def _build_grounded_details(
    *,
    matched: list[str],
    missing: list[str],
    cand_label: str,
    cand_type: str,
    cand_url: str | None,
    comp_name: str,
    web_title: str | None,
    include_all_pillars: bool,
) -> dict[str, Any]:
    jd_label = "JD: Yêu cầu bắt buộc"
    skills_str = ", ".join(matched)
    project_tags = [cand_label, f"Web: {web_title}"] if web_title else [cand_label]
    pillars: dict[str, Any] = {
        "skills": {
            "score": 88 if include_all_pillars else 80,
            "positive_factors": f"Đáp ứng trực tiếp {skills_str} theo yêu cầu tuyển dụng.",
            "limiting_factors": f"Cần bổ sung thêm {missing[0]} cho môi trường production.",
            "source_tags": [cand_label, jd_label],
        },
        "experience": {
            "score": 82 if include_all_pillars else 74,
            "positive_factors": f"Có kinh nghiệm triển khai thực tế {skills_str} tại {comp_name}.",
            "limiting_factors": None,
            "source_tags": [cand_label, jd_label],
        },
        "projects": {
            "score": 90 if include_all_pillars else 72,
            "positive_factors": f"Dự án thực chiến dùng {skills_str} có kiểm thử và tài liệu rõ.",
            "limiting_factors": None,
            "source_tags": project_tags if include_all_pillars else [],
        },
    }
    assessments = [
        {
            "skill_name": s,
            "status": "matched",
            "candidate_source_type": cand_type,
            "candidate_source_label": cand_label,
            "candidate_source_url": cand_url,
            "candidate_proof": f"Đã triển khai {s} trong mã nguồn thực tế.",
            "company_source_type": "jd_required",
            "company_source_label": jd_label,
            "company_requirement_proof": f"JD yêu cầu bắt buộc thành thạo {s}.",
            "fit_rationale": f"Khớp trực tiếp kỹ năng {s} giữa hồ sơ và JD.",
            "grounding_verified": True,
        }
        for s in matched
    ] + [
        {
            "skill_name": m,
            "status": "missing",
            "candidate_source_type": "none",
            "candidate_source_label": "",
            "candidate_proof": f"Chưa ghi nhận bằng chứng triển khai {m} trong hồ sơ.",
            "company_source_type": "jd_required",
            "company_source_label": jd_label,
            "company_requirement_proof": f"JD yêu cầu kinh nghiệm với {m}.",
            "fit_rationale": f"Cần bổ sung kỹ năng {m} để đáp ứng trọn vẹn JD.",
            "grounding_verified": True,
        }
        for m in missing
    ]
    return {
        "pillar_explanations": pillars,
        "skill_assessments": assessments,
        "key_claims": [
            {
                "claim": f"Ứng viên chứng minh năng lực {skills_str} qua dự án thực tế.",
                "candidate_cite": cand_label,
                "company_cite": jd_label,
            }
        ],
    }


def run_single_cv_offline(spec: BenchmarkCvSpec, index: int) -> dict[str, Any]:
    """Deterministic zero-API 3-branch simulation exercising PDF, NDCG@5 & Explainability."""
    from app.services.cv_parser_service import extract_pdf_links_sync

    cv_bytes = generate_cv_pdf(spec)
    pdf_links = extract_pdf_links_sync(cv_bytes)

    companies = json.loads((ROOT_DIR / "scripts" / "data" / "companies.json").read_text("utf-8"))
    comp_offset = (index * 3) % len(companies)
    picked = [companies[(comp_offset + i) % len(companies)]["name"] for i in range(7)]
    kw = spec.expected_role_keywords[0].title()
    adj = _adjacent_level(spec.expected_level)
    far = _far_level(spec.expected_level)
    base_profile, full_profile, cv_label, gh_label = _build_offline_profiles(spec, kw)
    repo_url = full_profile["enrichment_summary"]["github_repos"][0]["html_url"]
    missing = ["GraphQL"] if any(s.lower() == "kubernetes" for s in spec.declared_skills) else [
        "Kubernetes"
    ]

    # Branch 1 (Dense-Only): 1 exact (rel=2), 1 adjacent (rel=1), 3 misses; legacy vague text.
    dense_matches = [
        {
            "company_id": f"c-{i}",
            "company_name": picked[i],
            "job_title": f"{kw} Engineer" if i in {0, 2} else "Software Engineer",
            "job_level": spec.expected_level if i == 0 else (adj if i == 2 else far),
            "required_skills": [*spec.declared_skills[:2], *missing],
            "matched_skills": list(spec.declared_skills[:2]),
            "missing_skills": list(missing),
            "match_score": 74 - i * 3,
            "reasoning": "Ứng viên rất phù hợp và có kinh nghiệm khá tốt.",
            "explanation_details": {},
            "web_evidence": [],
        }
        for i in range(5)
    ]

    # Branch 2 (Hybrid RRF): 2 exact (rel=2), 1 adjacent (rel=1), 2 misses; CV+JD grounded.
    hybrid_matches = [
        {
            "company_id": f"c-{idx}",
            "company_name": picked[idx],
            "job_title": f"{kw} Engineer" if i < 3 else "Platform Engineer",
            "job_level": spec.expected_level if i in {0, 1} else (adj if i == 2 else far),
            "required_skills": [*spec.declared_skills[:2], *missing],
            "matched_skills": list(spec.declared_skills[:2]),
            "missing_skills": list(missing),
            "match_score": 80 - i * 3,
            "explanation_details": _build_grounded_details(
                matched=list(spec.declared_skills[:2]),
                missing=missing,
                cand_label=cv_label,
                cand_type="cv",
                cand_url=None,
                comp_name=picked[idx],
                web_title=None,
                include_all_pillars=False,
            ),
            "web_evidence": [],
        }
        for i, idx in enumerate((0, 5, 2, 1, 3))
    ]

    # Branch 3 (JobRadar Full): 3 exact (rel=2), 1 adjacent (rel=1), 1 miss, 100% grounded.
    full_matches = [
        {
            "company_id": f"c-{idx}",
            "company_name": picked[idx],
            "job_title": f"{kw} Developer" if i < 4 else "Platform Engineer",
            "job_level": spec.expected_level if i < 3 else (adj if i == 3 else far),
            "required_skills": [*spec.declared_skills[:3], *missing],
            "matched_skills": list(spec.declared_skills[:3]),
            "missing_skills": list(missing),
            "match_score": 89 - i * 3,
            "explanation_details": _build_grounded_details(
                matched=list(spec.declared_skills[:3]),
                missing=missing,
                cand_label=gh_label,
                cand_type="github",
                cand_url=repo_url,
                comp_name=picked[idx],
                web_title=picked[idx],
                include_all_pillars=True,
            ),
            "web_evidence": [
                {
                    "title": picked[idx],
                    "url": f"https://example.com/{idx}",
                    "snippet": f"{picked[idx]} engineering stack uses {spec.declared_skills[0]}.",
                }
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
        base_profile=base_profile,
        full_profile=full_profile,
    )
