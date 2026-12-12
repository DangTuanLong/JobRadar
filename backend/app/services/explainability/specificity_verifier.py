"""Deterministic Specificity & Citation Verifier (zero network, zero LLM calls).

Detects vague filler rationales, verifies/remaps cited sources against the Evidence Inventory,
and enriches vague rationales with real evidence excerpts without any extra LLM round-trip.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

from app.core.logging import get_logger
from app.services.explainability.evidence_inventory import (
    EvidenceAnchor,
    EvidenceInventory,
    EvidenceSide,
    extract_keyword_tokens,
    normalize_text,
    truncate_text,
)

logger = get_logger(__name__)

MIN_SPECIFIC_CLAIM_CHARS = 25
MIN_SPECIFIC_CLAIM_WORDS = 4
ANCHOR_REMAP_MIN_OVERLAP = 0.70
ANCHOR_REMAP_MIN_SHARED_TOKENS = 2
EVIDENCE_APPEND_MAX_CHARS = 180

REASON_OK = "OK"
REASON_EMPTY = "EMPTY"
REASON_TOO_SHORT = "TOO_SHORT_NO_EVIDENCE"
REASON_VAGUE = "VAGUE_FILLER_NO_EVIDENCE"

_VAGUE_FILLER_PHRASES: tuple[str, ...] = (
    "rất tốt", "khá tốt", "khá ổn", "tương đối tốt", "tương đối ổn", "phù hợp cao",
    "rất phù hợp", "khá phù hợp", "ấn tượng", "có kinh nghiệm", "giao tiếp tốt",
    "giao tiếp ổn", "nắm vững kiến thức", "nắm chắc kiến thức", "kỹ năng tốt", "năng lực tốt",
    "đáp ứng tốt", "hiểu biết tốt", "tiềm năng",
    "very good", "good fit", "strong fit", "great fit", "excellent", "impressive",
    "solid understanding", "strong background", "well-suited", "highly suitable",
    "good communication", "has experience", "strong candidate", "great match",
)  # fmt: skip


def _phrase_regex(phrase: str) -> re.Pattern[str]:
    normalized = unicodedata.normalize("NFC", phrase)
    return re.compile(rf"(?<!\w){re.escape(normalized)}(?!\w)", re.IGNORECASE)


_VAGUE_FILLER_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (p, _phrase_regex(p)) for p in _VAGUE_FILLER_PHRASES
)

_BUILTIN_TECH_TERMS: frozenset[str] = frozenset(
    {
        "kotlin", "java", "python", "android", "jetpack compose", "compose", "coroutines",
        "flow", "room", "hilt", "retrofit", "mvvm", "mvi", "clean architecture", "rest", "api",
        "graphql", "sql", "postgresql", "mysql", "redis", "docker", "kubernetes", "ci/cd", "git",
        "firebase", "react", "spring boot", "fastapi", "unit test", "caching", "cache", "index",
        "transaction", "pagination", "phân trang", "bất đồng bộ", "async", "concurrency",
        "dependency injection", "migration", "websocket", "authentication", "xác thực",
        "offline-first", "kiến trúc", "architecture", "cơ chế", "lifecycle", "recomposition",
        "memory leak",
    }
)  # fmt: skip

_ANCHOR_REF_RE = re.compile(
    r"\b(?:CV-EXP-\d+|CV-SUM|GH-REPO-\d+|PF-\d+|LI-\d+|JD-REQ|JD-NICE|JD-DESC|COMP-STACK"
    r"|WEB-\d+|TURN-\d+)\b",
    re.IGNORECASE,
)
_TURN_REF_RE = re.compile(r"(?:lượt|turn)\s*#?\s*\d+", re.IGNORECASE)
_CAMEL_ENTITY_RE = re.compile(r"\b[A-Z][a-z0-9]+[A-Z]\w*\b")
_QUANT_RE = re.compile(r"\d")

_SOURCE_WORD_TOKENS = frozenset(
    {
        "cv", "github", "gh", "repo", "repository", "portfolio", "linkedin", "pdf", "jd", "web",
        "tech", "stack", "yêu", "cầu", "bắt", "buộc", "mô", "tả", "dự", "án", "project",
        "nguồn", "source",
    }
)  # fmt: skip

AnchorResolutionMethod = Literal[
    "exact_id", "exact_url", "exact_label", "keyword_remap", "unverified"
]


@lru_cache(maxsize=1024)
def _term_pattern(term: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w){re.escape(term)}(?!\w)", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class SpecificityAuditResult:
    """Outcome of auditing one rationale sentence for concrete technical content."""

    is_specific: bool
    is_too_short: bool
    vague_phrases: tuple[str, ...]
    tech_terms_found: tuple[str, ...]
    has_quantitative_signal: bool
    has_entity_reference: bool
    reason: str


def audit_claim_specificity(
    text: str,
    known_tech_terms: AbstractSet[str],
    *,
    known_entities: Iterable[str] = (),
) -> SpecificityAuditResult:
    """Flag claims that are too short or vague-filler without any concrete technical content."""
    clean = normalize_text(text)
    if not clean:
        return SpecificityAuditResult(False, True, (), (), False, False, REASON_EMPTY)

    too_short = (
        len(clean) < MIN_SPECIFIC_CLAIM_CHARS or len(clean.split()) < MIN_SPECIFIC_CLAIM_WORDS
    )
    vague = tuple(p for p, pattern in _VAGUE_FILLER_PATTERNS if pattern.search(clean))
    vocabulary = {unicodedata.normalize("NFC", t).lower() for t in known_tech_terms if t}
    vocabulary |= _BUILTIN_TECH_TERMS
    tech = tuple(sorted(t for t in vocabulary if t and _term_pattern(t).search(clean)))
    quantitative = bool(_QUANT_RE.search(clean))
    entity = bool(
        _ANCHOR_REF_RE.search(clean)
        or _TURN_REF_RE.search(clean)
        or _CAMEL_ENTITY_RE.search(clean)
        or any(
            name_clean and name_clean.casefold() in clean.casefold()
            for name_clean in (normalize_text(n) for n in known_entities)
        )
    )
    is_specific = bool(tech or quantitative or entity) or not (too_short or vague)
    if is_specific:
        reason = REASON_OK
    else:
        reason = REASON_TOO_SHORT if too_short else REASON_VAGUE
    return SpecificityAuditResult(
        is_specific, too_short, vague, tech, quantitative, entity, reason
    )


@dataclass(frozen=True, slots=True)
class AnchorResolution:
    """Result of verifying one LLM-provided source citation against the inventory."""

    verified: bool
    anchor: EvidenceAnchor | None
    method: AnchorResolutionMethod
    overlap: float
    remapped: bool
    source_label: str | None
    source_url: str | None
    source_type: str | None


def _verified(
    anchor: EvidenceAnchor,
    method: AnchorResolutionMethod,
    overlap: float,
    cited_label: str | None,
    cited_url: str | None,
) -> AnchorResolution:
    label_changed = normalize_text(cited_label) != anchor.source_label
    url_changed = bool(cited_url) and (cited_url or "").strip().rstrip("/").lower() != (
        (anchor.source_url or "").rstrip("/").lower()
    )
    remapped = method == "keyword_remap" or label_changed or url_changed
    return AnchorResolution(
        True, anchor, method, overlap, remapped,
        anchor.source_label, anchor.source_url, anchor.source_type,
    )  # fmt: skip


def resolve_and_verify_anchor(
    inventory: EvidenceInventory,
    *,
    cited_anchor_id: str | None = None,
    cited_label: str | None = None,
    cited_url: str | None = None,
    cited_excerpt: str = "",
    expected_side: EvidenceSide | None = None,
    min_overlap: float = ANCHOR_REMAP_MIN_OVERLAP,
) -> AnchorResolution:
    """Verify a cited source; remap drifted citations by keyword overlap or mark unverified."""

    def side_ok(anchor: EvidenceAnchor | None) -> bool:
        return anchor is not None and (expected_side is None or anchor.side == expected_side)

    exact: tuple[tuple[AnchorResolutionMethod, EvidenceAnchor | None], ...] = (
        ("exact_id", inventory.get(cited_anchor_id)),
        ("exact_url", inventory.find_by_url(cited_url)),
        ("exact_label", inventory.find_by_label(cited_label)),
    )
    for method, anchor in exact:
        if anchor is not None and side_ok(anchor):
            return _verified(anchor, method, 1.0, cited_label, cited_url)

    query = extract_keyword_tokens(f"{cited_label or ''} {cited_excerpt}") - _SOURCE_WORD_TOKENS
    best: EvidenceAnchor | None = None
    best_key = (0.0, 0)
    if query:
        for anchor in inventory.anchors:
            if not side_ok(anchor):
                continue
            shared = len(query & anchor.tokens)
            key = (shared / len(query), shared)
            if key > best_key:
                best, best_key = anchor, key
    best_overlap, best_shared = best_key
    if best is not None and best_overlap >= min_overlap and best_shared >= (
        ANCHOR_REMAP_MIN_SHARED_TOKENS
    ):
        logger.info("Citation remapped via keyword overlap to anchor %s.", best.anchor_id)
        return _verified(best, "keyword_remap", round(best_overlap, 4), cited_label, cited_url)

    logger.info("Citation could not be verified (best overlap %.2f).", best_overlap)
    return AnchorResolution(
        False, None, "unverified", round(best_overlap, 4), False,
        normalize_text(cited_label) or None, None, None,
    )  # fmt: skip


@dataclass(frozen=True, slots=True)
class RationaleEnrichment:
    """Rationale text after optional evidence enrichment plus before/after audits."""

    text: str
    enriched: bool
    original_audit: SpecificityAuditResult
    final_audit: SpecificityAuditResult


def enrich_vague_rationale(
    rationale: str,
    evidence: AnchorResolution | EvidenceAnchor | None,
    *,
    known_tech_terms: AbstractSet[str],
    language: Literal["vi", "en"] = "vi",
    max_excerpt_chars: int = EVIDENCE_APPEND_MAX_CHARS,
) -> RationaleEnrichment:
    """Append a real anchor excerpt to a vague rationale (no additional LLM call)."""
    original = audit_claim_specificity(rationale, known_tech_terms)
    unchanged = RationaleEnrichment(rationale, False, original, original)
    if original.is_specific:
        return unchanged

    anchor = evidence.anchor if isinstance(evidence, AnchorResolution) else evidence
    if isinstance(evidence, AnchorResolution) and not evidence.verified:
        return unchanged
    if anchor is None or not anchor.excerpt:
        return unchanged

    excerpt = truncate_text(anchor.excerpt, max_excerpt_chars)
    if excerpt.casefold().rstrip("…") in normalize_text(rationale).casefold():
        return unchanged

    prefix = "Dẫn chứng" if language == "vi" else "Evidence"
    proof = f"{prefix} ({anchor.source_label}): {excerpt}"
    base = rationale.strip().rstrip(" .")
    text = f"{base}. {proof}" if base else proof
    final = audit_claim_specificity(text, known_tech_terms)
    return RationaleEnrichment(text, True, original, final)
