"""Deterministic skill provenance extraction, deduplication, and rationale grounding."""

from __future__ import annotations

import re
from collections.abc import Sequence

from app.core.constants import SKILL_LEVEL_RANK
from app.schemas.profile import SkillCategory, SkillEvidenceItem, SkillItem
from app.services.enrichment.github_client import GitHubEnrichmentData
from app.services.enrichment.repo_inspector import strip_readme_noise
from app.services.enrichment.skill_catalog import (
    CANONICAL_SKILLS,
    EXPLICIT_PROSE_PATTERNS,
    PROSE_EXCLUDED_ALIASES,
    scan_manifest_dependencies,
)
from app.services.explainability.evidence_inventory import normalize_text, truncate_text
from app.services.explainability.specificity_verifier import audit_claim_specificity

MAX_EVIDENCE_ITEMS_PER_SKILL = 4
PROOF_EXCERPT_MAX_CHARS = 220
SNIPPET_MAX_CHARS = 115
MANUAL_SKILL_SOURCE_LABEL = "Người dùng tự khai báo trên hồ sơ"
CV_FALLBACK_SOURCE_LABEL = "CV: Mục Kỹ năng"
PORTFOLIO_SOURCE_LABEL = "Portfolio"

_CANONICAL_DISPLAY_KEYS = frozenset(d.lower() for d, _ in CANONICAL_SKILLS.values())
_GENERIC_LABELS = frozenset(
    {CV_FALLBACK_SOURCE_LABEL.casefold(), MANUAL_SKILL_SOURCE_LABEL.casefold()}
)


def canonicalize_skill_key(name: str) -> str:
    """Normalize skill names and resolve common developer aliases."""
    token = " ".join(name.strip().lower().replace("_", " ").replace("-", " ").split())
    if token in CANONICAL_SKILLS:
        return CANONICAL_SKILLS[token][0].lower()
    compact = token.replace(" ", "")
    return CANONICAL_SKILLS[compact][0].lower() if compact in CANONICAL_SKILLS else token


def clean_markdown(text: str | None) -> str:
    return strip_readme_noise(text)


def extract_snippet(
    clean_text: str, start: int, end: int, max_chars: int = SNIPPET_MAX_CHARS
) -> str:
    """Extract a readable window around [start, end] snapped to word boundaries."""
    if len(clean_text) <= max_chars:
        return clean_text
    half = max((max_chars - (end - start)) // 2, 20)
    ws, we = max(0, start - half), min(len(clean_text), max(0, start - half) + max_chars)
    if ws > 0 and (sp := clean_text.find(" ", ws, start)) != -1:
        ws = sp + 1
    if we < len(clean_text) and (sp := clean_text.rfind(" ", end, we)) > ws + 15:
        we = sp
    prefix, suffix = ("…" if ws > 0 else ""), ("…" if we < len(clean_text) else "")
    return truncate_text(f"{prefix}{clean_text[ws:we].strip()}{suffix}", max_chars)


def find_term_match(clean_text: str, term: str) -> re.Match[str] | None:
    return re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", clean_text, re.IGNORECASE)


def aliases_for_skill(skill_name: str) -> list[str]:
    """Return canonical aliases and raw lowercase name for boundary matching."""
    canonical = canonicalize_skill_key(skill_name)
    aliases = [
        a for a, (d, _) in CANONICAL_SKILLS.items()
        if d.lower() == canonical and len(a) > 2 and a not in PROSE_EXCLUDED_ALIASES
    ]
    if len(raw := normalize_text(skill_name).lower()) >= 3 and raw not in aliases:
        aliases.append(raw)
    return aliases


def _evidence_rank(item: SkillEvidenceItem, idx: int) -> tuple[int, int, int]:
    is_generic = item.source_label.casefold() in _GENERIC_LABELS
    src = item.source_type
    tier = (
        4 if src == "github" and item.source_url
        else 3 if src in {"cv", "linkedin_pdf"} and not is_generic
        else 2 if src in {"github", "portfolio"}
        else (0 if is_generic else 1)
    )
    return (tier, int(bool(item.source_url)), -idx)


def deduplicate_evidence_items(
    items: Sequence[SkillEvidenceItem], *, max_items: int = MAX_EVIDENCE_ITEMS_PER_SKILL
) -> list[SkillEvidenceItem]:
    """Deduplicate by (source_type, lower label), preferring URLs and richer excerpts."""
    deduped: list[SkillEvidenceItem] = []
    pos_by_key: dict[tuple[str, str], int] = {}
    for item in items:
        key = (item.source_type, " ".join(item.source_label.lower().split()))
        if key not in pos_by_key:
            pos_by_key[key] = len(deduped)
            deduped.append(item)
        else:
            idx = pos_by_key[key]
            cur = deduped[idx]
            if (bool(item.source_url), len(item.proof_excerpt)) > (
                bool(cur.source_url), len(cur.proof_excerpt)
            ):
                deduped[idx] = item
    if len(deduped) <= max_items:
        return deduped
    ranked = sorted(range(len(deduped)), key=lambda i: _evidence_rank(deduped[i], i), reverse=True)
    keep = set(ranked[:max_items])
    return [item for i, item in enumerate(deduped) if i in keep]


def _scan_text_for_skills(
    clean_text: str, extra_skill_names: Sequence[str]
) -> dict[str, tuple[str, SkillCategory, str]]:
    hits: dict[str, tuple[str, SkillCategory, str]] = {}
    if not clean_text:
        return hits
    for alias, (display, cat) in CANONICAL_SKILLS.items():
        key = display.lower()
        if (
            len(alias) > 2 and alias not in PROSE_EXCLUDED_ALIASES
            and key not in hits and (m := find_term_match(clean_text, alias))
        ):
            hits[key] = (display, cat, extract_snippet(clean_text, *m.span()))
    for skill_key, pattern in EXPLICIT_PROSE_PATTERNS:
        if skill_key in CANONICAL_SKILLS and (m := pattern.search(clean_text)):
            display, cat = CANONICAL_SKILLS[skill_key]
            hits.setdefault(display.lower(), (display, cat, extract_snippet(clean_text, *m.span())))
    for raw_name in extra_skill_names:
        name = normalize_text(raw_name)
        key = canonicalize_skill_key(name)
        if len(name) >= 3 and key not in hits and (m := find_term_match(clean_text, name)):
            hits[key] = (name, "other", extract_snippet(clean_text, *m.span()))
    return hits


def _gh_item(label: str, url: str | None, excerpt: str) -> SkillEvidenceItem:
    return SkillEvidenceItem(
        source_type="github", source_label=label, source_url=url,
        proof_excerpt=truncate_text(excerpt, PROOF_EXCERPT_MAX_CHARS),
    )


def _add_scan_hits(
    text: str | None, extra: Sequence[str], disc: dict[str, tuple[str, SkillCategory]],
    parts: dict[str, list[str]], fmt: str, skip: frozenset[str] = frozenset(),
) -> frozenset[str]:
    hits = _scan_text_for_skills(clean_markdown(text), extra)
    for key, (display, category, snip) in hits.items():
        if key in _CANONICAL_DISPLAY_KEYS:
            disc.setdefault(key, (display, category))
        if key not in skip:
            parts.setdefault(key, []).append(fmt.format(snip=snip))
    return frozenset(hits)


def _apply_deep_repo_signals(
    repo_name: str, stars: int, deep: dict[str, object],
    disc: dict[str, tuple[str, SkillCategory]], parts: dict[str, list[str]],
) -> None:
    """Attach verified skills from repo languages, tree paths, and real manifest files."""
    for lang in deep.get("languages") or []:  # type: ignore[union-attr]
        if isinstance(lang, str) and (clean_lang := lang.strip()):
            key = canonicalize_skill_key(clean_lang)
            disc.setdefault(key, CANONICAL_SKILLS.get(key, (clean_lang, "language")))
            if key not in parts:
                parts.setdefault(key, []).append(f"Ngôn ngữ mã nguồn repo {repo_name} ({stars}★)")
    for signal_key, path in deep.get("path_signals") or []:  # type: ignore[union-attr]
        if signal_key in CANONICAL_SKILLS:
            display, category = CANONICAL_SKILLS[signal_key]
            disc.setdefault(display.lower(), (display, category))
            parts.setdefault(display.lower(), []).append(f"Repo {repo_name} có tệp '{path}'")
    for manifest_path, content in deep.get("manifests") or []:  # type: ignore[union-attr]
        if isinstance(content, str):
            for key, display, category in scan_manifest_dependencies(content):
                disc.setdefault(key, (display, category))
                parts.setdefault(key, []).append(
                    f"Khai báo dependency trong {manifest_path} của repo {repo_name}"
                )


def _extract_profile_level_github_provenance(
    gh: GitHubEnrichmentData, extra_skill_names: Sequence[str]
) -> tuple[dict[str, list[SkillEvidenceItem]], list[tuple[str, SkillCategory]]]:
    ev_map: dict[str, list[SkillEvidenceItem]] = {}
    disc: dict[str, tuple[str, SkillCategory]] = {}
    label = f"GitHub: @{gh.username}" if gh.username else "GitHub"
    url = f"https://github.com/{gh.username}" if gh.username else None
    for lang in gh.top_languages:
        key = canonicalize_skill_key(lang)
        disc.setdefault(key, CANONICAL_SKILLS.get(key, (lang.strip(), "language")))
        ev_map.setdefault(key, []).append(_gh_item(label, url, f"Ngôn ngữ trên GitHub ({lang})."))
    for topic in gh.topics:
        if (key := canonicalize_skill_key(topic)) in CANONICAL_SKILLS:
            disc.setdefault(key, CANONICAL_SKILLS[key])
            ev_map.setdefault(key, []).append(_gh_item(label, url, f"Topic '{topic}' trên GitHub."))
    corpus = clean_markdown("\n".join([*gh.highlights, *gh.readme_excerpts]))
    for key, (display, cat, snip) in _scan_text_for_skills(corpus, extra_skill_names).items():
        if key in _CANONICAL_DISPLAY_KEYS:
            disc.setdefault(key, (display, cat))
        ev_map.setdefault(key, []).append(_gh_item(label, url, f"GitHub README: '{snip}'"))
    return ev_map, list(disc.values())


def extract_github_provenance(
    github_data: GitHubEnrichmentData, extra_skill_names: Sequence[str] = ()
) -> tuple[dict[str, list[SkillEvidenceItem]], list[tuple[str, SkillCategory]]]:
    """Collect per-skill GitHub evidence items and newly discovered canonical skills."""
    if not github_data.repos:
        return _extract_profile_level_github_provenance(github_data, extra_skill_names)
    ev_map: dict[str, list[SkillEvidenceItem]] = {}
    disc: dict[str, tuple[str, SkillCategory]] = {}
    for repo in github_data.repos:
        gh_user = github_data.username
        url = repo.html_url or (f"https://github.com/{gh_user}/{repo.name}" if gh_user else None)
        parts: dict[str, list[str]] = {}
        if repo.language:
            key = canonicalize_skill_key(repo.language)
            disc.setdefault(key, CANONICAL_SKILLS.get(key, (repo.language, "language")))
            parts.setdefault(key, []).append(f"Ngôn ngữ chính của repo {repo.name} ({repo.stars}★)")
        for topic in repo.topics:
            if (key := canonicalize_skill_key(topic)) in CANONICAL_SKILLS:
                disc.setdefault(key, CANONICAL_SKILLS[key])
            parts.setdefault(key, []).append(f"Gắn topic '{topic}' trên repo {repo.name}")
        deep = github_data.repo_deep_signals.get(repo.name) or {}
        full_rm = deep.get("full_readme") if isinstance(deep.get("full_readme"), str) else None
        seen = _add_scan_hits(
            full_rm or repo.readme_excerpt, extra_skill_names, disc, parts,
            f"Triển khai trong README repo {repo.name}: '{{snip}}'",
        )  # fmt: skip
        _add_scan_hits(
            repo.description, extra_skill_names, disc, parts,
            f"Mô tả repo {repo.name} ({repo.stars}★): '{{snip}}'", skip=seen,
        )  # fmt: skip
        if deep:
            _apply_deep_repo_signals(repo.name, repo.stars, deep, disc, parts)
        for key, repo_parts in parts.items():
            item = _gh_item(f"GitHub: {repo.name}", url, "; ".join(repo_parts))
            ev_map.setdefault(key, []).append(item)
    return ev_map, list(disc.values())


def ensure_specific_level_rationale(
    skill: SkillItem, evidence_items: Sequence[SkillEvidenceItem],
    known_tech_terms: frozenset[str] = frozenset(),
) -> str | None:
    """Keep concrete rationale; enrich empty or vague rationale using real evidence."""
    rationale = normalize_text(skill.level_rationale)
    audit = audit_claim_specificity(rationale, known_tech_terms) if rationale else None
    own_names = {skill.name.lower(), canonicalize_skill_key(skill.name)}
    only_self = bool(audit and set(audit.tech_terms_found) <= own_names)
    has_proof = bool(
        audit and (audit.has_quantitative_signal or audit.has_entity_reference or not only_self)
    )
    if audit and audit.is_specific and (not audit.vague_phrases or has_proof):
        return rationale
    if not evidence_items:
        return rationale or None
    top, proof = evidence_items[0], truncate_text(evidence_items[0].proof_excerpt, 150)
    if not rationale:
        return f"Xếp mức {skill.level} cho {skill.name} căn cứ theo {top.source_label}: {proof}"
    return f"{rationale.rstrip(' .')}. Căn cứ ({top.source_label}): {proof}"


def merge_skill_items(
    skills: Sequence[SkillItem], *, fixed_sources: Sequence[str] | None = None
) -> dict[str, SkillItem]:
    """Case-insensitive skill deduplication keeping highest level and merged evidence."""
    merged: dict[str, SkillItem] = {}
    for skill in skills:
        if not (key := skill.name.strip().lower()):
            continue
        sources = (
            list(fixed_sources) if fixed_sources is not None
            else list(dict.fromkeys(s.strip() for s in skill.verified_by if s.strip()))
        )
        if key not in merged:
            merged[key] = SkillItem(
                name=skill.name.strip(), category=skill.category, level=skill.level,
                verified_by=sources, level_rationale=skill.level_rationale,
                evidence_items=deduplicate_evidence_items(skill.evidence_items),
            )
            continue
        cur = merged[key]
        if SKILL_LEVEL_RANK[skill.level] > SKILL_LEVEL_RANK[cur.level]:
            cur.level = skill.level
            cur.level_rationale = skill.level_rationale or cur.level_rationale
        elif not cur.level_rationale and skill.level_rationale:
            cur.level_rationale = skill.level_rationale
        cur.category = skill.category if cur.category == "other" else cur.category
        for src in (() if fixed_sources is not None else sources):
            if src not in cur.verified_by:
                cur.verified_by.append(src)
        ev = [*cur.evidence_items, *skill.evidence_items]
        cur.evidence_items = deduplicate_evidence_items(ev)
    return merged
