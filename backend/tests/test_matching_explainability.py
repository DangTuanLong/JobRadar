"""Offline unit tests for Phase 7.3 Two-Way Evidence-Grounded Matching Explainability."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest

from app.core.config import settings
from app.core.constants import MATCH_TAVILY_BACKFILL_TOP_N, MATCH_TAVILY_TOP_COMPANIES
from app.db.repositories.match_repository import MatchRepository
from app.prompts.matching import build_matching_user_prompt
from app.schemas.match import (
    KeyClaimItem,
    LLMMatchBatchResponse,
    LLMMatchEvaluationItem,
    LLMSkillAssessmentItem,
    MatchResultResponse,
    PillarExplanation,
    PillarExplanations,
    ScoreBreakdown,
)
from app.services.enrichment.cache import TTLCache
from app.services.explainability import audit_claim_specificity
from app.services.matching_service import MatchingService

BACKEND_DIR = Path(__file__).resolve().parents[1]
TASK_7_3_FILES = (
    BACKEND_DIR / "app" / "core" / "constants.py",
    BACKEND_DIR / "app" / "schemas" / "match_explainability.py",
    BACKEND_DIR / "app" / "schemas" / "match.py",
    BACKEND_DIR / "app" / "prompts" / "matching.py",
    BACKEND_DIR / "app" / "agents" / "citation_lookup.py",
    BACKEND_DIR / "app" / "agents" / "explainability_helpers.py",
    BACKEND_DIR / "app" / "agents" / "nodes.py",
    BACKEND_DIR / "app" / "agents" / "retrieval_helpers.py",
    BACKEND_DIR / "app" / "db" / "repositories" / "match_repository.py",
    BACKEND_DIR / "app" / "schemas" / "cv_tailor.py",
    BACKEND_DIR / "app" / "prompts" / "cv_tailor_prompt.py",
    BACKEND_DIR / "app" / "services" / "cv_tailor_grounding.py",
    BACKEND_DIR / "app" / "services" / "cv_tailor_service.py",
    BACKEND_DIR / "tests" / "test_cv_tailor_service.py",
    BACKEND_DIR / "tests" / "test_matching_agent.py",
    Path(__file__).resolve(),
)


def _profile() -> dict[str, Any]:
    return {
        "id": "prof-73",
        "user_id": "u-73",
        "full_name": "Le Hoang Nam",
        "headline": "Fresher Android Developer (Kotlin)",
        "years_of_experience": 1.0,
        "skills": [
            {
                "name": "Kotlin",
                "category": "language",
                "level": "advanced",
                "verified_by": ["cv", "github"],
                "evidence_items": [
                    {
                        "source_type": "github",
                        "source_label": "GitHub: FoodieNow",
                        "source_url": "https://github.com/nam-dev/FoodieNow",
                        "proof_excerpt": "Ngôn ngữ chính của repo FoodieNow (12★) với MVVM.",
                    }
                ],
            },
            {
                "name": "Jetpack Compose",
                "category": "framework",
                "level": "intermediate",
                "verified_by": ["cv"],
                "evidence_items": [
                    {
                        "source_type": "cv",
                        "source_label": "CV: Thực tập Android @ Alpha",
                        "proof_excerpt": "Xây dựng UI đặt hàng bằng Jetpack Compose.",
                    }
                ],
            },
            {"name": "Room", "category": "database", "level": "intermediate"},
        ],
        "experiences": [
            {
                "title": "Thực tập Android",
                "organization": "Alpha",
                "description": "Phát triển offline caching bằng Room và Jetpack Compose.",
                "technologies": ["Kotlin", "Jetpack Compose", "Room"],
            }
        ],
        "enrichment_summary": {
            "github_username": "nam-dev",
            "github_repos": [
                {
                    "name": "FoodieNow",
                    "html_url": "https://github.com/nam-dev/FoodieNow",
                    "language": "Kotlin",
                    "stars": 12,
                    "topics": ["mvvm", "hilt"],
                    "description": "Android food delivery app with MVVM and Hilt",
                }
            ],
        },
        "profile_summary": "Fresher Android engineer building Kotlin and Compose apps.",
        "embedding": [0.04] * 768,
    }


def _candidate_job(idx: int = 1) -> dict[str, Any]:
    return {
        "job_posting_id": f"jp-{idx}",
        "company_id": f"comp-{idx}",
        "company_name": f"FinPay {idx}",
        "company_website": f"https://finpay{idx}.vn",
        "company_tech_stack": ["Kotlin", "GraphQL"],
        "job_title": "Android Engineer",
        "job_level": "fresher",
        "required_skills": ["Kotlin", "Jetpack Compose", "Ktor"],
        "nice_to_have_skills": ["Room", "CI/CD"],
        "job_description": "Phát triển ví điện tử Android hiệu năng cao.",
        "source_url": f"https://finpay{idx}.vn/jobs/android",
        "similarity": 0.90 - idx * 0.02,
    }


class _MemoryMatchRepo:
    def __init__(self, cands: list[dict[str, Any]]) -> None:
        self.cands = cands
        self.saved_rows: list[dict[str, Any]] = []

    async def search_job_postings(self, **_kwargs: Any) -> list[dict[str, Any]]:
        return list(self.cands)

    async def save_match_results(
        self, job_id: str, profile_id: str, results: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        self.saved_rows = [dict(r) for r in results]
        return [{"id": f"mr-{i}", **r} for i, r in enumerate(results, start=1)]


def test_constants_and_matching_prompt_embed_2way_inventory() -> None:
    assert MATCH_TAVILY_TOP_COMPANIES == MATCH_TAVILY_BACKFILL_TOP_N == 5
    web = {"comp-1": [{"title": "FinPay Tech Blog", "url": "https://finpay1.vn/b", "snippet": "K"}]}
    prompt = build_matching_user_prompt(_profile(), [_candidate_job(1)], web)
    assert "[CANDIDATE EVIDENCE INVENTORY]" in prompt
    assert "[GH-REPO-1] GitHub: FoodieNow" in prompt
    assert "[COMPANY/JD EVIDENCE ANCHORS]" in prompt
    assert "[WEB-1] Web: FinPay Tech Blog" in prompt


@pytest.mark.asyncio
async def test_matching_verifies_citations_eliminates_vagueness_and_backfills_skills(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "TAVILY_API_KEY", "tavily-test-key")
    cands = [_candidate_job(i) for i in range(1, 7)]
    tavily_queries: list[str] = []

    def tavily_handler(req: httpx.Request) -> httpx.Response:
        tavily_queries.append(json.loads(req.content.decode("utf-8"))["query"])
        item = {"title": "FinPay Blog", "url": "https://finpay1.vn/blog", "content": "Kotlin"}
        return httpx.Response(200, json={"results": [item]})

    pillars = PillarExplanations(
        skills=PillarExplanation(
            score=10, positive_factors="Khá tốt", source_tags=["GH-REPO-1", "FAKE-9"]
        ),
        experience=PillarExplanation(score=10, positive_factors="", limiting_factors="Khá ổn"),
        projects=PillarExplanation(score=10, positive_factors="Ấn tượng", source_tags=["WEB-1"]),
    )
    eval_1 = LLMMatchEvaluationItem(
        job_posting_id="jp-1",
        company_id="comp-1",
        match_score=80,
        score_breakdown=ScoreBreakdown(skills=84, experience=76, projects=88),
        matched_skills=["Kotlin", "Jetpack Compose", "Room", "Hilt"],
        missing_skills=["Ktor", "CI/CD"],
        reasoning="Ứng viên rất phù hợp.",
        pillar_explanations=pillars,
        skill_assessments=[
            LLMSkillAssessmentItem(
                skill_name="Kotlin",
                status="matched",
                candidate_anchor_id="GH-REPO-1",
                company_anchor_id="JD-REQ",
                fit_rationale="Rất phù hợp.",
            ),
            LLMSkillAssessmentItem(
                skill_name="Hilt",
                status="matched",
                candidate_source_type="github",
                candidate_source_label="GitHub: SuperFakeBlockchain",
                candidate_proof="Rust ledger smart contract",
                company_anchor_id="JD-REQ",
                fit_rationale="Triển khai Hilt DI cho tầng mạng.",
            ),
        ],
        key_claims=[
            KeyClaimItem(
                claim="Ứng viên rất tốt.", candidate_cite="GH-REPO-1", company_cite="WEB-1"
            )
        ],
    )
    other_evals = [
        LLMMatchEvaluationItem(
            job_posting_id=f"jp-{i}",
            company_id=f"comp-{i}",
            score_breakdown=ScoreBreakdown(
                skills=90 if i == 6 else 70 - i, experience=80, projects=80
            ),
            matched_skills=["Kotlin"],
            missing_skills=["Ktor"],
            reasoning="Khớp kỹ năng Kotlin với yêu cầu phát triển Android của công ty.",
        )
        for i in range(2, 7)
    ]
    batch = LLMMatchBatchResponse(evaluations=[eval_1, *other_evals])
    gen_fn = AsyncMock(return_value=SimpleNamespace(parsed=batch, text=batch.model_dump_json()))
    fake_gemini = SimpleNamespace(
        aio=SimpleNamespace(models=SimpleNamespace(generate_content=gen_fn))
    )

    async with httpx.AsyncClient(transport=httpx.MockTransport(tavily_handler)) as hc:
        svc = MatchingService(
            match_repo=_MemoryMatchRepo(cands),  # type: ignore[arg-type]
            gemini_client=fake_gemini,
            tavily_http_client=hc,
            active_tavily_cache=TTLCache(),
        )
        saved = await svc.run_for_job("job-73", "prof-73", "u-73", profile_data=_profile())

    assert gen_fn.await_count == 1
    assert len(tavily_queries) == MATCH_TAVILY_TOP_COMPANIES + 1

    jp1_row = next(r for r in saved if r["job_posting_id"] == "jp-1")
    dto = MatchResultResponse.model_validate(jp1_row)
    exp = dto.explanation_details
    assert exp.pillar_explanations is not None and exp.pillar_explanations.skills.score == 84
    assert exp.pillar_explanations.skills.source_tags == ["GitHub: FoodieNow"]
    assert "Web: FinPay Blog" in exp.pillar_explanations.projects.source_tags

    terms = {"kotlin", "jetpack compose", "room", "ktor", "hilt"}
    assert audit_claim_specificity(dto.reasoning or "", terms).is_specific
    pos_skills = exp.pillar_explanations.skills.positive_factors
    assert audit_claim_specificity(pos_skills, terms).is_specific
    assert 2 <= len(exp.key_claims) <= 4
    assert all(audit_claim_specificity(c.claim, terms).is_specific for c in exp.key_claims)

    by_skill = {sa.skill_name: sa for sa in exp.skill_assessments}
    assert set(by_skill) == {"Kotlin", "Jetpack Compose", "Room", "Hilt", "Ktor", "CI/CD"}
    assert by_skill["Kotlin"].grounding_verified is True
    assert by_skill["Kotlin"].candidate_source_url == "https://github.com/nam-dev/FoodieNow"
    assert audit_claim_specificity(by_skill["Kotlin"].fit_rationale, terms).is_specific
    assert by_skill["Hilt"].grounding_verified is False
    assert by_skill["Hilt"].candidate_source_url is None
    assert by_skill["Jetpack Compose"].candidate_source_label == "CV: Thực tập Android @ Alpha"
    assert by_skill["Room"].company_source_type == "jd_nice_to_have"
    assert by_skill["Ktor"].status == "missing" and by_skill["Ktor"].candidate_source_type == "none"


@pytest.mark.asyncio
async def test_legacy_empty_explanation_details_and_repo_persistence() -> None:
    legacy = {
        "id": "mr-legacy", "job_id": "j-1", "profile_id": "p-1", "company_id": "c-1",
        "match_score": 75, "score_breakdown": {"skills": 75, "experience": 75, "projects": 75},
        "explanation_details": {},
    }
    parsed = MatchResultResponse.model_validate(legacy)
    assert parsed.explanation_details.pillar_explanations is None
    assert parsed.explanation_details.skill_assessments == []

    captured: list[Any] = []

    class _Builder:
        def insert(self, rows: Any) -> _Builder:
            captured.extend(rows)
            return self

        def execute(self) -> Any:
            return SimpleNamespace(data=captured)

    m_repo = MatchRepository(client=SimpleNamespace(table=lambda _n: _Builder()))  # type: ignore[arg-type]
    await m_repo.save_match_results(
        "j-1", "p-1", [{"company_id": "c-1", "match_score": 80, "explanation_details": {"k": []}}]
    )
    assert captured[0]["explanation_details"] == {"k": []}


def test_task_7_3_files_stay_within_300_line_budget() -> None:
    for path in TASK_7_3_FILES:
        count = len(path.read_text(encoding="utf-8").splitlines())
        assert count <= 300, f"{path.name} exceeded 300 lines ({count})"
