"""Sparse query builder and retrieval mode normalization for Hybrid Search RRF."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from app.core.config import settings
from app.core.constants import (
    MATCH_ALLOWED_RETRIEVAL_MODES,
    MATCH_HYBRID_MAX_QUERY_TERMS,
    MATCH_RETRIEVAL_MODE_HYBRID,
)
from app.core.logging import get_logger

logger = get_logger(__name__)

_HYBRID_NOISE_WORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "by",
        "cac",
        "cho",
        "cua",
        "developer",
        "engineer",
        "for",
        "from",
        "in",
        "is",
        "la",
        "mot",
        "nhung",
        "of",
        "on",
        "or",
        "tai",
        "the",
        "to",
        "trong",
        "using",
        "va",
        "voi",
        "with",
    }
)
_QUERY_CLEAN_RE = re.compile(r"[^\w.\-\s]", flags=re.UNICODE)
_SHORT_SKILL_TOKENS = frozenset({"c", "r"})


def normalize_retrieval_mode(mode: str | None = None) -> str:
    """Resolve and validate the active retrieval mode ('hybrid' or 'dense')."""
    raw = settings.MATCH_RETRIEVAL_MODE if mode is None else mode
    normalized = str(raw or "").strip().lower()
    if normalized in MATCH_ALLOWED_RETRIEVAL_MODES:
        return normalized
    logger.warning(
        "Unsupported MATCH_RETRIEVAL_MODE=%r; defaulting to '%s'.",
        raw,
        MATCH_RETRIEVAL_MODE_HYBRID,
    )
    return MATCH_RETRIEVAL_MODE_HYBRID


def _extract_tokens(text: str, *, allow_short_skills: bool = False) -> list[str]:
    cleaned = _QUERY_CLEAN_RE.sub(" ", text)
    tokens: list[str] = []
    for raw_token in cleaned.split():
        token = raw_token.strip(".-_")
        if not token:
            continue
        lowered = token.lower()
        if lowered in _HYBRID_NOISE_WORDS:
            continue
        if len(token) >= 2 or (allow_short_skills and lowered in _SHORT_SKILL_TOKENS):
            tokens.append(token)
    return tokens


def _read_attr_or_key(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(key, default)
    return getattr(obj, key, default)


def build_hybrid_query_text(
    profile: Mapping[str, Any] | Any,
    *,
    max_terms: int = MATCH_HYBRID_MAX_QUERY_TERMS,
) -> str:
    """Build a clean sparse FTS/Trigram query prioritizing GitHub-verified skills and headline."""
    if not profile or max_terms <= 0:
        return ""

    raw_skills = _read_attr_or_key(profile, "skills", []) or []
    github_tokens: list[str] = []
    cv_tokens: list[str] = []

    for item in raw_skills:
        name = str(_read_attr_or_key(item, "name", "") or "").strip()
        if not name:
            continue
        verified_raw = _read_attr_or_key(item, "verified_by", []) or []
        verified_set = {str(v).strip().lower() for v in verified_raw if v is not None}
        tokens = _extract_tokens(name, allow_short_skills=True)
        if "github" in verified_set:
            github_tokens.extend(tokens)
        else:
            cv_tokens.extend(tokens)

    headline = str(_read_attr_or_key(profile, "headline", "") or "").strip()
    headline_tokens = _extract_tokens(headline, allow_short_skills=False)

    selected: list[str] = []
    seen: set[str] = set()

    def _append_tokens(candidates: list[str], limit: int) -> None:
        for token in candidates:
            if len(selected) >= limit:
                break
            key = token.lower()
            if key not in seen:
                seen.add(key)
                selected.append(token)

    headline_reserve = min(4, max_terms) if headline_tokens else 0
    _append_tokens(github_tokens, max(0, max_terms - headline_reserve))
    _append_tokens(headline_tokens[:headline_reserve], max_terms)
    _append_tokens(cv_tokens, max_terms)
    _append_tokens(headline_tokens, max_terms)
    return " ".join(selected)
