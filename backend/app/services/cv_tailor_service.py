"""Service orchestrating ownership checks, caching, Gemini call, and 2-way grounding."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, NoReturn
from uuid import UUID

from google import genai
from google.genai import types
from pydantic import ValidationError

from app.core.config import settings
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.db.repositories.match_repository import MatchRepository
from app.db.repositories.profile_repository import ProfileRepository
from app.prompts.cv_tailor_prompt import (
    CV_TAILOR_SYSTEM_INSTRUCTION,
    build_candidate_corpora,
    build_cv_tailor_user_prompt,
    compute_unverified_missing_skills,
    resolve_tailor_language,
)
from app.schemas.cv_tailor import (
    LLMTailorCvOutput,
    TailorCvRequest,
    TailorCvResponseData,
)
from app.services.cv_tailor_grounding import (
    CORE_TOKEN_OVERLAP_THRESHOLD,
    MIN_OVERLAP_TOKENS,
    is_excerpt_grounded,
    verify_grounding,
    verify_project_recommendations,
)
from app.services.enrichment.cache import TTLCache
from app.services.gemini_client import (
    build_thinking_config,
    call_gemini_with_fallback,
    get_gemini_client,
)

logger = get_logger(__name__)

CV_TAILOR_CACHE_MAXSIZE = 128
CV_TAILOR_CACHE_TTL_SECONDS = 1800.0
MATCH_NOT_FOUND_MESSAGE = "Match result not found."

cv_tailor_cache = TTLCache(maxsize=CV_TAILOR_CACHE_MAXSIZE, ttl_seconds=CV_TAILOR_CACHE_TTL_SECONDS)

__all__ = [
    "CORE_TOKEN_OVERLAP_THRESHOLD",
    "CV_TAILOR_CACHE_MAXSIZE",
    "CV_TAILOR_CACHE_TTL_SECONDS",
    "CvTailorService",
    "MIN_OVERLAP_TOKENS",
    "cv_tailor_cache",
    "is_excerpt_grounded",
    "make_cv_tailor_cache_key",
    "verify_grounding",
    "verify_project_recommendations",
]


def _raise_not_found(cause: Exception | None = None) -> NoReturn:
    err = AppException(status_code=404, code="MATCH_NOT_FOUND", message=MATCH_NOT_FOUND_MESSAGE)
    if cause is not None:
        raise err from cause
    raise err


def make_cv_tailor_cache_key(
    match_id: str, profile_updated_at: str | None, language: str = "vi"
) -> str:
    """Build deterministic cache key scoped to (match_id, profile.updated_at, language)."""
    updated = (profile_updated_at or "none").strip()
    return f"cv_tailor:v1.2:{match_id.strip().lower()}:{updated}:{language.strip().lower()}"


def _parse_tailor_output(response: object) -> LLMTailorCvOutput:
    parsed = getattr(response, "parsed", None)
    if isinstance(parsed, LLMTailorCvOutput):
        return parsed
    if isinstance(parsed, dict):
        return LLMTailorCvOutput.model_validate(parsed)
    raw_text = getattr(response, "text", None)
    if isinstance(raw_text, str) and raw_text.strip():
        return LLMTailorCvOutput.model_validate_json(raw_text)
    raise ValueError("Gemini CV tailoring response contained neither parsed object nor JSON text.")


class CvTailorService:
    """Orchestrates ownership verification, caching, Gemini call, and grounding checks."""

    def __init__(
        self,
        *,
        match_repo: MatchRepository | None = None,
        profile_repo: ProfileRepository | None = None,
        gemini_client: genai.Client | None = None,
        cache: TTLCache | None = None,
    ) -> None:
        self._match_repo = match_repo if match_repo is not None else MatchRepository()
        self._profile_repo = profile_repo if profile_repo is not None else ProfileRepository()
        self._gemini_client = gemini_client
        self._cache = cache if cache is not None else cv_tailor_cache

    async def tailor_cv_for_match(
        self, match_id: str, user_id: str, request: TailorCvRequest | None = None
    ) -> TailorCvResponseData:
        """Generate strictly grounded CV bullet rewrites and project recommendations."""
        try:
            parsed_uuid = UUID(match_id)
        except ValueError as exc:
            _raise_not_found(exc)

        canonical_id, req = str(parsed_uuid), (request or TailorCvRequest())
        match_row = await self._match_repo.get_match_detail_for_user(canonical_id, user_id)
        if match_row is None:
            _raise_not_found()

        profile = match_row.get("candidate_profiles")
        if not isinstance(profile, Mapping):
            profile = await self._profile_repo.get_latest_profile(user_id)
        if not isinstance(profile, Mapping):
            _raise_not_found()

        bullet_lang = resolve_tailor_language(req.language, profile)
        cache_key = make_cv_tailor_cache_key(
            canonical_id, str(profile.get("updated_at") or ""), bullet_lang
        )
        if not req.force_refresh and (cached := self._cache.get(cache_key)) is not None:
            return TailorCvResponseData.model_validate(cached)

        company = match_row.get("companies") if isinstance(match_row.get("companies"), dict) else {}
        posting = (
            match_row.get("job_postings") if isinstance(match_row.get("job_postings"), dict) else {}
        )
        company_name = str(company.get("name") or match_row.get("company_name") or "Unknown")
        job_title = str(posting.get("title") or match_row.get("job_title") or "Target Role")
        job_level = str(posting.get("level") or "")
        req_skills = [str(s) for s in (posting.get("required_skills") or [])]
        nice_skills = [str(s) for s in (posting.get("nice_to_have_skills") or [])]
        comp_stack = [str(s) for s in (company.get("tech_stack") or [])]
        jd_desc = str(posting.get("description") or "")
        missing_skills = [str(s) for s in (match_row.get("missing_skills") or [])]
        job_context: dict[str, Any] = {
            "company_name": company_name,
            "job_title": job_title,
            "job_level": job_level,
            "required_skills": req_skills,
            "nice_to_have_skills": nice_skills,
            "company_tech_stack": comp_stack,
            "job_description": jd_desc,
        }

        _, _, full_norm = build_candidate_corpora(profile)
        prompt = build_cv_tailor_user_prompt(
            profile=profile,
            company_name=company_name,
            job_title=job_title,
            job_level=job_level,
            required_skills=req_skills,
            nice_to_have_skills=nice_skills,
            job_description=jd_desc,
            matched_skills=[str(s) for s in (match_row.get("matched_skills") or [])],
            missing_skills=missing_skills,
            unverified_missing_skills=compute_unverified_missing_skills(missing_skills, full_norm),
            focus_skills=req.focus_skills,
            company_tech_stack=comp_stack,
            language=bullet_lang,
        )
        client = self._gemini_client or get_gemini_client()

        async def _call(model: str) -> Any:
            thinking = build_thinking_config(model, settings.GEMINI_MATCHING_THINKING_LEVEL)
            cfg = types.GenerateContentConfig(
                system_instruction=CV_TAILOR_SYSTEM_INSTRUCTION,
                response_mime_type="application/json",
                response_schema=LLMTailorCvOutput,
                thinking_config=thinking,
            )
            return await client.aio.models.generate_content(
                model=model, contents=prompt, config=cfg
            )

        response = await call_gemini_with_fallback(
            "cv_tailoring",
            _call,
            primary_model=settings.GEMINI_MODEL_MATCHING,
            fallback_model=settings.GEMINI_MODEL_FALLBACK,
            timeout_seconds=settings.GEMINI_MATCHING_TIMEOUT_SECONDS,
        )
        try:
            llm_out = _parse_tailor_output(response)
        except (ValidationError, ValueError) as exc:
            logger.warning("Gemini CV tailoring structured output failed validation: %s", exc)
            raise AppException(
                status_code=502,
                code="CV_TAILOR_PARSE_FAILED",
                message="Could not parse structured CV tailoring suggestions from AI model.",
            ) from exc

        verified = verify_grounding(
            llm_out.rewritten_bullets,
            profile=profile,
            missing_skills=missing_skills,
            match_id=canonical_id,
            job_context=job_context,
        )
        verified_projects = verify_project_recommendations(
            llm_out.project_recommendations,
            job_context=job_context,
            missing_skills=missing_skills,
        )
        result = TailorCvResponseData(
            match_id=parsed_uuid,
            company_name=company_name,
            job_title=job_title,
            rewritten_bullets=verified,
            project_recommendations=verified_projects,
        )
        self._cache.set(cache_key, result.model_dump(mode="json"))
        return result
