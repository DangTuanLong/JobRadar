"""Deep GitHub repository inspection: CV-pinned slug parsing, smart README & manifests."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx

from app.core.constants import (
    GITHUB_MANIFEST_MAX_CHARS,
    GITHUB_MANIFEST_MAX_FILES,
    GITHUB_PINNED_REPOS_LIMIT,
    GITHUB_STORED_README_EXCERPT_CHARS,
)
from app.core.logging import get_logger
from app.schemas.profile import normalize_url
from app.services.explainability.evidence_inventory import normalize_text, truncate_text

logger = get_logger(__name__)

GITHUB_API_BASE = "https://api.github.com"
GITHUB_RAW_BASE = "https://raw.githubusercontent.com"

SYSTEM_GITHUB_PATHS = frozenset(
    "about apps codespaces collections copilot enterprise events explore features issues join "
    "login marketplace notifications orgs pricing pulls search security settings signup sponsors "
    "topics trending".split()
)
_NON_REPO_SECOND_SEGMENTS = frozenset(
    {"followers", "following", "gists", "packages", "projects", "repositories", "stars"}
)
GITHUB_USERNAME_RE = re.compile(r"^[a-zA-Z0-9](?:[a-zA-Z0-9]|-(?=[a-zA-Z0-9])){0,38}$")
_GITHUB_REPO_RE = re.compile(r"^[a-zA-Z0-9._-]{1,100}$")

_MD_BADGE_RE = re.compile(r"\[!\[[^\]]*\]\([^)]*\)\]\([^)]*\)")
_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_HEADING_RE = re.compile(r"(?m)^(#{1,4})\s+(.+)$")

_HIGH_SIGNAL_HEADINGS = (
    "tech stack", "technology stack", "stack", "architecture", "technologies", "built with",
    "công nghệ", "kiến trúc", "ci/cd", "backend", "android", "mobile", "frontend",
    "infrastructure", "deployment", "system design", "features", "tính năng",
)
_MANIFEST_PRIORITY: dict[str, int] = {
    "libs.versions.toml": 10, "build.gradle.kts": 9, "build.gradle": 9, "pyproject.toml": 9,
    "package.json": 9, "pubspec.yaml": 9, "pom.xml": 8, "go.mod": 8, "cargo.toml": 8,
    "requirements.txt": 7, "docker-compose.yml": 6, "docker-compose.yaml": 6,
    "dockerfile": 5, "render.yaml": 5,
}  # fmt: skip


@dataclass(slots=True)
class RepoDeepSignals:
    """Deep technical evidence extracted from a public GitHub repository."""

    languages: list[str] = field(default_factory=list)
    path_signals: list[tuple[str, str]] = field(default_factory=list)
    manifests: list[tuple[str, str]] = field(default_factory=list)
    full_readme: str | None = None


def _parse_github_segments(raw_url: str | None) -> list[str]:
    normalized = normalize_url(raw_url)
    if not normalized:
        return []
    parsed = urlsplit(normalized)
    if (parsed.hostname or "").lower() not in {"github.com", "www.github.com"}:
        return []
    return [seg for seg in parsed.path.split("/") if seg]


def extract_github_username(raw_url: str | None) -> str | None:
    """Safely extract a GitHub username from a profile or repository URL."""
    segments = _parse_github_segments(raw_url)
    user = segments[0] if segments else ""
    if not user or user.lower() in SYSTEM_GITHUB_PATHS or not GITHUB_USERNAME_RE.match(user):
        return None
    return user


def extract_github_repo_slug(raw_url: str | None) -> tuple[str, str] | None:
    """Extract (owner, repo) from a GitHub repository/file/branch URL, or None."""
    segments = _parse_github_segments(raw_url)
    if len(segments) < 2:
        return None
    owner = segments[0]
    repo = segments[1][:-4] if segments[1].lower().endswith(".git") else segments[1]
    if owner.lower() in SYSTEM_GITHUB_PATHS or not GITHUB_USERNAME_RE.match(owner):
        return None
    if repo.lower() in _NON_REPO_SECOND_SEGMENTS or not _GITHUB_REPO_RE.match(repo):
        return None
    return (owner, repo)


def collect_github_targets(
    primary_url: str | None,
    extra_urls: Sequence[str] = (),
    *,
    max_pinned: int = GITHUB_PINNED_REPOS_LIMIT,
) -> tuple[str | None, list[tuple[str, str]]]:
    """Collect fallback GitHub username and ordered unique CV-pinned (owner, repo) slugs."""
    urls = [u for u in (primary_url, *extra_urls) if isinstance(u, str) and u.strip()]
    username: str | None = None
    pinned: list[tuple[str, str]] = []
    seen_slugs: set[tuple[str, str]] = set()
    for url in urls:
        if slug := extract_github_repo_slug(url):
            key = (slug[0].lower(), slug[1].lower())
            if key not in seen_slugs and len(pinned) < max_pinned:
                seen_slugs.add(key)
                pinned.append(slug)
            if username is None:
                username = slug[0]
        elif (user := extract_github_username(url)) and username is None:
            username = user
    return username, pinned


def strip_readme_noise(text: str | None) -> str:
    """Remove Markdown badges, images, HTML tags, and flatten table formatting."""
    if not text:
        return ""
    cleaned = _MD_BADGE_RE.sub(" ", text)
    cleaned = _MD_IMAGE_RE.sub(" ", cleaned)
    cleaned = _HTML_TAG_RE.sub(" ", cleaned)
    cleaned = _MD_LINK_RE.sub(r"\1", cleaned)
    cleaned = re.sub(r"(?m)^\s*\|?[\s:-]+\|[\s|:-]*$", " ", cleaned)
    cleaned = cleaned.replace("|", ", ")
    cleaned = re.sub(r"[#*`]+", " ", cleaned)
    return normalize_text(cleaned)


def extract_tech_focused_readme_excerpt(
    raw_readme: str | None,
    *,
    max_chars: int = GITHUB_STORED_README_EXCERPT_CHARS,
) -> str | None:
    """Prioritize Tech Stack / Architecture / CI-CD sections when compacting a README."""
    if not raw_readme or not raw_readme.strip():
        return None
    full_clean = strip_readme_noise(raw_readme)
    if not full_clean:
        return None
    if len(full_clean) <= max_chars:
        return full_clean

    matches = list(_HEADING_RE.finditer(raw_readme))
    if not matches:
        return truncate_text(full_clean, max_chars)

    intro = strip_readme_noise(raw_readme[: matches[0].start()])
    prioritized: list[tuple[int, int, str]] = []
    for idx, m in enumerate(matches):
        title = strip_readme_noise(m.group(2))
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(raw_readme)
        body = strip_readme_noise(raw_readme[m.end() : end])
        if not body:
            continue
        title_lower = title.lower()
        score = 2 if any(kw in title_lower for kw in _HIGH_SIGNAL_HEADINGS) else 0
        prioritized.append((score, -idx, f"{title}: {body}" if title else body))

    high = [chunk for score, _, chunk in sorted(prioritized, reverse=True) if score > 0]
    ordered = high + ([intro] if intro else []) + [c for s, _, c in prioritized if s == 0]
    return truncate_text(" | ".join(ordered), max_chars)


def detect_tree_path_signals(paths: Sequence[str]) -> list[tuple[str, str]]:
    """Infer verified infrastructure/tooling skills directly from repository file paths."""
    signals: list[tuple[str, str]] = []
    seen: set[str] = set()

    def _add(skill_key: str, path: str) -> None:
        if skill_key not in seen:
            seen.add(skill_key)
            signals.append((skill_key, path))

    for raw in paths:
        lower = raw.lower()
        base = lower.rsplit("/", maxsplit=1)[-1]
        if lower.startswith(".github/workflows/") and lower.endswith((".yml", ".yaml")):
            _add("github actions", raw)
        elif base == "dockerfile" or base.startswith("docker-compose"):
            _add("docker", raw)
        elif base == "render.yaml":
            _add("render", raw)
        elif lower.endswith(".tf"):
            _add("terraform", raw)
        elif base in {"chart.yaml", "kustomization.yaml"} or "/k8s/" in f"/{lower}":
            _add("kubernetes", raw)
        elif lower.startswith("supabase/") or "/supabase/" in lower:
            _add("supabase", raw)
        elif base in {"firebase.json", "google-services.json", "firestore.rules"}:
            _add("firebase", raw)
    return signals


def select_manifest_paths(
    paths: Sequence[str], *, max_files: int = GITHUB_MANIFEST_MAX_FILES
) -> list[str]:
    """Select highest-signal manifest/config files across root & distinct sub-modules."""
    candidates: list[tuple[int, int, str, str]] = []
    for raw in paths:
        lower = raw.lower()
        if any(skip in lower for skip in ("node_modules/", ".git/", "build/", "dist/", "test/")):
            continue
        base = lower.rsplit("/", maxsplit=1)[-1]
        depth = lower.count("/")
        if depth > 3:
            continue
        if lower.startswith(".github/workflows/") and lower.endswith((".yml", ".yaml")):
            priority = 6
        else:
            priority = _MANIFEST_PRIORITY.get(base, 0)
        if priority > 0:
            top_dir = lower.split("/", maxsplit=1)[0] if "/" in lower else ""
            candidates.append((priority, -depth, top_dir, raw))

    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    selected: list[str] = []
    used_dirs: set[str] = set()
    for _, _, top_dir, path in candidates:
        if len(selected) < max_files and top_dir not in used_dirs:
            used_dirs.add(top_dir)
            selected.append(path)
    for _, _, _, path in candidates:
        if len(selected) < max_files and path not in selected:
            selected.append(path)
    return selected


async def _fetch_raw_manifest(
    client: httpx.AsyncClient, owner: str, repo: str, branch: str, path: str
) -> tuple[str, str] | None:
    url = f"{GITHUB_RAW_BASE}/{owner}/{repo}/{branch}/{path}"
    try:
        resp = await client.get(url)
    except httpx.HTTPError as exc:
        logger.debug("Skipping manifest %s/%s/%s: %s", owner, repo, path, exc)
        return None
    if resp.status_code != 200 or not resp.text.strip():
        return None
    return (path, resp.text[:GITHUB_MANIFEST_MAX_CHARS])


async def inspect_repo_deep_signals(
    client: httpx.AsyncClient,
    owner: str,
    repo_name: str,
    default_branch: str,
    headers: Mapping[str, str],
) -> RepoDeepSignals:
    """Fetch language breakdown, file tree signals, and up to 4 manifest files in parallel."""
    lang_url = f"{GITHUB_API_BASE}/repos/{owner}/{repo_name}/languages"
    tree_url = f"{GITHUB_API_BASE}/repos/{owner}/{repo_name}/git/trees/{default_branch}"

    async def _safe_get(url: str, params: dict[str, str] | None = None) -> httpx.Response | None:
        try:
            resp = await client.get(url, headers=dict(headers), params=params)
            return resp if resp.status_code == 200 else None
        except httpx.HTTPError as exc:
            logger.debug("Deep GitHub call skipped (%s): %s", url, exc)
            return None

    lang_resp, tree_resp = await asyncio.gather(
        _safe_get(lang_url), _safe_get(tree_url, {"recursive": "1"})
    )
    languages: list[str] = []
    if lang_resp is not None and isinstance(payload := lang_resp.json(), dict):
        ranked = sorted(
            ((str(k).strip(), int(v or 0)) for k, v in payload.items() if str(k).strip()),
            key=lambda item: item[1], reverse=True,
        )
        languages = [name for name, _ in ranked[:6]]

    paths: list[str] = []
    if tree_resp is not None and isinstance(tree_data := tree_resp.json(), dict):
        paths = [
            str(n["path"])
            for n in (tree_data.get("tree") or [])
            if isinstance(n, dict) and n.get("type") == "blob" and n.get("path")
        ]

    path_signals = detect_tree_path_signals(paths)
    raw_tasks = [
        _fetch_raw_manifest(client, owner, repo_name, default_branch, p)
        for p in select_manifest_paths(paths)
    ]
    fetched = await asyncio.gather(*raw_tasks, return_exceptions=True) if raw_tasks else []
    return RepoDeepSignals(
        languages=languages, path_signals=path_signals,
        manifests=[item for item in fetched if isinstance(item, tuple)],
    )
