"""Deterministic skill provenance extraction, deduplication, and rationale grounding."""

from __future__ import annotations

import re
from collections.abc import Sequence

from app.core.constants import SKILL_LEVEL_RANK
from app.schemas.profile import SkillCategory, SkillEvidenceItem, SkillItem
from app.services.enrichment.github_client import GitHubEnrichmentData
from app.services.explainability.evidence_inventory import normalize_text, truncate_text
from app.services.explainability.specificity_verifier import audit_claim_specificity

MAX_EVIDENCE_ITEMS_PER_SKILL = 4
PROOF_EXCERPT_MAX_CHARS = 220
SNIPPET_MAX_CHARS = 115
MANUAL_SKILL_SOURCE_LABEL = "Người dùng tự khai báo trên hồ sơ"
CV_FALLBACK_SOURCE_LABEL = "CV: Mục Kỹ năng"
PORTFOLIO_SOURCE_LABEL = "Portfolio"

CANONICAL_SKILLS: dict[str, tuple[str, SkillCategory]] = {
    "python": ("Python", "language"), "py": ("Python", "language"),
    "kotlin": ("Kotlin", "language"), "java": ("Java", "language"),
    "javascript": ("JavaScript", "language"), "js": ("JavaScript", "language"),
    "typescript": ("TypeScript", "language"), "ts": ("TypeScript", "language"),
    "dart": ("Dart", "language"), "go": ("Go", "language"), "golang": ("Go", "language"),
    "rust": ("Rust", "language"), "c++": ("C++", "language"), "cpp": ("C++", "language"),
    "c#": ("C#", "language"), "csharp": ("C#", "language"), "swift": ("Swift", "language"),
    "sql": ("SQL", "database"), "mysql": ("MySQL", "database"),
    "fastapi": ("FastAPI", "framework"), "django": ("Django", "framework"),
    "flask": ("Flask", "framework"), "spring boot": ("Spring Boot", "framework"),
    "springboot": ("Spring Boot", "framework"), "hilt": ("Hilt", "framework"),
    "jetpack compose": ("Jetpack Compose", "framework"),
    "compose": ("Jetpack Compose", "framework"), "coroutines": ("Coroutines", "framework"),
    "retrofit": ("Retrofit", "framework"), "graphql": ("GraphQL", "framework"),
    "android": ("Android", "framework"), "flutter": ("Flutter", "framework"),
    "react": ("React", "framework"), "reactjs": ("React", "framework"),
    "next.js": ("Next.js", "framework"), "nextjs": ("Next.js", "framework"),
    "node.js": ("Node.js", "framework"), "nodejs": ("Node.js", "framework"),
    "postgresql": ("PostgreSQL", "database"), "postgres": ("PostgreSQL", "database"),
    "supabase": ("Supabase", "database"), "mongodb": ("MongoDB", "database"),
    "redis": ("Redis", "database"), "room database": ("Room", "database"),
    "docker": ("Docker", "cloud_devops"), "kubernetes": ("Kubernetes", "cloud_devops"),
    "k8s": ("Kubernetes", "cloud_devops"), "terraform": ("Terraform", "cloud_devops"),
    "github actions": ("GitHub Actions", "cloud_devops"), "langchain": ("LangChain", "ai_ml"),
    "langgraph": ("LangGraph", "ai_ml"), "pytorch": ("PyTorch", "ai_ml"),
    "tensorflow": ("TensorFlow", "ai_ml"), "tf": ("TensorFlow", "ai_ml"),
    "tailwind css": ("Tailwind CSS", "framework"), "tailwindcss": ("Tailwind CSS", "framework"),
    "git": ("Git", "tool"), "mvvm": ("MVVM", "other"),
}  # fmt: skip

_CANONICAL_DISPLAY_KEYS = frozenset(d.lower() for d, _ in CANONICAL_SKILLS.values())
_GENERIC_LABELS = frozenset(
    {CV_FALLBACK_SOURCE_LABEL.casefold(), MANUAL_SKILL_SOURCE_LABEL.casefold()}
)
_MARKDOWN_NOISE_RE = re.compile(r"[#*`]+")


def canonicalize_skill_key(name: str) -> str:
    """Normalize skill names and resolve common developer aliases."""
    token = " ".join(name.strip().lower().replace("_", " ").replace("-", " ").split())
    if token in CANONICAL_SKILLS:
        return CANONICAL_SKILLS[token][0].lower()
    compact = token.replace(" ", "")
    return CANONICAL_SKILLS[compact][0].lower() if compact in CANONICAL_SKILLS else token


def clean_markdown(text: str | None) -> str:
    return normalize_text(_MARKDOWN_NOISE_RE.sub(" ", text)) if text else ""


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
    aliases = [a for a, (d, _) in CANONICAL_SKILLS.items() if d.lower() == canonical and len(a) > 2]
    if len(raw := normalize_text(skill_name).lower()) >= 3 and raw not in aliases:
        aliases.append(raw)
    return aliases


def _evidence_rank(item: SkillEvidenceItem, idx: int) -> tuple[int, int, int]:
    is_generic = item.source_label.casefold() in _GENERIC_LABELS
    if item.source_type == "github" and item.source_url:
        tier = 4
    elif item.source_type in {"cv", "linkedin_pdf"} and not is_generic:
        tier = 3
    elif item.source_type in {"github", "portfolio"}:
        tier = 2
    else:
        tier = 0 if is_generic else 1
    return (tier, 1 if item.source_url else 0, -idx)


def deduplicate_evidence_items(
    items: Sequence[SkillEvidenceItem],
    *,
    max_items: int = MAX_EVIDENCE_ITEMS_PER_SKILL,
) -> list[SkillEvidenceItem]:
    """Deduplicate by (source_type, lower label), preferring URLs and richer excerpts."""
    deduped: list[SkillEvidenceItem] = []
    pos_by_key: dict[tuple[str, str], int] = {}
    for item in items:
        key = (item.source_type, " ".join(item.source_label.lower().split()))
        if key not in pos_by_key:
            pos_by_key[key] = len(deduped)
            deduped.append(item)
            continue
        idx = pos_by_key[key]
        cur = deduped[idx]
        if (1 if item.source_url else 0, len(item.proof_excerpt)) > (
            1 if cur.source_url else 0, len(cur.proof_excerpt),
        ):  # fmt: skip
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
    for alias, (display_name, category) in CANONICAL_SKILLS.items():
        canonical = display_name.lower()
        if len(alias) > 2 and canonical not in hits and (m := find_term_match(clean_text, alias)):
            hits[canonical] = (display_name, category, extract_snippet(clean_text, *m.span()))
    for raw_name in extra_skill_names:
        clean_name = normalize_text(raw_name)
        canonical = canonicalize_skill_key(clean_name)
        if len(clean_name) >= 3 and canonical not in hits and (
            m := find_term_match(clean_text, clean_name)
        ):
            hits[canonical] = (clean_name, "other", extract_snippet(clean_text, *m.span()))
    return hits


def _gh_item(label: str, url: str | None, excerpt: str) -> SkillEvidenceItem:
    return SkillEvidenceItem(
        source_type="github",
        source_label=label,
        source_url=url,
        proof_excerpt=truncate_text(excerpt, PROOF_EXCERPT_MAX_CHARS),
    )


def _add_scan_hits(
    text: str | None, extra: Sequence[str], disc: dict[str, tuple[str, SkillCategory]],
    parts: dict[str, list[str]], fmt: str, skip: frozenset[str] = frozenset(),
) -> frozenset[str]:  # fmt: skip
    hits = _scan_text_for_skills(clean_markdown(text), extra)
    for key, (display, category, snip) in hits.items():
        if key in _CANONICAL_DISPLAY_KEYS:
            disc.setdefault(key, (display, category))
        if key not in skip:
            parts.setdefault(key, []).append(fmt.format(snip=snip))
    return frozenset(hits)


def extract_github_provenance(
    github_data: GitHubEnrichmentData, extra_skill_names: Sequence[str] = ()
) -> tuple[dict[str, list[SkillEvidenceItem]], list[tuple[str, SkillCategory]]]:
    """Collect per-skill GitHub evidence items and newly discovered canonical skills."""
    ev_map: dict[str, list[SkillEvidenceItem]] = {}
    disc: dict[str, tuple[str, SkillCategory]] = {}
    gh_user = github_data.username
    if not github_data.repos:
        label = f"GitHub: @{gh_user}" if gh_user else "GitHub"
        url = f"https://github.com/{gh_user}" if gh_user else None
        for lang in github_data.top_languages:
            key = canonicalize_skill_key(lang)
            disc.setdefault(key, CANONICAL_SKILLS.get(key, (lang.strip(), "language")))
            ev_map.setdefault(key, []).append(
                _gh_item(label, url, f"Ngôn ngữ chính trên GitHub ({lang.strip()}).")
            )
        for topic in github_data.topics:
            if (key := canonicalize_skill_key(topic)) in CANONICAL_SKILLS:
                disc.setdefault(key, CANONICAL_SKILLS[key])
                ev_map.setdefault(key, []).append(
                    _gh_item(label, url, f"Topic '{topic.strip()}' trên GitHub.")
                )
        corpus = clean_markdown("\n".join([*github_data.highlights, *github_data.readme_excerpts]))
        for key, (display, cat, snip) in _scan_text_for_skills(corpus, extra_skill_names).items():
            if key in _CANONICAL_DISPLAY_KEYS:
                disc.setdefault(key, (display, cat))
            ev_map.setdefault(key, []).append(_gh_item(label, url, f"GitHub README: '{snip}'"))
        return ev_map, list(disc.values())

    for repo in github_data.repos:
        url = repo.html_url or (f"https://github.com/{gh_user}/{repo.name}" if gh_user else None)
        parts: dict[str, list[str]] = {}
        if repo.language:
            key = canonicalize_skill_key(repo.language)
            disc.setdefault(key, CANONICAL_SKILLS.get(key, (repo.language, "language")))
            parts.setdefault(key, []).append(f"Ngôn ngữ chính của repo {repo.name} ({repo.stars}★)")
        for topic in repo.topics:
            if (key := canonicalize_skill_key(topic)) in CANONICAL_SKILLS:
                disc.setdefault(key, CANONICAL_SKILLS[key])
            parts.setdefault(key, []).append(
                f"Gắn topic '{topic}' trên repo {repo.name} ({repo.stars}★)"
            )
        seen = _add_scan_hits(
            repo.readme_excerpt, extra_skill_names, disc, parts,
            f"Triển khai trong README repo {repo.name}: '{{snip}}'",
        )  # fmt: skip
        _add_scan_hits(
            repo.description, extra_skill_names, disc, parts,
            f"Mô tả repo {repo.name} ({repo.stars}★): '{{snip}}'", skip=seen,
        )  # fmt: skip
        for key, repo_parts in parts.items():
            item = _gh_item(f"GitHub: {repo.name}", url, "; ".join(repo_parts))
            ev_map.setdefault(key, []).append(item)
    return ev_map, list(disc.values())


def ensure_specific_level_rationale(
    skill: SkillItem,
    evidence_items: Sequence[SkillEvidenceItem],
    known_tech_terms: frozenset[str] = frozenset(),
) -> str | None:
    """Keep concrete rationale; enrich empty or vague rationale using real evidence."""
    rationale = normalize_text(skill.level_rationale)
    audit = audit_claim_specificity(rationale, known_tech_terms) if rationale else None
    own_names = {skill.name.lower(), canonicalize_skill_key(skill.name)}
    only_self = bool(audit and set(audit.tech_terms_found) <= own_names)
    extra = bool(
        audit and (audit.has_quantitative_signal or audit.has_entity_reference or not only_self)
    )
    if audit and audit.is_specific and (not audit.vague_phrases or extra):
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
            list(fixed_sources)
            if fixed_sources is not None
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
            if skill.level_rationale:
                cur.level_rationale = skill.level_rationale
        elif not cur.level_rationale and skill.level_rationale:
            cur.level_rationale = skill.level_rationale
        if cur.category == "other" and skill.category != "other":
            cur.category = skill.category
        for src in (() if fixed_sources is not None else sources):
            if src not in cur.verified_by:
                cur.verified_by.append(src)
        cur.evidence_items = deduplicate_evidence_items(
            [*cur.evidence_items, *skill.evidence_items]
        )
    return merged
