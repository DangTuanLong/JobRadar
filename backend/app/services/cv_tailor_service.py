"""Service and deterministic anti-hallucination verifier for Grounded CV Tailoring."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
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
    contains_skill_term,
    normalize_whitespace_lower,
    resolve_tailor_language,
)
from app.schemas.cv_tailor import (
    MAX_PROJECT_RECOMMENDATIONS,
    MAX_REWRITTEN_BULLETS,
    MIN_EVIDENCE_EXCERPT_CHARS,
    GroundedBulletRewrite,
    LLMBulletRewriteItem,
    LLMTailorCvOutput,
    TailorCvRequest,
    TailorCvResponseData,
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
CORE_TOKEN_OVERLAP_THRESHOLD = 0.80
MIN_OVERLAP_TOKENS = 3
MATCH_NOT_FOUND_MESSAGE = "Match result not found."

_CORE_TOKEN_RE = re.compile(r"[\w.+#-]+", flags=re.UNICODE)
_QUOTE_STRIP_CHARS = " \t\r\n\"'«»“”‘’…"

cv_tailor_cache = TTLCache(maxsize=CV_TAILOR_CACHE_MAXSIZE, ttl_seconds=CV_TAILOR_CACHE_TTL_SECONDS)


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
    return f"cv_tailor:{match_id.strip().lower()}:{updated}:{language.strip().lower()}"


def _extract_core_tokens(text: str) -> list[str]:
    return [t for r in _CORE_TOKEN_RE.findall(text.lower()) if len(t := r.strip(".-_")) >= 2]


def is_excerpt_grounded(excerpt: str, corpus_norm: str) -> bool:
    """Verify excerpt (>=15 chars) via normalized substring or >=80% core token overlap."""
    clean_excerpt = excerpt.strip(_QUOTE_STRIP_CHARS)
    if len(clean_excerpt) < MIN_EVIDENCE_EXCERPT_CHARS or not corpus_norm:
        return False
    if normalize_whitespace_lower(clean_excerpt) in corpus_norm:
        return True
    excerpt_tokens = _extract_core_tokens(clean_excerpt)
    if len(excerpt_tokens) < MIN_OVERLAP_TOKENS:
        return False
    corpus_set = set(_extract_core_tokens(corpus_norm))
    return (sum(t in corpus_set for t in excerpt_tokens) / len(excerpt_tokens)) >= (
        CORE_TOKEN_OVERLAP_THRESHOLD
    )


def _clean_keywords(keywords: Sequence[str], unverified_lower: set[str]) -> list[str]:
    cleaned, seen = [], set()
    for kw in keywords:
        text = kw.strip()
        if text and text.lower() not in seen and text.lower() not in unverified_lower:
            seen.add(text.lower())
            cleaned.append(text)
    return cleaned


def verify_grounding(
    raw_bullets: Sequence[LLMBulletRewriteItem],
    *,
    profile: Mapping[str, Any],
    missing_skills: Sequence[str],
    match_id: str = "",
) -> list[GroundedBulletRewrite]:
    """Deterministically filter out fabricated excerpts or injected unverified skills."""
    _, gh_norm, full_norm = build_candidate_corpora(profile)
    unverified = compute_unverified_missing_skills(missing_skills, full_norm)
    unverified_lower = {s.lower() for s in unverified}

    verified_bullets: list[GroundedBulletRewrite] = []
    for item in raw_bullets:
        rewritten_norm = normalize_whitespace_lower(item.rewritten_text)
        kw_norm = normalize_whitespace_lower(" ".join(item.highlighted_keywords))
        injected = next(
            (
                sk
                for sk in unverified
                if contains_skill_term(rewritten_norm, sk) or contains_skill_term(kw_norm, sk)
            ),
            None,
        )
        if injected is not None:
            logger.warning(
                "Dropped hallucinated CV bullet for match_id=%s: injected unverified skill='%s'.",
                match_id,
                injected,
            )
            continue

        clean_excerpt = item.evidence_excerpt.strip(_QUOTE_STRIP_CHARS)
        if not is_excerpt_grounded(clean_excerpt, full_norm):
            logger.warning(
                "Dropped ungrounded CV bullet for match_id=%s: unverifiable evidence_excerpt.",
                match_id,
            )
            continue

        source = (
            "cv"
            if item.evidence_source == "github_repo" and not gh_norm
            else item.evidence_source
        )
        verified_bullets.append(
            GroundedBulletRewrite(
                section=item.section,
                original_text=item.original_text.strip(),
                rewritten_text=item.rewritten_text.strip(),
                highlighted_keywords=_clean_keywords(item.highlighted_keywords, unverified_lower),
                evidence_source=source,
                evidence_ref=item.evidence_ref.strip(),
                evidence_excerpt=clean_excerpt,
                grounding_verified=True,
            )
        )
        if len(verified_bullets) >= MAX_REWRITTEN_BULLETS:
            break
    return verified_bullets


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
        missing_skills = [str(s) for s in (match_row.get("missing_skills") or [])]
        _, _, full_norm = build_candidate_corpora(profile)
        prompt = build_cv_tailor_user_prompt(
            profile=profile,
            company_name=company_name,
            job_title=job_title,
            job_level=str(posting.get("level") or ""),
            required_skills=[str(s) for s in (posting.get("required_skills") or [])],
            nice_to_have_skills=[str(s) for s in (posting.get("nice_to_have_skills") or [])],
            job_description=str(posting.get("description") or ""),
            matched_skills=[str(s) for s in (match_row.get("matched_skills") or [])],
            missing_skills=missing_skills,
            unverified_missing_skills=compute_unverified_missing_skills(missing_skills, full_norm),
            focus_skills=req.focus_skills,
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
        )
        result = TailorCvResponseData(
            match_id=parsed_uuid,
            company_name=company_name,
            job_title=job_title,
            rewritten_bullets=verified,
            project_recommendations=list(llm_out.project_recommendations)[
                :MAX_PROJECT_RECOMMENDATIONS
            ],
        )
        self._cache.set(cache_key, result.model_dump(mode="json"))
        return result
