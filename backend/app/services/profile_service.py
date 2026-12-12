"""Business logic for retrieving and updating candidate profiles with re-embedding."""

from __future__ import annotations

from typing import Any

from google import genai
from pydantic import ValidationError

from app.core.constants import EMBEDDING_TASK_QUERY
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.db.repositories.profile_repository import ProfileRepository
from app.schemas.profile import (
    CandidateProfileResponse,
    CandidateProfileUpdate,
    SkillEvidenceItem,
    SkillItem,
)
from app.services.embedding_service import build_profile_embedding_text, generate_embedding
from app.services.enrichment.skill_provenance import (
    MANUAL_SKILL_SOURCE_LABEL,
    deduplicate_evidence_items,
    merge_skill_items,
)

logger = get_logger(__name__)

PROFILE_NOT_FOUND_MESSAGE = "Chưa tìm thấy hồ sơ năng lực. Vui lòng tải lên CV trước."
_EMBEDDING_TRIGGER_FIELDS = frozenset(
    {
        "headline",
        "years_of_experience",
        "skills",
        "experiences",
        "profile_summary",
    }
)


def _parse_existing_skills(raw_skills: list[Any] | None) -> dict[str, SkillItem]:
    parsed: dict[str, SkillItem] = {}
    for raw in raw_skills or []:
        if not isinstance(raw, (dict, SkillItem)):
            continue
        try:
            item = raw if isinstance(raw, SkillItem) else SkillItem.model_validate(raw)
        except ValidationError:
            continue
        parsed[item.name.strip().lower()] = item
    return parsed


def _deduplicate_profile_skills(
    skills: list[SkillItem],
    *,
    existing_skills: list[Any] | None = None,
) -> list[dict[str, Any]]:
    """Deduplicate edited skills, preserve existing provenance, and tag manual skills."""
    existing_by_key = _parse_existing_skills(existing_skills)
    merged = merge_skill_items(skills)
    for key, item in merged.items():
        if key in existing_by_key:
            prev = existing_by_key[key]
            item.evidence_items = deduplicate_evidence_items(
                [*prev.evidence_items, *item.evidence_items]
            )
            if item.level_rationale is None:
                item.level_rationale = prev.level_rationale
            continue
        if not item.evidence_items:
            item.evidence_items = [
                SkillEvidenceItem(
                    source_type="cv",
                    source_label=MANUAL_SKILL_SOURCE_LABEL,
                    proof_excerpt=(
                        f"Kỹ năng {item.name} được người dùng tự khai báo trên hồ sơ "
                        f"(mức {item.level})."
                    ),
                )
            ]
        if not item.verified_by:
            item.verified_by = ["cv"]
    return [item.model_dump() for item in merged.values()]


class ProfileService:
    """Handles candidate profile retrieval, normalization, and embedding refresh."""

    def __init__(
        self,
        *,
        profile_repo: ProfileRepository | None = None,
        gemini_client: genai.Client | None = None,
    ) -> None:
        self._profile_repo = profile_repo if profile_repo is not None else ProfileRepository()
        self._gemini_client = gemini_client

    async def get_my_profile(self, user_id: str) -> CandidateProfileResponse:
        """Fetch the authenticated user's latest candidate profile without raw embedding."""
        profile = await self._profile_repo.get_latest_profile(user_id)
        if profile is None:
            raise AppException(
                status_code=404,
                code="PROFILE_NOT_FOUND",
                message=PROFILE_NOT_FOUND_MESSAGE,
            )
        return CandidateProfileResponse.model_validate(profile)

    async def update_my_profile(
        self,
        user_id: str,
        payload: CandidateProfileUpdate,
    ) -> CandidateProfileResponse:
        """Update the user's latest profile and regenerate embedding on semantic edits."""
        existing = await self._profile_repo.get_latest_profile(user_id)
        if existing is None:
            raise AppException(
                status_code=404,
                code="PROFILE_NOT_FOUND",
                message=PROFILE_NOT_FOUND_MESSAGE,
            )

        update_data: dict[str, Any] = {}
        provided_fields = payload.model_fields_set

        if "full_name" in provided_fields:
            update_data["full_name"] = (
                payload.full_name.strip() if isinstance(payload.full_name, str) else None
            )
        if "headline" in provided_fields:
            update_data["headline"] = (
                payload.headline.strip() if isinstance(payload.headline, str) else None
            )
        if "years_of_experience" in provided_fields and payload.years_of_experience is not None:
            update_data["years_of_experience"] = payload.years_of_experience
        if "skills" in provided_fields and payload.skills is not None:
            raw_existing = existing.get("skills")
            update_data["skills"] = _deduplicate_profile_skills(
                payload.skills,
                existing_skills=raw_existing if isinstance(raw_existing, list) else None,
            )
        if "experiences" in provided_fields and payload.experiences is not None:
            update_data["experiences"] = [exp.model_dump() for exp in payload.experiences]
        if "external_links" in provided_fields and payload.external_links is not None:
            update_data["external_links"] = payload.external_links.model_dump()
        if "profile_summary" in provided_fields:
            update_data["profile_summary"] = (
                payload.profile_summary.strip()
                if isinstance(payload.profile_summary, str)
                else None
            )

        if bool(update_data.keys() & _EMBEDDING_TRIGGER_FIELDS):
            merged_profile = {**existing, **update_data}
            embedding_text = build_profile_embedding_text(merged_profile)
            if embedding_text.strip():
                logger.info("Regenerating 768-dim profile embedding for user_id=%s", user_id)
                update_data["embedding"] = await generate_embedding(
                    embedding_text,
                    task_type=EMBEDDING_TASK_QUERY,
                    client=self._gemini_client,
                )

        profile_id = str(existing["id"])
        updated = await self._profile_repo.update_profile(profile_id, user_id, update_data)
        if updated is None:
            raise AppException(
                status_code=404,
                code="PROFILE_NOT_FOUND",
                message=PROFILE_NOT_FOUND_MESSAGE,
            )
        return CandidateProfileResponse.model_validate(updated)
