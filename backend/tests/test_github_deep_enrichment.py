"""Offline tests for CV-pinned repo-first GitHub enrichment and deep project inspection."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from app.prompts.matching import build_matching_user_prompt
from app.schemas.profile import CandidateProfileExtracted, ExternalLinks, SkillItem
from app.services.enrichment.cache import TTLCache
from app.services.enrichment.enrichment_service import enrich_profile
from app.services.enrichment.github_client import fetch_github_enrichment
from app.services.enrichment.repo_inspector import (
    collect_github_targets,
    extract_github_repo_slug,
    extract_tech_focused_readme_excerpt,
    select_manifest_paths,
)

ENRICHMENT_DIR = Path(__file__).resolve().parents[1] / "app" / "services" / "enrichment"

SKILL_EXCHANGE_README = (
    "[![CI](https://img.shields.io/badge/ci-passing-green)](https://github.com/x/y)\n"
    "<p align='center'><img src='banner.png' width='600'/></p>\n"
    "# Skill-Exchange\n\n"
    + ("Peer-to-peer skill mentoring platform overview text. " * 45)
    + "\n\n## Tech Stack\n\n"
    "| Layer | Stack |\n"
    "| --- | --- |\n"
    "| Android (android/) | Kotlin, Jetpack Compose (M3), Clean Architecture + MVI, "
    "Koin, Ktor Client, Room, Coil 3, Firebase (Auth, Firestore, FCM), LiveKit SDK |\n"
    "| Backend (api/) | Kotlin/JVM 17, Ktor Server (Netty), Koin, Exposed ORM + HikariCP, "
    "PostgreSQL (Supabase), Gemini API, Cloudflare R2, Docker / Render |\n"
    "| CI/CD | GitHub Actions ([.github/workflows/ci.yml]"
    "(https://github.com/DangTuanLong/Skill-Exchange/blob/main/.github/workflows/ci.yml)) "
    "— automated API tests + shadowJar & Android unit tests + debug APK build |\n"
)


def test_repo_slug_and_target_collection_deduplicates_file_and_git_urls() -> None:
    assert extract_github_repo_slug("https://github.com/DangTuanLong/Skill-Exchange") == (
        "DangTuanLong",
        "Skill-Exchange",
    )
    assert extract_github_repo_slug(
        "https://github.com/DangTuanLong/Skill-Exchange/blob/main/.github/workflows/ci.yml"
    ) == ("DangTuanLong", "Skill-Exchange")
    assert extract_github_repo_slug("https://github.com/my-org/team-app.git") == (
        "my-org",
        "team-app",
    )
    assert extract_github_repo_slug("https://github.com/DangTuanLong") is None
    assert extract_github_repo_slug("https://github.com/DangTuanLong/repositories") is None

    user, pinned = collect_github_targets(
        "https://github.com/DangTuanLong",
        [
            "https://github.com/DangTuanLong/Skill-Exchange",
            "https://github.com/DangTuanLong/Skill-Exchange/tree/main/android",
            "https://github.com/my-org/team-app",
        ],
    )
    assert user == "DangTuanLong"
    assert pinned == [("DangTuanLong", "Skill-Exchange"), ("my-org", "team-app")]


def test_smart_readme_excerpt_prioritizes_tech_stack_past_1500_chars() -> None:
    assert len(SKILL_EXCHANGE_README) > 2000
    excerpt = extract_tech_focused_readme_excerpt(SKILL_EXCHANGE_README, max_chars=600)
    assert excerpt is not None
    assert "img.shields.io" not in excerpt
    assert "Jetpack Compose" in excerpt and "Koin" in excerpt and "Ktor" in excerpt
    assert "Exposed ORM" in excerpt and "GitHub Actions" in excerpt


def test_select_manifest_paths_covers_distinct_monorepo_modules() -> None:
    paths = [
        "README.md",
        "android/app/build.gradle.kts",
        "android/build.gradle.kts",
        "api/build.gradle.kts",
        "gradle/libs.versions.toml",
        ".github/workflows/ci.yml",
        "Dockerfile",
        "node_modules/pkg/package.json",
    ]
    selected = select_manifest_paths(paths, max_files=4)
    assert "gradle/libs.versions.toml" in selected
    assert "android/app/build.gradle.kts" in selected or "android/build.gradle.kts" in selected
    assert "api/build.gradle.kts" in selected
    assert ".github/workflows/ci.yml" in selected
    assert all("node_modules" not in p for p in selected)


@pytest.mark.asyncio
async def test_option_a_pinned_repo_skips_profile_repos_and_extracts_full_stack() -> None:
    requested_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        requested_urls.append(url)
        if url == "https://api.github.com/repos/DangTuanLong/Skill-Exchange":
            return httpx.Response(
                200,
                json={
                    "name": "Skill-Exchange",
                    "owner": {"login": "DangTuanLong"},
                    "html_url": "https://github.com/DangTuanLong/Skill-Exchange",
                    "language": "Kotlin",
                    "default_branch": "main",
                    "stargazers_count": 3,
                    "topics": ["android", "ktor"],
                    "description": "Skill exchange mobile & backend platform",
                },
            )
        if url == "https://api.github.com/repos/DangTuanLong/Skill-Exchange/readme":
            return httpx.Response(200, text=SKILL_EXCHANGE_README)
        if url == "https://api.github.com/repos/DangTuanLong/Skill-Exchange/languages":
            return httpx.Response(200, json={"Kotlin": 120000, "SQL": 4500})
        if "/git/trees/main" in url:
            return httpx.Response(
                200,
                json={
                    "tree": [
                        {"path": ".github/workflows/ci.yml", "type": "blob"},
                        {"path": "Dockerfile", "type": "blob"},
                    ]
                },
            )
        return httpx.Response(404)

    profile = CandidateProfileExtracted(
        full_name="Dang Tuan Long",
        headline="Android & Kotlin Backend Developer",
        skills=[
            SkillItem(name="Kotlin", category="language", level="advanced", verified_by=["cv"])
        ],
        external_links=ExternalLinks(
            github="https://github.com/DangTuanLong",
            other=["https://github.com/DangTuanLong/Skill-Exchange"],
        ),
    )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        enriched = await enrich_profile(profile, cache=TTLCache(), http_client=client)

    # Option A: MUST NOT list/crawl other profile repos when CV pinned specific repo(s).
    assert not any("/users/DangTuanLong/repos" in u for u in requested_urls)
    assert [r.name for r in enriched.enrichment_summary.github_repos] == ["Skill-Exchange"]

    found = {s.name.lower(): s for s in enriched.profile.skills}
    expected_skills = {
        "kotlin", "jetpack compose", "clean architecture", "mvi", "koin", "ktor",
        "room", "coil", "firebase", "livekit", "exposed orm", "hikaricp", "netty",
        "postgresql", "supabase", "gemini api", "cloudflare r2", "docker", "render",
        "github actions", "sql",
    }
    missing = expected_skills - set(found)
    assert not missing, f"Missed expected Skill-Exchange skills: {missing}"
    assert "github" in found["koin"].verified_by
    assert found["koin"].evidence_items[0].source_label == "GitHub: Skill-Exchange"
    assert found["koin"].evidence_items[0].source_url == (
        "https://github.com/DangTuanLong/Skill-Exchange"
    )

    # Matching prompt anchor must receive the tech-stack excerpt (not truncated banner noise).
    prompt = build_matching_user_prompt(
        {
            **enriched.profile.model_dump(),
            "enrichment_summary": enriched.enrichment_summary.model_dump(),
        },
        [],
        {},
    )
    assert "[GH-REPO-1] GitHub: Skill-Exchange" in prompt
    assert "Jetpack Compose" in prompt and "Koin" in prompt


@pytest.mark.asyncio
async def test_deep_manifest_inspection_extracts_skills_even_without_readme() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://api.github.com/repos/my-org/team-app":
            return httpx.Response(
                200,
                json={
                    "name": "team-app",
                    "owner": {"login": "my-org"},
                    "html_url": "https://github.com/my-org/team-app",
                    "language": "Kotlin",
                    "default_branch": "main",
                    "stargazers_count": 0,
                    "topics": [],
                    "description": "",
                },
            )
        if url.endswith("/readme"):
            return httpx.Response(404)
        if url.endswith("/languages"):
            return httpx.Response(200, json={"Kotlin": 90000})
        if "/git/trees/main" in url:
            return httpx.Response(
                200,
                json={
                    "tree": [
                        {"path": "android/app/build.gradle.kts", "type": "blob"},
                        {"path": "api/build.gradle.kts", "type": "blob"},
                        {"path": ".github/workflows/ci.yml", "type": "blob"},
                        {"path": "render.yaml", "type": "blob"},
                    ]
                },
            )
        if url.endswith("/android/app/build.gradle.kts"):
            return httpx.Response(
                200,
                text=(
                    'implementation("io.insert-koin:koin-android:4.0.0")\n'
                    'implementation("androidx.room:room-ktx:2.6.1")\n'
                    'implementation("com.google.firebase:firebase-messaging")\n'
                ),
            )
        if url.endswith("/api/build.gradle.kts"):
            return httpx.Response(
                200,
                text=(
                    'implementation("io.ktor:ktor-server-netty:3.0.0")\n'
                    'implementation("org.jetbrains.exposed:exposed-core:0.55.0")\n'
                    'implementation("com.zaxxer:HikariCP:5.1.0")\n'
                ),
            )
        if url.endswith("/.github/workflows/ci.yml"):
            return httpx.Response(200, text="jobs:\n  build:\n    runs-on: ubuntu-latest\n")
        return httpx.Response(404)

    profile = CandidateProfileExtracted(
        external_links=ExternalLinks(github="https://github.com/my-org/team-app")
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        enriched = await enrich_profile(profile, cache=TTLCache(), http_client=client)

    found = {s.name.lower() for s in enriched.profile.skills}
    for expected in (
        "kotlin", "koin", "room", "firebase", "ktor", "netty",
        "exposed orm", "hikaricp", "github actions", "render",
    ):
        assert expected in found, f"Manifest inspection missed '{expected}'"


@pytest.mark.asyncio
async def test_profile_only_fallback_limits_to_top_3_non_fork_repos() -> None:
    repos = [
        {"name": f"repo-{i}", "fork": False, "language": "Python", "stargazers_count": i}
        for i in range(1, 6)
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://api.github.com/users/devuser":
            return httpx.Response(200, json={"login": "devuser", "public_repos": 5})
        if url.startswith("https://api.github.com/users/devuser/repos"):
            return httpx.Response(200, json=repos)
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        data = await fetch_github_enrichment(
            "https://github.com/devuser", cache=TTLCache(), http_client=client
        )

    assert [r.name for r in data.repos] == ["repo-5", "repo-4", "repo-3"]


def test_all_enrichment_files_stay_within_300_lines() -> None:
    for path in ENRICHMENT_DIR.glob("*.py"):
        lines = len(path.read_text(encoding="utf-8").splitlines())
        assert lines <= 300, f"{path.name} has {lines} lines (> 300)"
