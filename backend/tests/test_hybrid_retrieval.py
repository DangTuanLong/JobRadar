"""Unit tests for Hybrid RRF retrieval, query_text builder, mode switching, and fallback."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
from postgrest.exceptions import APIError

from app.agents.nodes import retrieve_candidates_node
from app.agents.retrieval_helpers import deduplicate_by_company
from app.core.config import settings
from app.core.constants import MATCH_VECTOR_THRESHOLD_PRIMARY
from app.db.repositories.match_repository import (
    RPC_MATCH_JOB_POSTINGS,
    RPC_MATCH_JOB_POSTINGS_HYBRID,
    MatchRepository,
    build_hybrid_query_text,
    normalize_retrieval_mode,
)
from app.schemas.match import LLMMatchBatchResponse, LLMMatchEvaluationItem, ScoreBreakdown
from app.schemas.profile import CandidateProfileExtracted, SkillItem
from app.services.matching_service import MatchingService


class _FakeRpcCall:
    def __init__(self, client: _FakeRpcClient, fn_name: str, params: dict[str, Any]) -> None:
        self._client = client
        self._fn_name = fn_name
        self._params = params

    def execute(self) -> SimpleNamespace:
        self._client.calls.append((self._fn_name, self._params))
        if self._fn_name in self._client.errors:
            raise self._client.errors[self._fn_name]
        return SimpleNamespace(data=self._client.responses.get(self._fn_name, []))


class _FakeRpcClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.responses: dict[str, list[dict[str, Any]]] = {}
        self.errors: dict[str, Exception] = {}

    def rpc(self, fn_name: str, params: dict[str, Any]) -> _FakeRpcCall:
        return _FakeRpcCall(self, fn_name, params)


def test_build_hybrid_query_text_prioritizes_github_and_preserves_tech_terms() -> None:
    profile = {
        "headline": "Junior Backend Engineer with FastAPI and Next.js!",
        "skills": [
            {"name": "Docker", "verified_by": ["cv"]},
            {"name": "FastAPI & REST", "verified_by": ["cv", "github"]},
            {"name": "Ktor", "verified_by": ["github"]},
            {"name": "PostgreSQL", "verified_by": ["cv"]},
            {"name": "C", "verified_by": ["cv"]},
        ],
    }
    query_text = build_hybrid_query_text(profile)
    tokens = query_text.split()
    # GitHub-verified tokens appear before CV-only skills and noise words are stripped.
    assert tokens[:3] == ["FastAPI", "REST", "Ktor"]
    assert "Next.js" in tokens
    assert "Docker" in tokens
    assert "C" in tokens
    for noise in ("with", "and", "engineer", "a"):
        assert noise not in [t.lower() for t in tokens]


def test_build_hybrid_query_text_caps_terms_and_supports_pydantic_model() -> None:
    many_skills = [
        SkillItem(name=f"Skill{i}", verified_by=["github" if i < 20 else "cv"])
        for i in range(25)
    ]
    model = CandidateProfileExtracted(
        headline="Senior Android Kotlin Architect",
        skills=many_skills,
    )
    tokens = build_hybrid_query_text(model, max_terms=18).split()
    assert len(tokens) == 18
    # Headline role keywords must survive even when > 18 skills exist.
    assert "Android" in tokens and "Kotlin" in tokens
    assert build_hybrid_query_text({}) == ""


def test_normalize_retrieval_mode_defaults_invalid_values_to_hybrid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "MATCH_RETRIEVAL_MODE", "DENSE")
    assert normalize_retrieval_mode() == "dense"
    assert normalize_retrieval_mode("HYBRID") == "hybrid"
    assert normalize_retrieval_mode("unknown-mode") == "hybrid"


@pytest.mark.asyncio
async def test_match_repository_switches_hybrid_dense_and_falls_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "MATCH_RETRIEVAL_MODE", "hybrid")
    fake = _FakeRpcClient()
    fake.responses[RPC_MATCH_JOB_POSTINGS_HYBRID] = [
        {"job_posting_id": "jp-h1", "similarity": 0.62, "rrf_score": 0.025}
    ]
    fake.responses[RPC_MATCH_JOB_POSTINGS] = [{"job_posting_id": "jp-d1", "similarity": 0.71}]
    repo = MatchRepository(client=fake)  # type: ignore[arg-type]

    # 1. Hybrid mode + non-empty query_text -> hybrid RPC with 8 params.
    hits = await repo.search_job_postings(
        [0.1] * 4, match_threshold=0.35, match_count=10, query_text="Kotlin Ktor"
    )
    assert hits[0]["job_posting_id"] == "jp-h1"
    fn_name, params = fake.calls[-1]
    assert fn_name == RPC_MATCH_JOB_POSTINGS_HYBRID
    assert set(params.keys()) == {
        "query_embedding",
        "query_text",
        "match_threshold",
        "match_count",
        "filter_level",
        "rrf_k",
        "weight_vector",
        "weight_fts",
    }

    # 2. Explicit dense mode -> v1 RPC even with query_text present.
    dense_hits = await repo.search_job_postings(
        [0.1] * 4, query_text="Kotlin Ktor", retrieval_mode="dense"
    )
    assert dense_hits[0]["job_posting_id"] == "jp-d1"
    assert fake.calls[-1][0] == RPC_MATCH_JOB_POSTINGS

    # 3. Hybrid mode + empty query_text -> v1 RPC safely.
    empty_hits = await repo.search_job_postings(
        [0.1] * 4, query_text="   ", retrieval_mode="hybrid"
    )
    assert empty_hits[0]["job_posting_id"] == "jp-d1"
    assert fake.calls[-1][0] == RPC_MATCH_JOB_POSTINGS

    # 4. Hybrid RPC failure -> automatic fallback to dense RPC.
    fake.errors[RPC_MATCH_JOB_POSTINGS_HYBRID] = APIError({"message": "rpc missing"})
    fb_hits = await repo.search_job_postings(
        [0.1] * 4, query_text="Kotlin", retrieval_mode="hybrid"
    )
    assert fb_hits[0]["job_posting_id"] == "jp-d1"
    assert [c[0] for c in fake.calls[-2:]] == [
        RPC_MATCH_JOB_POSTINGS_HYBRID,
        RPC_MATCH_JOB_POSTINGS,
    ]


@pytest.mark.asyncio
async def test_dedup_preserves_rrf_rank_and_service_forwards_query_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "TAVILY_API_KEY", "")
    # Same company has two postings: jp-rrf has higher rrf_score despite lower cosine similarity.
    deduped = deduplicate_by_company(
        [
            {"job_posting_id": "jp-sim", "company_id": "c1", "similarity": 0.90, "rrf_score": 0.01},
            {"job_posting_id": "jp-rrf", "company_id": "c1", "similarity": 0.72, "rrf_score": 0.03},
            {"job_posting_id": "jp-2", "company_id": "c2", "similarity": 0.85, "rrf_score": 0.02},
        ]
    )
    assert [d["job_posting_id"] for d in deduped] == ["jp-rrf", "jp-2"]

    captured: list[dict[str, Any]] = []

    class _HybridFakeRepo:
        async def search_job_postings(
            self,
            query_embedding: list[float],
            match_threshold: float = 0.45,
            match_count: int = 15,
            filter_level: str | None = None,
            *,
            query_text: str | None = None,
            retrieval_mode: str | None = None,
        ) -> list[dict[str, Any]]:
            captured.append(
                {
                    "threshold": match_threshold,
                    "query_text": query_text,
                    "retrieval_mode": retrieval_mode,
                }
            )
            return [
                {
                    "job_posting_id": "jp-1",
                    "company_id": "comp-1",
                    "company_name": "TechCorp",
                    "job_title": "Android Developer",
                    "job_level": "fresher",
                    "required_skills": ["Kotlin", "Hilt"],
                    "nice_to_have_skills": [],
                    "similarity": 0.78,
                    "rrf_score": 0.024,
                },
                {
                    "job_posting_id": "jp-2",
                    "company_id": "comp-2",
                    "company_name": "AppVN",
                    "job_title": "Mobile Engineer",
                    "job_level": "fresher",
                    "required_skills": ["Kotlin"],
                    "nice_to_have_skills": [],
                    "similarity": 0.71,
                    "rrf_score": 0.019,
                },
                {
                    "job_posting_id": "jp-3",
                    "company_id": "comp-3",
                    "company_name": "CodeLab",
                    "job_title": "Kotlin Engineer",
                    "job_level": "junior",
                    "required_skills": ["Ktor"],
                    "nice_to_have_skills": [],
                    "similarity": 0.68,
                    "rrf_score": 0.017,
                },
            ]

        async def save_match_results(
            self, job_id: str, profile_id: str, results: list[dict[str, Any]]
        ) -> list[dict[str, Any]]:
            return [{"id": "mr-1", **r} for r in results]

    batch = LLMMatchBatchResponse(
        evaluations=[
            LLMMatchEvaluationItem(
                job_posting_id="jp-1",
                company_id="comp-1",
                match_score=80,
                score_breakdown=ScoreBreakdown(skills=85, experience=75, projects=80),
                matched_skills=["Kotlin"],
                missing_skills=["Hilt"],
                reasoning="Strong Kotlin match.",
            )
        ]
    )
    fn = AsyncMock(return_value=SimpleNamespace(parsed=batch, text=batch.model_dump_json()))
    gemini = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=fn)))

    profile = {
        "id": "p1",
        "headline": "Fresher Android Developer",
        "skills": [{"name": "Kotlin", "verified_by": ["cv", "github"]}],
        "embedding": [0.1] * 8,
    }
    async with httpx.AsyncClient() as hc:
        svc = MatchingService(
            match_repo=_HybridFakeRepo(),  # type: ignore[arg-type]
            gemini_client=gemini,
            tavily_http_client=hc,
        )
        saved = await svc.run_for_job(
            "job-1", "p1", "u1", profile_data=profile, retrieval_mode="hybrid"
        )

    assert len(saved) == 1
    assert captured[0]["threshold"] == MATCH_VECTOR_THRESHOLD_PRIMARY
    assert captured[0]["retrieval_mode"] == "hybrid"
    assert "Kotlin" in str(captured[0]["query_text"])

    node_out = await retrieve_candidates_node(
        {
            "candidate_profile": profile,
            "query_embedding": [0.1] * 8,
            "retrieval_mode": "dense",
        },
        config={"configurable": {"match_repo": _HybridFakeRepo()}},
    )
    assert len(node_out["retrieved_candidates"]) == 3
    assert captured[-1]["retrieval_mode"] == "dense"
