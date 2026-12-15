"""Async GitHub REST API client: CV-pinned repo-first & Top-3 deep fallback enrichment."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from app.core.config import settings
from app.core.constants import (
    ENRICHMENT_SOURCE_TIMEOUT_SECONDS,
    GITHUB_MAX_REPOS_FETCH,
    GITHUB_README_MAX_CHARS,
    GITHUB_STORED_README_EXCERPT_CHARS,
    GITHUB_TOP_REPOS_LIMIT,
)
from app.core.logging import get_logger
from app.schemas.profile import GitHubRepoSummary, normalize_url
from app.services.enrichment.cache import TTLCache, enrichment_cache, make_github_cache_key
from app.services.enrichment.repo_inspector import (
    GITHUB_API_BASE,
    RepoDeepSignals,
    collect_github_targets,
    extract_github_repo_slug,
    extract_github_username,
    extract_tech_focused_readme_excerpt,
    inspect_repo_deep_signals,
)

logger = get_logger(__name__)

USER_AGENT_HEADER = "JobRadar-Backend"

__all__ = [
    "GITHUB_API_BASE",
    "GitHubEnrichmentData",
    "extract_github_repo_slug",
    "extract_github_username",
    "fetch_github_enrichment",
]


class GitHubEnrichmentData(BaseModel):
    """Structured enrichment result collected from GitHub REST API."""

    status: Literal["success", "failed", "skipped"]
    username: str | None = None
    public_repos: int = 0
    total_stars: int = 0
    top_languages: list[str] = Field(default_factory=list)
    topics: list[str] = Field(default_factory=list)
    highlights: list[str] = Field(default_factory=list)
    readme_excerpts: list[str] = Field(default_factory=list)
    repos: list[GitHubRepoSummary] = Field(default_factory=list)
    repo_deep_signals: dict[str, dict[str, Any]] = Field(default_factory=dict)
    error: str | None = None


def _build_github_headers(*, raw_readme: bool = False) -> dict[str, str]:
    accept = "application/vnd.github.raw+json" if raw_readme else "application/vnd.github+json"
    headers = {"Accept": accept, "User-Agent": USER_AGENT_HEADER}
    if settings.GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {settings.GITHUB_TOKEN}"
    return headers


async def _fetch_repo_readme(client: httpx.AsyncClient, owner: str, repo_name: str) -> str:
    url = f"{GITHUB_API_BASE}/repos/{owner}/{repo_name}/readme"
    try:
        response = await client.get(url, headers=_build_github_headers(raw_readme=True))
    except httpx.HTTPError as exc:
        logger.warning("Failed fetching README for %s/%s: %s", owner, repo_name, exc)
        return ""
    return response.text.strip()[:GITHUB_README_MAX_CHARS] if response.status_code == 200 else ""


async def _fetch_single_repo_meta(
    client: httpx.AsyncClient, owner: str, repo_name: str
) -> dict[str, Any] | None:
    url = f"{GITHUB_API_BASE}/repos/{owner}/{repo_name}"
    try:
        resp = await client.get(url, headers=_build_github_headers())
    except httpx.HTTPError as exc:
        logger.warning("Failed fetching pinned repo %s/%s: %s", owner, repo_name, exc)
        return None
    if resp.status_code != 200:
        logger.warning("Pinned repo %s/%s returned HTTP %d.", owner, repo_name, resp.status_code)
        return None
    payload = resp.json()
    if not isinstance(payload, dict):
        return None
    payload.setdefault("_owner", owner)
    return payload


async def _fetch_profile_fallback_repos(
    client: httpx.AsyncClient, username: str
) -> tuple[list[dict[str, Any]], int, int, str | None]:
    """Fetch user profile and Top-3 non-fork repos sorted by (stars, pushed_at)."""
    user_resp = await client.get(
        f"{GITHUB_API_BASE}/users/{username}", headers=_build_github_headers()
    )
    if user_resp.status_code == 404:
        logger.warning("GitHub user not found: %s", username)
        return [], 0, 0, "GitHub user not found."
    if user_resp.status_code in {403, 429}:
        logger.warning("GitHub API rate limit (%d) for user=%s", user_resp.status_code, username)
        return [], 0, 0, "GitHub API rate limit exceeded."
    if user_resp.status_code != 200:
        logger.warning("GitHub API returned %d for user=%s", user_resp.status_code, username)
        return [], 0, 0, f"GitHub API error ({user_resp.status_code})."

    user_data: dict[str, Any] = user_resp.json()
    repos_resp = await client.get(
        f"{GITHUB_API_BASE}/users/{username}/repos",
        params={"sort": "pushed", "per_page": GITHUB_MAX_REPOS_FETCH, "type": "owner"},
        headers=_build_github_headers(),
    )
    repos_data: list[dict[str, Any]] = repos_resp.json() if repos_resp.status_code == 200 else []
    non_fork = [r for r in repos_data if isinstance(r, dict) and not r.get("fork", False)]
    non_fork.sort(
        key=lambda r: (int(r.get("stargazers_count") or 0), str(r.get("pushed_at") or "")),
        reverse=True,
    )
    top_repos = non_fork[:GITHUB_TOP_REPOS_LIMIT]
    for repo in top_repos:
        repo.setdefault("_owner", username)
    total_stars = sum(int(r.get("stargazers_count") or 0) for r in non_fork)
    public_repos = int(user_data.get("public_repos") or len(non_fork))
    return top_repos, public_repos, total_stars, None


async def _enrich_selected_repos(
    client: httpx.AsyncClient,
    selected_repos: list[dict[str, Any]],
    *,
    username: str | None,
    public_repos: int,
    total_stars: int,
) -> GitHubEnrichmentData:
    """Fetch full READMEs + deep tree/manifest/language signals for all selected repos."""
    headers = _build_github_headers()
    repo_specs: list[tuple[str, str, str, dict[str, Any]]] = []
    for repo in selected_repos:
        name = str(repo.get("name") or "").strip()
        owner_obj = repo.get("owner")
        owner = (
            str(owner_obj.get("login")).strip()
            if isinstance(owner_obj, dict) and owner_obj.get("login")
            else str(repo.get("_owner") or username or "").strip()
        )
        branch = str(repo.get("default_branch") or "main").strip() or "main"
        if name and owner:
            repo_specs.append((owner, name, branch, repo))

    readme_tasks = [_fetch_repo_readme(client, o, n) for o, n, _, _ in repo_specs]
    deep_tasks = [
        inspect_repo_deep_signals(client, o, n, br, headers) for o, n, br, _ in repo_specs
    ]
    readmes = await asyncio.gather(*readme_tasks, return_exceptions=True) if readme_tasks else []
    deeps = await asyncio.gather(*deep_tasks, return_exceptions=True) if deep_tasks else []

    languages: list[str] = []
    topics: list[str] = []
    highlights: list[str] = []
    readme_excerpts: list[str] = []
    repo_summaries: list[GitHubRepoSummary] = []
    deep_map: dict[str, dict[str, Any]] = {}
    seen_langs: set[str] = set()
    seen_topics: set[str] = set()

    for (owner, repo_name, _, repo), raw_readme, raw_deep in zip(
        repo_specs, readmes, deeps, strict=False
    ):
        full_readme = raw_readme if isinstance(raw_readme, str) and raw_readme.strip() else None
        deep = raw_deep if isinstance(raw_deep, RepoDeepSignals) else RepoDeepSignals()
        deep.full_readme = full_readme

        lang = repo.get("language")
        clean_lang = lang.strip() if isinstance(lang, str) and lang.strip() else None
        for lang_name in [*([] if clean_lang is None else [clean_lang]), *deep.languages]:
            if lang_name.lower() not in seen_langs:
                seen_langs.add(lang_name.lower())
                languages.append(lang_name)

        repo_topics: list[str] = []
        for topic in repo.get("topics") or []:
            if isinstance(topic, str) and (clean_topic := topic.strip()):
                repo_topics.append(clean_topic)
                if clean_topic.lower() not in seen_topics:
                    seen_topics.add(clean_topic.lower())
                    topics.append(clean_topic)

        stars = max(0, int(repo.get("stargazers_count") or 0))
        desc = str(repo.get("description") or "").strip()
        summary = f"{repo_name} ({clean_lang or 'Unknown'}, {stars}★)"
        if desc:
            summary = f"{summary}: {desc[:120]}"
        highlights.append(summary)

        excerpt = extract_tech_focused_readme_excerpt(
            full_readme, max_chars=GITHUB_STORED_README_EXCERPT_CHARS
        )
        if excerpt:
            readme_excerpts.append(excerpt)

        raw_html = repo.get("html_url")
        repo_url = (
            normalize_url(raw_html) if isinstance(raw_html, str) else None
        ) or f"https://github.com/{owner}/{repo_name}"
        repo_summaries.append(
            GitHubRepoSummary(
                name=repo_name, html_url=repo_url, language=clean_lang, stars=stars,
                topics=repo_topics, description=desc or None, readme_excerpt=excerpt,
            )
        )
        deep_map[repo_name] = {
            "languages": deep.languages, "path_signals": deep.path_signals,
            "manifests": deep.manifests, "full_readme": full_readme,
        }

    return GitHubEnrichmentData(
        status="success", username=username, public_repos=public_repos, total_stars=total_stars,
        top_languages=languages, topics=topics, highlights=highlights,
        readme_excerpts=readme_excerpts, repos=repo_summaries, repo_deep_signals=deep_map,
    )


async def fetch_github_enrichment(
    github_url: str | None,
    *,
    extra_github_urls: Sequence[str] = (),
    cache: TTLCache | None = None,
    http_client: httpx.AsyncClient | None = None,
    timeout_seconds: float = ENRICHMENT_SOURCE_TIMEOUT_SECONDS,
) -> GitHubEnrichmentData:
    """Fetch CV-pinned GitHub repos (preferred) or fall back to Top-3 profile repos."""
    username, pinned_repos = collect_github_targets(github_url, extra_github_urls)
    if not username and not pinned_repos:
        if not github_url and not extra_github_urls:
            return GitHubEnrichmentData(status="skipped")
        logger.warning("Skipping invalid or non-user GitHub URL: %s", github_url)
        return GitHubEnrichmentData(status="skipped", error="Invalid GitHub profile URL.")

    active_cache = cache if cache is not None else enrichment_cache
    cache_key = make_github_cache_key(username, pinned_repos)
    if (cached := active_cache.get(cache_key)) is not None:
        return GitHubEnrichmentData.model_validate(cached)

    owns_client = http_client is None
    client = http_client if http_client is not None else httpx.AsyncClient(timeout=timeout_seconds)
    try:
        selected: list[dict[str, Any]] = []
        public_repos = 0
        total_stars = 0

        if pinned_repos:
            fetched = await asyncio.gather(
                *(_fetch_single_repo_meta(client, o, r) for o, r in pinned_repos),
                return_exceptions=True,
            )
            selected = [item for item in fetched if isinstance(item, dict)]
            public_repos = len(selected)
            total_stars = sum(int(r.get("stargazers_count") or 0) for r in selected)

        if not selected:
            if not username:
                return GitHubEnrichmentData(
                    status="failed", error="Pinned GitHub repository could not be accessed."
                )
            selected, public_repos, total_stars, err = await _fetch_profile_fallback_repos(
                client, username
            )
            if err is not None:
                return GitHubEnrichmentData(status="failed", username=username, error=err)

        result = await _enrich_selected_repos(
            client, selected, username=username, public_repos=public_repos, total_stars=total_stars
        )
        active_cache.set(cache_key, result.model_dump())
        return result
    except (httpx.TimeoutException, httpx.HTTPError, ValueError) as exc:
        logger.warning("GitHub enrichment failed for user=%s: %s", username, exc)
        return GitHubEnrichmentData(
            status="failed", username=username, error=f"GitHub request failed: {exc}"
        )
    finally:
        if owns_client:
            await client.aclose()
