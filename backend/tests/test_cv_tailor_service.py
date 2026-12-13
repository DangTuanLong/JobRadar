"""Unit & API tests for Grounded CV Tailoring, 2-way JD grounding, caching, and IDOR."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock
from uuid import uuid4

import google.genai as genai
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from google.genai import _transformers as genai_transformers
from google.genai import errors as genai_errors

from app.api.v1.matches import get_cv_tailor_service
from app.core.config import settings
from app.core.security import get_jwks_client
from app.main import app
from app.schemas.cv_tailor import LLMBulletRewriteItem, LLMTailorCvOutput, ProjectUpgradeSuggestion
from app.services.cv_tailor_service import (
    CvTailorService,
    verify_grounding,
    verify_project_recommendations,
)
from app.services.enrichment.cache import TTLCache
from app.services.explainability import audit_claim_specificity

TEST_SUPABASE_URL = "https://test-project.supabase.co"


def _sample_profile(updated_at: str = "2026-11-28T08:00:00Z") -> dict[str, Any]:
    exp_desc = "Developed offline-first order tracking screen with Jetpack Compose and Room."
    gh_hl = "FoodieNow (Kotlin, 18 stars): Modular food delivery app using Hilt and Flow."
    return {
        "id": "prof-1",
        "user_id": "owner-1",
        "full_name": "Nguyen Minh Khoa",
        "headline": "Fresher Android & Django Developer",
        "years_of_experience": 1.0,
        "skills": [
            {"name": "Kotlin", "category": "language", "level": "advanced", "verified_by": ["cv"]},
            {"name": "JavaScript", "category": "language", "level": "intermediate"},
        ],
        "experiences": [{
            "title": "Android Intern", "organization": "AlphaTech", "item_type": "work",
            "description": exp_desc, "technologies": ["Kotlin", "Jetpack Compose", "Room"],
        }],
        "enrichment_summary": {
            "github_username": "khoa-dev", "github_top_languages": ["Kotlin"],
            "github_highlights": [gh_hl],
        },
        "profile_summary": "Android developer building responsive mobile apps in Kotlin.",
        "updated_at": updated_at,
    }


def _sample_match_row(
    match_id: str, owner_id: str = "owner-1", updated_at: str = "2026-11-28T08:00:00Z"
) -> dict[str, Any]:
    prof = {**_sample_profile(updated_at=updated_at), "user_id": owner_id}
    return {
        "id": match_id, "job_id": str(uuid4()), "profile_id": prof["id"],
        "company_id": "comp-1", "job_posting_id": "jp-1", "match_score": 82,
        "matched_skills": ["Kotlin", "Jetpack Compose", "Hilt"],
        "missing_skills": ["Ktor", "Go", "Java"],
        "companies": {"id": "comp-1", "name": "MoMo", "tech_stack": ["Kotlin", "Flow"]},
        "job_postings": {
            "id": "jp-1",
            "title": "Android Engineer (Kotlin)",
            "level": "fresher",
            "required_skills": ["Kotlin", "Jetpack Compose", "Hilt", "Ktor"],
            "nice_to_have_skills": ["Go", "Java"],
            "description": "Build high-traffic fintech mobile experiences with Kotlin and Compose.",
        },
        "candidate_profiles": prof,
    }


class _FakeTailorMatchRepo:
    def __init__(self) -> None:
        self.rows: dict[str, dict[str, Any]] = {}

    async def get_match_detail_for_user(self, match_id: str, user_id: str) -> dict[str, Any] | None:
        row = self.rows.get(match_id)
        prof = (row or {}).get("candidate_profiles") or {}
        return dict(row) if row is not None and str(prof.get("user_id") or "") == user_id else None


def _fake_gemini(mock_fn: AsyncMock) -> Any:
    return SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=mock_fn)))


def _valid_llm_output() -> LLMTailorCvOutput:
    b1 = LLMBulletRewriteItem(
        section="experience",
        original_text="Developed offline-first order tracking screen with Room.",
        rewritten_text="Xây dựng màn hình theo dõi đơn hàng offline-first bằng Jetpack Compose.",
        highlighted_keywords=["Jetpack Compose", "Room", "Kotlin"],
        evidence_source="cv", evidence_ref="cv:AlphaTech",
        evidence_excerpt="offline-first order tracking screen with Jetpack Compose",
        jd_source_type="jd_required",
        jd_requirement_target="Yêu cầu bắt buộc Kotlin và Jetpack Compose",
        improvement_rationale="Nhấn mạnh cơ chế offline-first với Room và Jetpack Compose.",
    )
    b2 = LLMBulletRewriteItem(
        section="project", original_text="FoodieNow modular food delivery app",
        rewritten_text="Thiết kế kiến trúc đa module cho ứng dụng FoodieNow với Hilt và Flow.",
        highlighted_keywords=["Hilt", "Flow"],
        evidence_source="github_repo", evidence_ref="github:FoodieNow",
        evidence_excerpt="Modular food delivery app using Hilt and Flow",
        jd_source_type="jd_required",
        jd_requirement_target="Kubernetes multi-cluster orchestration",
        improvement_rationale="Rất tốt",
    )
    rec = ProjectUpgradeSuggestion(
        title="Chuyển tầng mạng của FoodieNow sang Ktor Client",
        target_skills=["Ktor"],
        description="Thay thế client HTTP tĩnh bằng Ktor Client có interceptor và retry.",
        reference_repo="github:FoodieNow",
        estimated_effort="2 ngày",
        company_gap_rationale="Khá phù hợp",
    )
    return LLMTailorCvOutput(rewritten_bullets=[b1, b2], project_recommendations=[rec])


def _jwt_for(private_key: ec.EllipticCurvePrivateKey, user_id: str) -> str:
    now = datetime.now(tz=UTC)
    claims = {
        "sub": user_id,
        "aud": "authenticated",
        "iss": f"{TEST_SUPABASE_URL}/auth/v1",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=15)).timestamp()),
    }
    return jwt.encode(claims, private_key, algorithm="ES256", headers={"kid": "k1"})


def test_llm_tailor_schema_compatible_with_gemini_t_schema() -> None:
    client = genai.Client(api_key="test-offline-key")
    schema = genai_transformers.t_schema(client._api_client, LLMTailorCvOutput)
    assert schema.defs is None and schema.ref is None
    assert "rewritten_bullets" in (schema.properties or {})


def test_verify_grounding_filters_hallucinations_and_grounds_2way_jd_fields(
    caplog: pytest.LogCaptureFixture,
) -> None:
    b_ok = LLMBulletRewriteItem(
        section="summary",
        original_text="Android developer building responsive mobile apps in Kotlin.",
        rewritten_text="Lập trình viên Android phát triển ứng dụng Kotlin phản hồi nhanh.",
        highlighted_keywords=["Kotlin"], evidence_source="cv", evidence_ref="cv:Summary",
        evidence_excerpt="Android developer building responsive apps in Kotlin",
    )
    b_inj = LLMBulletRewriteItem(
        section="project", original_text="FoodieNow app",
        rewritten_text="Tích hợp Ktor Client bất đồng bộ cho ứng dụng giao đồ ăn FoodieNow.",
        highlighted_keywords=["Ktor"],
        evidence_source="github_repo", evidence_ref="github:FoodieNow",
        evidence_excerpt="Modular food delivery app using Hilt and Flow",
    )
    b_fake = LLMBulletRewriteItem(
        section="experience", original_text="Scaled Kafka cluster",
        rewritten_text="Vận hành cụm Kafka xử lý 500k sự kiện mỗi giây.",
        highlighted_keywords=["Kotlin"], evidence_source="cv", evidence_ref="cv:FakeCorp",
        evidence_excerpt="Architected distributed Kafka cluster handling 500k events/sec",
    )
    bullets = [*_valid_llm_output().rewritten_bullets, b_ok, b_inj, b_fake]
    job_ctx = {
        "company_name": "MoMo",
        "job_title": "Android Engineer (Kotlin)",
        "required_skills": ["Kotlin", "Jetpack Compose", "Hilt", "Ktor"],
        "nice_to_have_skills": ["Go", "Java"],
        "company_tech_stack": ["Kotlin", "Flow"],
        "job_description": "Build high-traffic fintech mobile experiences.",
    }
    with caplog.at_level(logging.WARNING):
        verified = verify_grounding(
            bullets,
            profile=_sample_profile(),
            missing_skills=["Ktor", "Go", "Java"],
            match_id="m1",
            job_context=job_ctx,
        )

    assert len(verified) == 3 and all(item.grounding_verified is True for item in verified)
    assert all("ktor" not in item.rewritten_text.lower() for item in verified)
    assert "kubernetes" not in verified[1].jd_requirement_target.lower()
    assert "Hilt" in verified[1].jd_requirement_target
    assert verified[1].jd_source_type == "jd_required"
    assert audit_claim_specificity(verified[1].improvement_rationale, {"hilt", "flow"}).is_specific

    recs = verify_project_recommendations(
        _valid_llm_output().project_recommendations, job_context=job_ctx, missing_skills=["Ktor"]
    )
    assert "Ktor" in recs[0].company_gap_rationale and "MoMo" in recs[0].company_gap_rationale
    warnings = " ".join(rec.message for rec in caplog.records)
    assert "injected unverified skill='Ktor'" in warnings
    assert "unverifiable evidence_excerpt" in warnings


@pytest.fixture()
def tailor_api_ctx(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[tuple[TestClient, _FakeTailorMatchRepo, AsyncMock, ec.EllipticCurvePrivateKey]]:
    private_key = ec.generate_private_key(ec.SECP256R1())
    get_jwks_client.cache_clear()
    monkeypatch.setattr(settings, "SUPABASE_URL", TEST_SUPABASE_URL)
    jwks = SimpleNamespace(
        get_signing_key_from_jwt=lambda _tok: SimpleNamespace(key=private_key.public_key())
    )
    monkeypatch.setattr("app.core.security.get_jwks_client", lambda: jwks)

    fake_repo, out = _FakeTailorMatchRepo(), _valid_llm_output()
    gen_mock = AsyncMock(return_value=SimpleNamespace(parsed=out, text=out.model_dump_json()))
    svc = CvTailorService(
        match_repo=fake_repo,  # type: ignore[arg-type]
        gemini_client=_fake_gemini(gen_mock),
        cache=TTLCache(maxsize=128, ttl_seconds=1800.0),
    )
    app.dependency_overrides[get_cv_tailor_service] = lambda: svc
    try:
        with TestClient(app) as client:
            yield client, fake_repo, gen_mock, private_key
    finally:
        app.dependency_overrides.clear()
        get_jwks_client.cache_clear()


def test_tailor_cv_api_200_caching_and_idor_404(
    tailor_api_ctx: tuple[TestClient, _FakeTailorMatchRepo, AsyncMock, ec.EllipticCurvePrivateKey],
) -> None:
    client, repo, gen_mock, key = tailor_api_ctx
    mid = str(uuid4())
    repo.rows[mid] = _sample_match_row(mid, owner_id="owner-1")
    owner_hdr = {"Authorization": f"Bearer {_jwt_for(key, 'owner-1')}"}
    other_hdr = {"Authorization": f"Bearer {_jwt_for(key, 'intruder-user')}"}

    assert client.post(f"/api/v1/matches/{mid}/tailor-cv").status_code == 401
    idor = client.post(f"/api/v1/matches/{mid}/tailor-cv", headers=other_hdr)
    assert idor.status_code == 404 and idor.json()["error"]["code"] == "MATCH_NOT_FOUND"
    assert client.post("/api/v1/matches/bad-id/tailor-cv", headers=owner_hdr).status_code == 404
    assert gen_mock.await_count == 0

    r1 = client.post(f"/api/v1/matches/{mid}/tailor-cv", headers=owner_hdr)
    data = r1.json()["data"]
    assert r1.status_code == 200 and data["company_name"] == "MoMo"
    assert len(data["rewritten_bullets"]) == 2 and gen_mock.await_count == 1
    assert data["rewritten_bullets"][0]["jd_source_type"] == "jd_required"
    assert data["project_recommendations"][0]["company_gap_rationale"] != ""

    assert client.post(f"/api/v1/matches/{mid}/tailor-cv", headers=owner_hdr).status_code == 200
    assert gen_mock.await_count == 1
    repo.rows[mid]["candidate_profiles"]["updated_at"] = "2026-11-28T09:30:00Z"
    assert client.post(f"/api/v1/matches/{mid}/tailor-cv", headers=owner_hdr).status_code == 200
    assert gen_mock.await_count == 2


@pytest.mark.asyncio
async def test_cv_tailor_service_handles_timeout_rate_limit_and_bad_json(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "GEMINI_MODEL_MATCHING", "gemini-4-hydrogen")
    monkeypatch.setattr(settings, "GEMINI_MODEL_FALLBACK", None)
    mid, repo = str(uuid4()), _FakeTailorMatchRepo()
    repo.rows[mid] = _sample_match_row(mid, owner_id="u1")
    rl_err = genai_errors.ClientError(429, {"error": {"status": "RESOURCE_EXHAUSTED"}})

    for err, exp_status, exp_code in [
        (TimeoutError("deadline"), 502, "AI_SERVICE_UNAVAILABLE"),
        (rl_err, 429, "AI_RATE_LIMITED"),
    ]:
        svc = CvTailorService(
            match_repo=repo,  # type: ignore[arg-type]
            gemini_client=_fake_gemini(AsyncMock(side_effect=err)),
            cache=TTLCache(),
        )
        with pytest.raises(Exception) as exc_info:
            await svc.tailor_cv_for_match(mid, "u1")
        assert getattr(exc_info.value, "status_code", None) == exp_status
        assert getattr(exc_info.value, "code", None) == exp_code

    bad_resp = SimpleNamespace(parsed=None, text="{bad")
    bad_svc = CvTailorService(
        match_repo=repo,  # type: ignore[arg-type]
        gemini_client=_fake_gemini(AsyncMock(return_value=bad_resp)),
        cache=TTLCache(),
    )
    with pytest.raises(Exception) as bad_info:
        await bad_svc.tailor_cv_for_match(mid, "u1")
    assert getattr(bad_info.value, "code", None) == "CV_TAILOR_PARSE_FAILED"
