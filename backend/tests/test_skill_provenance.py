"""Offline unit tests for Phase 7.2 Profile Skill Provenance & GitHub Repo Evidence Tracking."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pymupdf
import pytest

from app.core.constants import MIME_PDF
from app.prompts.cv_extraction import CV_EXTRACTION_SYSTEM_INSTRUCTION
from app.schemas.profile import (
    CandidateProfileExtracted,
    CandidateProfileResponse,
    CandidateProfileUpdate,
    ExperienceItem,
    ExternalLinks,
    SkillEvidenceItem,
    SkillItem,
)
from app.services.cv_parser_service import parse_cv_document
from app.services.enrichment.cache import TTLCache
from app.services.enrichment.enrichment_service import enrich_profile
from app.services.enrichment.github_client import fetch_github_enrichment
from app.services.enrichment.skill_provenance import (
    CV_FALLBACK_SOURCE_LABEL,
    MANUAL_SKILL_SOURCE_LABEL,
    MAX_EVIDENCE_ITEMS_PER_SKILL,
    deduplicate_evidence_items,
)
from app.services.explainability import audit_claim_specificity, build_evidence_inventory
from app.services.profile_service import ProfileService

BACKEND_DIR = Path(__file__).resolve().parents[1]
TASK_7_2_FILES = (
    BACKEND_DIR / "app" / "schemas" / "profile.py",
    BACKEND_DIR / "app" / "prompts" / "cv_extraction.py",
    BACKEND_DIR / "app" / "services" / "enrichment" / "github_client.py",
    BACKEND_DIR / "app" / "services" / "enrichment" / "skill_provenance.py",
    BACKEND_DIR / "app" / "services" / "enrichment" / "enrichment_service.py",
    BACKEND_DIR / "app" / "services" / "enrichment" / "__init__.py",
    BACKEND_DIR / "app" / "services" / "cv_parser_service.py",
    BACKEND_DIR / "app" / "services" / "profile_service.py",
    Path(__file__).resolve(),
)


def _minimal_pdf() -> bytes:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Candidate CV - Android Kotlin Developer")
    data = doc.tobytes()
    doc.close()
    return data


def _ev(source_type: str, label: str, excerpt: str, url: str | None = None) -> SkillEvidenceItem:
    return SkillEvidenceItem(
        source_type=source_type,  # type: ignore[arg-type]
        source_label=label,
        source_url=url,
        proof_excerpt=excerpt,
    )


class _InMemoryProfileRepo:
    def __init__(self, row: dict[str, Any]) -> None:
        self.row = dict(row)

    async def get_latest_profile(self, user_id: str) -> dict[str, Any] | None:
        return dict(self.row) if self.row.get("user_id") == user_id else None

    async def update_profile(
        self, profile_id: str, user_id: str, data: dict[str, Any]
    ) -> dict[str, Any] | None:
        if str(self.row.get("id")) != profile_id or self.row.get("user_id") != user_id:
            return None
        self.row.update(data)
        return dict(self.row)


def test_legacy_db_profiles_deserialize_with_safe_defaults() -> None:
    legacy = {
        "id": str(uuid4()),
        "user_id": "user-legacy",
        "skills": [{"name": "Kotlin", "category": "language", "level": "advanced"}],
        "enrichment_summary": {"github_username": "devuser", "github_public_repos": 3},
    }
    parsed = CandidateProfileResponse.model_validate(legacy)
    assert parsed.skills[0].level_rationale is None and parsed.skills[0].evidence_items == []
    assert parsed.enrichment_summary.github_repos == []

    nulls = {
        "id": str(uuid4()),
        "user_id": "user-nulls",
        "skills": [{"name": "Python", "level_rationale": "   ", "evidence_items": None}],
        "enrichment_summary": {"github_repos": None},
    }
    parsed_nulls = CandidateProfileResponse.model_validate(nulls)
    assert parsed_nulls.skills[0].level_rationale is None
    assert parsed_nulls.skills[0].evidence_items == []
    assert parsed_nulls.enrichment_summary.github_repos == []


@pytest.mark.asyncio
async def test_stage1_cv_extraction_preserves_and_synthesizes_provenance() -> None:
    for required in ("level_rationale", "evidence_items", "rất tốt"):
        assert required in CV_EXTRACTION_SYSTEM_INSTRUCTION

    ev_high = _ev("cv", "cv: đồ án foodienow", "Triển khai MVVM, Coroutines và Hilt ở FoodieNow.")
    raw_llm_profile = CandidateProfileExtracted(
        full_name="Tran Thi B",
        headline="Android Developer",
        skills=[
            SkillItem(
                name="kotlin", level="beginner",
                evidence_items=[_ev("cv", "CV: Đồ án FoodieNow", "Viết app bằng Kotlin.")],
            ),
            SkillItem(
                name="Kotlin", category="language", level="advanced",
                level_rationale="Ứng viên sử dụng Kotlin rất tốt", evidence_items=[ev_high],
            ),
            SkillItem(name="Spring Boot", category="framework", level="intermediate"),
            SkillItem(name="Git", category="tool", level="intermediate"),
        ],
        experiences=[
            ExperienceItem(
                title="Đồ án Quản lý kho", organization="ĐH Bách Khoa",
                description="Xây dựng REST API quản lý tồn kho bằng Spring Boot và MySQL.",
                technologies=["Spring Boot", "MySQL"],
            )
        ],
        profile_summary="Android and backend student developer.",
    )
    resp = SimpleNamespace(parsed=raw_llm_profile, text=raw_llm_profile.model_dump_json())
    gen = AsyncMock(return_value=resp)
    client = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=gen)))

    parsed = await parse_cv_document(_minimal_pdf(), MIME_PDF, client=client)
    by_name = {s.name.lower(): s for s in parsed.skills}

    kotlin = by_name["kotlin"]
    assert kotlin.level == "advanced" and kotlin.category == "language"
    assert len(kotlin.evidence_items) == 1
    assert "Coroutines" in kotlin.evidence_items[0].proof_excerpt
    assert kotlin.level_rationale is not None and "Căn cứ" in kotlin.level_rationale
    assert audit_claim_specificity(kotlin.level_rationale, {"kotlin", "coroutines"}).is_specific

    spring_label = by_name["spring boot"].evidence_items[0].source_label
    assert spring_label == "CV: Đồ án Quản lý kho @ ĐH Bách Khoa"
    assert by_name["spring boot"].level_rationale is not None
    assert by_name["git"].evidence_items[0].source_label == CV_FALLBACK_SOURCE_LABEL


@pytest.mark.asyncio
async def test_github_client_and_enrichment_attach_repo_and_portfolio_provenance() -> None:
    repos_payload = [
        {
            "name": "FoodieNow", "fork": False, "language": "Kotlin", "stargazers_count": 12,
            "html_url": "https://github.com/devuser/FoodieNow",
            "pushed_at": "2026-11-01T00:00:00Z", "topics": ["jetpack-compose", "hilt"],
            "description": "Food delivery Android app",
        },
        {
            "name": "cli-helper", "fork": False, "language": "Python", "stargazers_count": 2,
            "pushed_at": "2026-10-01T00:00:00Z", "topics": [], "description": "Small CLI utility",
        },
        {"name": "forked-lib", "fork": True, "language": "Rust", "stargazers_count": 50},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://api.github.com/users/devuser":
            return httpx.Response(200, json={"login": "devuser", "public_repos": 3})
        if url.startswith("https://api.github.com/users/devuser/repos"):
            return httpx.Response(200, json=repos_payload)
        if url.endswith("/FoodieNow/readme"):
            return httpx.Response(
                200, text="# FoodieNow\nImplements MVVM, Room Database, Hilt DI and Coroutines."
            )
        if url == "https://r.jina.ai/https://devuser.me":
            return httpx.Response(200, text="# Portfolio\nAndroid UI built with Jetpack Compose.")
        return httpx.Response(404)

    profile = CandidateProfileExtracted(
        headline="Fresher Android Developer",
        skills=[
            SkillItem(
                name="Kotlin", category="language", level="intermediate", verified_by=["cv"],
                level_rationale="Xây dựng 2 đồ án Android bằng Kotlin với kiến trúc MVVM.",
                evidence_items=[_ev("cv", "CV: Đồ án Android", "Ứng dụng Android Kotlin.")],
            ),
            SkillItem(name="Jetpack Compose", category="framework", verified_by=["cv"]),
            SkillItem(name="Room", category="database", verified_by=["cv"]),
        ],
        external_links=ExternalLinks(
            github="https://github.com/devuser", portfolio="https://devuser.me"
        ),
    )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        gh_raw = await fetch_github_enrichment(
            "https://github.com/devuser", cache=TTLCache(), http_client=client
        )
        enriched = await enrich_profile(profile, cache=TTLCache(), http_client=client)

    assert [r.name for r in gh_raw.repos] == ["FoodieNow", "cli-helper"]
    assert gh_raw.repos[0].html_url == "https://github.com/devuser/FoodieNow"
    assert gh_raw.repos[0].readme_excerpt is not None
    assert "Hilt DI" in gh_raw.repos[0].readme_excerpt
    assert gh_raw.repos[1].html_url == "https://github.com/devuser/cli-helper"
    assert gh_raw.repos[1].readme_excerpt is None

    by_name = {s.name.lower(): s for s in enriched.profile.skills}
    kotlin_gh = next(e for e in by_name["kotlin"].evidence_items if e.source_type == "github")
    assert kotlin_gh.source_label == "GitHub: FoodieNow"
    assert kotlin_gh.source_url == "https://github.com/devuser/FoodieNow"
    assert "Ngôn ngữ chính của repo FoodieNow (12★)" in kotlin_gh.proof_excerpt

    compose = by_name["jetpack compose"]
    assert set(compose.verified_by) == {"cv", "github", "portfolio"}
    pf_ev = next(e for e in compose.evidence_items if e.source_type == "portfolio")
    assert pf_ev.source_url == "https://devuser.me"
    room_gh = next(e for e in by_name["room"].evidence_items if e.source_type == "github")
    assert "README repo FoodieNow" in room_gh.proof_excerpt

    hilt = by_name["hilt"]
    assert hilt.verified_by == ["github"] and hilt.level_rationale is not None
    assert audit_claim_specificity(hilt.level_rationale, {"hilt"}).is_specific

    merged_dict = {
        **enriched.profile.model_dump(),
        "enrichment_summary": enriched.enrichment_summary.model_dump(),
    }
    gh_anchor = build_evidence_inventory(merged_dict, None).get("GH-REPO-1")
    assert gh_anchor is not None and gh_anchor.source_url == "https://github.com/devuser/FoodieNow"


def test_deduplicate_evidence_items_merges_case_insensitively_and_caps_at_four() -> None:
    items = [
        _ev("cv", CV_FALLBACK_SOURCE_LABEL, "Listed"),
        _ev("github", "github: repoa", "Short"),
        _ev("github", "GitHub: RepoA", "Ngôn ngữ chính RepoA (10★)", "https://github.com/u/RepoA"),
        _ev("github", "GitHub: RepoB", "RepoB (8★)", "https://github.com/u/RepoB"),
        _ev("cv", "CV: Đồ án tốt nghiệp", "Xây dựng backend microservice."),
        _ev("portfolio", "Portfolio", "Demo dự án.", "https://u.dev"),
    ]
    deduped = deduplicate_evidence_items(items)
    assert len(deduped) == MAX_EVIDENCE_ITEMS_PER_SKILL
    assert CV_FALLBACK_SOURCE_LABEL not in [e.source_label for e in deduped]
    repo_a = next(e for e in deduped if e.source_label == "GitHub: RepoA")
    assert repo_a.source_url == "https://github.com/u/RepoA"


@pytest.mark.asyncio
async def test_put_profile_preserves_existing_provenance_and_tags_manual_skills(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _fake_embed(_text: str, **_kwargs: Any) -> list[float]:
        return [0.1] * 768

    monkeypatch.setattr("app.services.profile_service.generate_embedding", _fake_embed)
    gh_ev = _ev(
        "github", "GitHub: FoodieNow", "Repo FoodieNow (12★)", "https://github.com/u/FoodieNow"
    )
    existing_skill = SkillItem(
        name="Kotlin", category="language", level="intermediate", verified_by=["cv", "github"],
        level_rationale="Triển khai MVVM trong repo FoodieNow (12★).", evidence_items=[gh_ev],
    )
    repo = _InMemoryProfileRepo({"id": str(uuid4()), "user_id": "u-1", "skills": [existing_skill]})
    svc = ProfileService(profile_repo=repo)  # type: ignore[arg-type]
    updated = await svc.update_my_profile(
        "u-1",
        CandidateProfileUpdate(
            skills=[
                SkillItem(name="kotlin", category="language", level="advanced", verified_by=["cv"]),
                SkillItem(name="GraphQL", category="framework", level="beginner"),
            ]
        ),
    )
    by_name = {s.name.lower(): s for s in updated.skills}
    assert by_name["kotlin"].level == "advanced"
    assert by_name["kotlin"].evidence_items[0].source_label == "GitHub: FoodieNow"
    assert by_name["kotlin"].level_rationale == "Triển khai MVVM trong repo FoodieNow (12★)."

    graphql = by_name["graphql"]
    assert graphql.verified_by == ["cv"] and len(graphql.evidence_items) == 1
    assert graphql.evidence_items[0].source_type == "cv"
    assert graphql.evidence_items[0].source_label == MANUAL_SKILL_SOURCE_LABEL


def test_task_7_2_files_stay_within_300_line_budget() -> None:
    for path in TASK_7_2_FILES:
        line_count = len(path.read_text(encoding="utf-8").splitlines())
        assert line_count <= 300, f"{path.name} exceeded 300 lines ({line_count})"
