"""Deterministic Evidence Inventory with stable anchor IDs (zero network, zero LLM calls)."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from functools import partial
from typing import Any, Literal

EvidenceSide = Literal["candidate", "company"]
SIDE_CANDIDATE: EvidenceSide = "candidate"
SIDE_COMPANY: EvidenceSide = "company"


class EvidenceSource(StrEnum):
    """Canonical source types accepted in the API contract (v1.2)."""

    CV = "cv"
    GITHUB = "github"
    PORTFOLIO = "portfolio"
    LINKEDIN_PDF = "linkedin_pdf"
    JD_REQUIRED = "jd_required"
    JD_NICE_TO_HAVE = "jd_nice_to_have"
    JD_DESCRIPTION = "jd_description"
    COMPANY_TECH_STACK = "company_tech_stack"
    WEB_EVIDENCE = "web_evidence"


GITHUB_LABEL_PREFIX = "GitHub: "
MAX_CV_EXPERIENCE_ANCHORS, MAX_GITHUB_REPO_ANCHORS, MAX_WEB_ANCHORS = 10, 6, 5
EXCERPT_MAX_CHARS, PROMPT_EXCERPT_MAX_CHARS, WEB_LABEL_TITLE_MAX_CHARS = 300, 160, 60
MIN_ENTITY_NAME_CHARS = 3
EMPTY_INVENTORY_PLACEHOLDER = "(no evidence available)"
LINKEDIN_NO_HEADLINE_TEXT = "Hồ sơ LinkedIn PDF do ứng viên tải lên"

# (anchor_id, source, label, job-context keys holding the text, keys holding the URL)
_COMPANY_SPECS: tuple[tuple[str, EvidenceSource, str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("JD-REQ", EvidenceSource.JD_REQUIRED, "JD: Yêu cầu bắt buộc",
     ("required_skills",), ("source_url",)),
    ("JD-NICE", EvidenceSource.JD_NICE_TO_HAVE, "JD: Ưu tiên (nice-to-have)",
     ("nice_to_have_skills",), ("source_url",)),
    ("JD-DESC", EvidenceSource.JD_DESCRIPTION, "JD: Mô tả công việc",
     ("job_description", "description"), ("source_url",)),
    ("COMP-STACK", EvidenceSource.COMPANY_TECH_STACK, "Tech Stack: {company}",
     ("company_tech_stack", "tech_stack"), ("company_website", "website")),
)  # fmt: skip

_TOKEN_RE = re.compile(r"[\w.+#/-]+", re.UNICODE)
_HIGHLIGHT_RE = re.compile(
    r"^(?P<name>[\w.-]+) \((?P<lang>[^,()]+), (?P<stars>\d+)★\)(?:: (?P<desc>.*))?$"
)
_STOPWORDS = frozenset(
    "và của cho với các những trong được một là có này đã để khi từ theo "
    "the and for with in on to of a an by is are using use etc as at or".split()
)


def normalize_text(text: Any) -> str:
    """NFC-normalize and collapse whitespace; non-string input yields an empty string."""
    if not isinstance(text, str):
        return ""
    return " ".join(unicodedata.normalize("NFC", text).split())


def extract_keyword_tokens(text: Any) -> frozenset[str]:
    """Extract normalized lowercase technical keywords (no stopwords, no pure numbers)."""
    stripped = (t.strip(".-_/") for t in _TOKEN_RE.findall(normalize_text(text).lower()))
    return frozenset(
        t for t in stripped if (len(t) >= 2 or t in {"c", "r"}) and not t.isdigit()
        and t not in _STOPWORDS
    )  # fmt: skip


def truncate_text(text: str, limit: int) -> str:
    """Truncate to `limit` characters, marking the cut with an ellipsis."""
    return text if len(text) <= limit else text[: max(limit - 1, 0)].rstrip() + "…"


@dataclass(frozen=True, slots=True)
class EvidenceAnchor:
    """One citable piece of evidence with a stable, normalized identifier."""

    anchor_id: str
    side: EvidenceSide
    source_type: str
    source_label: str
    source_url: str | None
    excerpt: str
    tokens: frozenset[str]


def _make_anchor(
    anchor_id: str, source: EvidenceSource, label: str, text: Any, url: Any = None,
    *, side: EvidenceSide,
) -> EvidenceAnchor | None:  # fmt: skip
    full_text = normalize_text(text)
    if not full_text:
        return None
    return EvidenceAnchor(
        anchor_id, side, source.value, normalize_text(label), normalize_text(url) or None,
        truncate_text(full_text, EXCERPT_MAX_CHARS), extract_keyword_tokens(f"{label} {full_text}"),
    )


@dataclass(frozen=True, slots=True)
class EvidenceInventory:
    """Immutable collection of anchors from both sides plus known technical vocabulary."""

    anchors: tuple[EvidenceAnchor, ...] = ()
    known_tech_terms: frozenset[str] = frozenset()
    entity_names: frozenset[str] = frozenset()

    def __len__(self) -> int:
        return len(self.anchors)

    @property
    def is_empty(self) -> bool:
        return not self.anchors

    def get(self, anchor_id: str | None) -> EvidenceAnchor | None:
        wanted = anchor_id.strip().strip("[]()").strip().upper() if anchor_id else ""
        return next((a for a in self.anchors if a.anchor_id == wanted), None)

    def find_by_url(self, url: str | None) -> EvidenceAnchor | None:
        wanted = normalize_text(url).rstrip("/").lower()
        match = (a for a in self.anchors if (a.source_url or "").rstrip("/").lower() == wanted)
        return next(match, None) if wanted else None

    def find_by_label(self, label: str | None) -> EvidenceAnchor | None:
        wanted = normalize_text(label).casefold()
        match = (a for a in self.anchors if a.source_label.casefold() == wanted)
        return next(match, None) if wanted else None

    def by_side(self, side: EvidenceSide) -> tuple[EvidenceAnchor, ...]:
        return tuple(a for a in self.anchors if a.side == side)


def _as_mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _mappings(value: Any) -> list[Mapping[str, Any]]:
    return [v for v in value if isinstance(v, Mapping)] if isinstance(value, (list, tuple)) else []


def _str_list(value: Any) -> list[str]:
    items = value if isinstance(value, (list, tuple)) else []
    return [t for v in items if (t := normalize_text(v))]


def _text_of(data: Mapping[str, Any], *keys: str) -> str:
    """First non-empty value among `keys`; list values are comma-joined."""
    for key in keys:
        value = data.get(key)
        text = ", ".join(_str_list(value)) if isinstance(value, (list, tuple)) else value
        if clean := normalize_text(text):
            return clean
    return ""


def _github_repo_entries(profile: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Prefer structured `github_repos`; fall back to parsing `github_highlights` lines."""
    summary = _as_mapping(profile.get("enrichment_summary"))
    username = normalize_text(summary.get("github_username"))
    fallback_url = _as_mapping(profile.get("external_links")).get("github")
    repos: list[dict[str, Any]] = [dict(r) for r in _mappings(summary.get("github_repos"))]
    for line in [] if repos else _str_list(summary.get("github_highlights")):
        m = _HIGHLIGHT_RE.match(line)
        parsed = m.groupdict() if m else {"name": line.split(" ", maxsplit=1)[0], "desc": line}
        url = f"https://github.com/{username}/{parsed['name']}" if username else fallback_url
        repos.append({**parsed, "language": parsed.get("lang"), "description": parsed["desc"],
                      "html_url": url})  # fmt: skip
    entries: list[dict[str, Any]] = []
    for repo in repos:
        lang, topics = normalize_text(repo.get("language")), _str_list(repo.get("topics"))
        parts = (
            f"{lang}, {int(repo.get('stars') or 0)}★" if lang else "",
            f"topics: {', '.join(topics)}" if topics else "",
            normalize_text(repo.get("description")),
            normalize_text(repo.get("readme_excerpt")),
        )
        if name := normalize_text(repo.get("name")):
            text = "; ".join(filter(None, parts))
            entries.append({"name": name, "url": repo.get("html_url"), "text": text})
    return entries


def build_candidate_anchors(profile: Mapping[str, Any] | None) -> list[EvidenceAnchor]:
    """Build candidate-side anchors: CV-SUM, CV-EXP-N, GH-REPO-N, PF-1, LI-1."""
    data = _as_mapping(profile)
    summary = _as_mapping(data.get("enrichment_summary"))
    links = _as_mapping(data.get("external_links"))
    add, src = partial(_make_anchor, side=SIDE_CANDIDATE), EvidenceSource
    summary_text = _text_of(data, "profile_summary", "headline")
    anchors = [add("CV-SUM", src.CV, "CV: Tóm tắt hồ sơ", summary_text)]

    count = 0
    for exp in _mappings(data.get("experiences")):
        title, desc = normalize_text(exp.get("title")), normalize_text(exp.get("description"))
        if count >= MAX_CV_EXPERIENCE_ANCHORS or not (title or desc):
            continue
        org, techs = normalize_text(exp.get("organization")), _str_list(exp.get("technologies"))
        text = desc + (f" | Tech: {', '.join(techs)}" if techs else "")
        label = f"CV: {title or 'Kinh nghiệm'}" + (f" @ {org}" if org else "")
        count += 1
        anchors.append(add(f"CV-EXP-{count}", src.CV, label, text or title))

    for idx, repo in enumerate(_github_repo_entries(data)[:MAX_GITHUB_REPO_ANCHORS], start=1):
        label = f"{GITHUB_LABEL_PREFIX}{repo['name']}"
        anchors.append(add(f"GH-REPO-{idx}", src.GITHUB, label, repo["text"], repo["url"]))

    anchors.append(add("PF-1", src.PORTFOLIO, "Portfolio", summary.get("portfolio_summary"),
                       links.get("portfolio")))  # fmt: skip
    if summary.get("linkedin_verified"):
        headline = normalize_text(data.get("headline"))
        text = f"LinkedIn PDF đối chiếu: {headline}" if headline else LINKEDIN_NO_HEADLINE_TEXT
        anchors.append(add("LI-1", src.LINKEDIN_PDF, "LinkedIn PDF", text, links.get("linkedin")))
    return [a for a in anchors if a is not None]


def build_company_anchors(
    job: Mapping[str, Any] | None, web_evidence: Sequence[Any] | None = None
) -> list[EvidenceAnchor]:
    """Build company-side anchors: JD-REQ, JD-NICE, JD-DESC, COMP-STACK, WEB-N."""
    data = _as_mapping(job)
    add = partial(_make_anchor, side=SIDE_COMPANY)
    company = _text_of(data, "company_name", "name")
    anchors: list[EvidenceAnchor | None] = []
    for anchor_id, source, label, keys, url_keys in _COMPANY_SPECS:
        label = label.replace(": {company}", f": {company}" if company else " công ty")
        text, url = _text_of(data, *keys), _text_of(data, *url_keys)
        anchors.append(add(anchor_id, source, label, text, url))

    count = 0
    for item in _mappings(web_evidence if web_evidence is not None else data.get("web_evidence")):
        title, snippet = normalize_text(item.get("title")), normalize_text(item.get("snippet"))
        item_url = normalize_text(item.get("url"))
        if count >= MAX_WEB_ANCHORS or not (item_url or snippet):
            continue
        count += 1
        label = f"Web: {title[:WEB_LABEL_TITLE_MAX_CHARS] or item_url}"
        anchors.append(
            add(f"WEB-{count}", EvidenceSource.WEB_EVIDENCE, label, snippet or title, item_url)
        )
    return [a for a in anchors if a is not None]


def _collect_tech_terms(profile: Mapping[str, Any], job: Mapping[str, Any]) -> frozenset[str]:
    summary = _as_mapping(profile.get("enrichment_summary"))
    raw = _str_list(summary.get("github_top_languages"))
    raw += [normalize_text(s.get("name")) for s in _mappings(profile.get("skills"))]
    for exp in _mappings(profile.get("experiences")):
        raw += _str_list(exp.get("technologies"))
    for repo in _mappings(summary.get("github_repos")):
        raw += [normalize_text(repo.get("language")), *_str_list(repo.get("topics"))]
    for key in ("required_skills", "nice_to_have_skills", "company_tech_stack", "tech_stack"):
        raw += _str_list(job.get(key))
    return frozenset(t.lower() for t in raw if t)


def build_evidence_inventory(
    candidate_profile: Mapping[str, Any] | None,
    job_context: Mapping[str, Any] | None,
    web_evidence: Sequence[Any] | None = None,
) -> EvidenceInventory:
    """Build the full two-sided inventory; tolerant to None/malformed input (never raises)."""
    profile, job = _as_mapping(candidate_profile), _as_mapping(job_context)
    anchors = (*build_candidate_anchors(profile), *build_company_anchors(job, web_evidence))
    names = {_text_of(job, "company_name", "name")}
    names |= {normalize_text(e.get("title")) for e in _mappings(profile.get("experiences"))}
    names |= {r["name"] for r in _github_repo_entries(profile)}
    return EvidenceInventory(
        anchors=anchors,
        known_tech_terms=_collect_tech_terms(profile, job),
        entity_names=frozenset(n for n in names if len(n) >= MIN_ENTITY_NAME_CHARS),
    )


def format_inventory_for_prompt(
    inventory: EvidenceInventory, *, max_excerpt_chars: int = PROMPT_EXCERPT_MAX_CHARS
) -> str:
    """Render a compact `ID | label | url | excerpt` reference table for LLM prompts."""
    if inventory.is_empty:
        return EMPTY_INVENTORY_PLACEHOLDER
    lines: list[str] = []
    sections = (("[CANDIDATE EVIDENCE]", SIDE_CANDIDATE), ("[COMPANY/JD EVIDENCE]", SIDE_COMPANY))
    for header, side in sections:
        rows = [
            " | ".join(
                normalize_text(f).replace("|", "/")
                for f in (a.anchor_id, a.source_label, a.source_url or "-")
            )
            + " | " + truncate_text(normalize_text(a.excerpt).replace("|", "/"), max_excerpt_chars)
            for a in inventory.by_side(side)
        ]
        lines += [header, *(rows or ["(none)"])]
    return "\n".join(lines)
