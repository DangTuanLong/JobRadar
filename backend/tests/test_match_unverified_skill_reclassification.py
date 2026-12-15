"""Regression tests: unverified matched skills must be reclassified to missing."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.config import settings
from app.schemas.match import LLMMatchBatchResponse, LLMMatchEvaluationItem, ScoreBreakdown
from app.services.matching_service import MatchingService


class _OneJobRepo:
    async def search_job_postings(self, **_kwargs: object) -> list[dict[str, object]]:
        return [
            {
                "job_posting_id": "jp-kiot",
                "company_id": "comp-kiot",
                "company_name": "KiotViet",
                "job_title": "Fresher Android Developer",
                "job_level": "fresher",
                "required_skills": ["Kotlin", "MVVM", "Jetpack Compose"],
                "nice_to_have_skills": ["Room"],
                "job_description": "Android Fresher using Kotlin and MVVM.",
                "similarity": 0.91,
            }
        ]

    async def save_match_results(
        self, job_id: str, profile_id: str, results: list[dict[str, object]]
    ) -> list[dict[str, object]]:
        return [{"id": "mr-1", "job_id": job_id, "profile_id": profile_id, **r} for r in results]


@pytest.mark.asyncio
async def test_hallucinated_matched_skill_without_cv_or_github_proof_is_moved_to_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "TAVILY_API_KEY", "")
    profile = {
        "id": "p-1",
        "user_id": "u-1",
        "headline": "Android Developer",
        "years_of_experience": 0.5,
        "skills": [
            {
                "name": "Kotlin",
                "level": "advanced",
                "verified_by": ["cv", "github"],
                "evidence_items": [
                    {
                        "source_type": "github",
                        "source_label": "GitHub: Skill-Exchange",
                        "source_url": "https://github.com/DangTuanLong/Skill-Exchange",
                        "proof_excerpt": "Ngôn ngữ chính của repo Skill-Exchange (3★).",
                    }
                ],
            }
        ],
        "experiences": [
            {"title": "Skill-Exchange", "description": "Android app with MVI and Koin."}
        ],
        "enrichment_summary": {
            "github_repos": [
                {
                    "name": "Skill-Exchange",
                    "html_url": "https://github.com/DangTuanLong/Skill-Exchange",
                    "language": "Kotlin",
                    "stars": 3,
                    "description": "Android MVI app",
                }
            ]
        },
        "embedding": [0.05] * 768,
    }
    # LLM falsely puts "MVVM" in matched_skills even though CV & GitHub only have MVI/Kotlin.
    eval_item = LLMMatchEvaluationItem(
        job_posting_id="jp-kiot",
        company_id="comp-kiot",
        score_breakdown=ScoreBreakdown(skills=80, experience=75, projects=85),
        matched_skills=["Kotlin", "MVVM"],
        missing_skills=["Jetpack Compose"],
        reasoning="Ứng viên có nền tảng Kotlin trên repo Skill-Exchange.",
    )
    batch = LLMMatchBatchResponse(evaluations=[eval_item])
    gen_fn = AsyncMock(return_value=SimpleNamespace(parsed=batch, text=batch.model_dump_json()))
    fake_gemini = SimpleNamespace(
        aio=SimpleNamespace(models=SimpleNamespace(generate_content=gen_fn))
    )
    svc = MatchingService(match_repo=_OneJobRepo(), gemini_client=fake_gemini)  # type: ignore[arg-type]

    saved = await svc.run_for_job("job-1", "p-1", "u-1", profile_data=profile)
    row = saved[0]
    assert row["matched_skills"] == ["Kotlin"]
    assert "MVVM" in row["missing_skills"]
    assert "MVVM" not in row["matched_skills"]

    assessments = {
        a["skill_name"]: a for a in row["explanation_details"]["skill_assessments"]
    }
    mvvm = assessments["MVVM"]
    assert mvvm["status"] == "missing"
    assert mvvm["candidate_source_type"] == "none"
    assert "Ứng viên đã thực hành MVVM tại Chưa có" not in mvvm["fit_rationale"]
