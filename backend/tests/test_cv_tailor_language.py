"""Unit tests for CV-language detection and mixed EN-bullet / VI-explanation tailoring."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.prompts.cv_tailor_prompt import detect_cv_language, resolve_tailor_language
from app.schemas.cv_tailor import (
    LLMBulletRewriteItem,
    LLMTailorCvOutput,
    ProjectUpgradeSuggestion,
    TailorCvRequest,
)
from app.services.cv_tailor_service import CvTailorService
from app.services.enrichment.cache import TTLCache


def _english_cv_profile_with_vietnamese_name() -> dict[str, Any]:
    return {
        "id": "prof-en",
        "user_id": "u-1",
        "full_name": "Đặng Tuấn Long",
        "headline": "Mobile Developer",
        "experiences": [
            {
                "title": "Android Developer Intern",
                "organization": "Đại học Bách Khoa TP. Hồ Chí Minh",
                "description": (
                    "Built mobile applications using Kotlin, Jetpack Compose, and MVVM "
                    "architecture with offline caching and RESTful API integration."
                ),
                "technologies": ["Kotlin", "Jetpack Compose"],
            }
        ],
        "profile_summary": (
            "Third-year Computer Science student seeking a Mobile Developer Intern position."
        ),
        "updated_at": "2026-12-08T10:00:00Z",
    }


def _vietnamese_cv_profile() -> dict[str, Any]:
    return {
        "id": "prof-vi",
        "user_id": "u-1",
        "full_name": "Nguyễn Văn An",
        "headline": "Lập trình viên Android (Kotlin, Jetpack Compose)",
        "experiences": [
            {
                "title": "Thực tập sinh Android",
                "organization": "AlphaTech",
                "description": (
                    "Phát triển ứng dụng đặt đồ ăn bằng Kotlin, Jetpack Compose, Hilt và Room "
                    "hỗ trợ đồng bộ dữ liệu offline."
                ),
                "technologies": ["Kotlin", "Jetpack Compose", "Hilt", "Room"],
            }
        ],
        "profile_summary": "Android developer building apps with Kotlin.",
        "updated_at": "2026-12-08T10:00:00Z",
    }


def test_detect_cv_language_handles_english_cv_with_vietnamese_names() -> None:
    """English CV prose must detect as 'en' even with Vietnamese person/university names."""
    profile = _english_cv_profile_with_vietnamese_name()
    assert detect_cv_language(profile) == "en"
    assert resolve_tailor_language("auto", profile) == "en"
    assert resolve_tailor_language("vi", profile) == "vi"


def test_detect_cv_language_handles_vietnamese_cv_with_tech_terms() -> None:
    """Vietnamese CV prose (with or without diacritics) detects as 'vi'."""
    assert detect_cv_language(_vietnamese_cv_profile()) == "vi"
    no_diacritic = {
        "headline": "Lap trinh vien Backend",
        "experiences": [
            {
                "title": "Backend Intern",
                "description": "Xay dung he thong API bang FastAPI va quan ly PostgreSQL.",
            }
        ],
        "profile_summary": "Backend engineer with FastAPI.",
    }
    assert detect_cv_language(no_diacritic) == "vi"
    assert detect_cv_language({}) == "vi"


@pytest.mark.asyncio
async def test_cv_tailor_service_auto_language_keeps_en_bullets_and_vi_explanations() -> None:
    """Default language='auto' directs English bullets + Vietnamese project explanations."""
    captured_prompts: list[str] = []

    async def fake_generate_content(*, model: str, contents: str, config: Any) -> Any:
        captured_prompts.append(contents)
        if "strictly in concise, professional ATS English" in contents:
            out = LLMTailorCvOutput(
                rewritten_bullets=[
                    LLMBulletRewriteItem(
                        section="experience",
                        original_text="Built mobile applications using Kotlin and Jetpack Compose.",
                        rewritten_text=(
                            "Engineered modular Android screens using Kotlin, Jetpack Compose, "
                            "and MVVM offline caching with RESTful API integration."
                        ),
                        highlighted_keywords=["Kotlin", "Jetpack Compose"],
                        evidence_source="cv",
                        evidence_ref="cv:Intern",
                        evidence_excerpt="Built mobile applications using Kotlin, Jetpack Compose",
                    )
                ],
                project_recommendations=[
                    ProjectUpgradeSuggestion(
                        title="Bổ sung module Ktor Client cho dự án Android",
                        target_skills=["Ktor"],
                        description="Tích hợp Ktor Client để thay thế HTTP client tĩnh.",
                        reference_repo="github:sample",
                        estimated_effort="2 ngày",
                    )
                ],
            )
        else:
            out = LLMTailorCvOutput(
                rewritten_bullets=[
                    LLMBulletRewriteItem(
                        section="experience",
                        original_text="Phát triển ứng dụng đặt đồ ăn bằng Kotlin.",
                        rewritten_text=(
                            "Phát triển ứng dụng đặt đồ ăn bằng Kotlin, Jetpack Compose và Hilt."
                        ),
                        highlighted_keywords=["Kotlin", "Jetpack Compose"],
                        evidence_source="cv",
                        evidence_ref="cv:AlphaTech",
                        evidence_excerpt="Phát triển ứng dụng đặt đồ ăn bằng Kotlin",
                    )
                ],
                project_recommendations=[],
            )
        return SimpleNamespace(parsed=out, text=out.model_dump_json())

    mid_en, mid_vi = str(uuid4()), str(uuid4())
    rows = {
        mid_en: {
            "id": mid_en,
            "companies": {"name": "KiotViet"},
            "job_postings": {
                "title": "Mobile Developer",
                "level": "fresher",
                "required_skills": ["Kotlin", "Jetpack Compose", "Ktor"],
                "nice_to_have_skills": [],
                "description": "Build mobile apps.",
            },
            "matched_skills": ["Kotlin", "Jetpack Compose"],
            "missing_skills": ["Ktor"],
            "candidate_profiles": _english_cv_profile_with_vietnamese_name(),
        },
        mid_vi: {
            "id": mid_vi,
            "companies": {"name": "MoMo"},
            "job_postings": {
                "title": "Android Developer",
                "level": "fresher",
                "required_skills": ["Kotlin", "Jetpack Compose"],
                "nice_to_have_skills": [],
                "description": "Build mobile apps.",
            },
            "matched_skills": ["Kotlin", "Jetpack Compose"],
            "missing_skills": [],
            "candidate_profiles": _vietnamese_cv_profile(),
        },
    }

    async def get_match(mid: str, uid: str) -> dict[str, Any] | None:
        row = rows.get(mid)
        return dict(row) if row and row["candidate_profiles"]["user_id"] == uid else None

    fake_gemini = SimpleNamespace(
        aio=SimpleNamespace(models=SimpleNamespace(generate_content=AsyncMock(side_effect=fake_generate_content)))
    )
    svc = CvTailorService(
        match_repo=SimpleNamespace(get_match_detail_for_user=get_match),  # type: ignore[arg-type]
        gemini_client=fake_gemini,  # type: ignore[arg-type]
        cache=TTLCache(),
    )

    en_res = await svc.tailor_cv_for_match(mid_en, "u-1", TailorCvRequest())
    assert "Engineered modular Android screens" in en_res.rewritten_bullets[0].rewritten_text
    assert "Bổ sung module Ktor Client" in en_res.project_recommendations[0].title
    assert "Keep ALL `project_recommendations`" in captured_prompts[0]

    vi_res = await svc.tailor_cv_for_match(mid_vi, "u-1", TailorCvRequest())
    assert "Phát triển ứng dụng đặt đồ ăn" in vi_res.rewritten_bullets[0].rewritten_text
    assert "bằng tiếng Việt chuyên nghiệp" in captured_prompts[1]
