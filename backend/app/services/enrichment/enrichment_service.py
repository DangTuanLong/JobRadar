"""Parallel enrichment orchestrator and CV-vs-GitHub/Portfolio skill cross-verification."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass

import httpx

from app.core.constants import (
    ENRICHMENT_SOURCE_TIMEOUT_SECONDS,
    GITHUB_STORED_README_EXCERPT_CHARS,
    VerificationSource,
)
from app.core.logging import get_logger
from app.schemas.profile import (
    CandidateProfileExtracted,
    EnrichmentSummary,
    ExperienceItem,
    GitHubRepoSummary,
    SkillEvidenceItem,
    SkillItem,
)
from app.services.enrichment.cache import TTLCache
from app.services.enrichment.github_client import GitHubEnrichmentData, fetch_github_enrichment
from app.services.enrichment.jina_client import JinaEnrichmentData, fetch_jina_portfolio
from app.services.enrichment.repo_inspector import extract_tech_focused_readme_excerpt
from app.services.enrichment.skill_provenance import (
    CANONICAL_SKILLS as _CANONICAL_SKILLS,
)
from app.services.enrichment.skill_provenance import (
    CV_FALLBACK_SOURCE_LABEL,
    PORTFOLIO_SOURCE_LABEL,
    PROOF_EXCERPT_MAX_CHARS,
    aliases_for_skill,
    clean_markdown,
    deduplicate_evidence_items,
    ensure_specific_level_rationale,
    extract_github_provenance,
    extract_snippet,
    find_term_match,
    merge_skill_items,
)
from app.services.enrichment.skill_provenance import (
    canonicalize_skill_key as _canonicalize_skill_key,
)
from app.services.explainability.evidence_inventory import normalize_text, truncate_text

logger = get_logger(__name__)


@dataclass(slots=True)
class EnrichedProfileResult:
    """Combined enriched candidate profile and summary metadata."""

    profile: CandidateProfileExtracted
    enrichment_summary: EnrichmentSummary


def compact_github_repos(repos: Sequence[GitHubRepoSummary]) -> list[GitHubRepoSummary]:
    """Return copies with tech-focused, length-capped readme_excerpt."""
    result: list[GitHubRepoSummary] = []
    for repo in repos:
        trimmed = extract_tech_focused_readme_excerpt(
            repo.readme_excerpt, max_chars=GITHUB_STORED_README_EXCERPT_CHARS
        )
        result.append(repo.model_copy(update={"readme_excerpt": trimmed}))
    return result


def extract_portfolio_provenance(
    portfolio_data: JinaEnrichmentData | None, skills: Sequence[SkillItem]
) -> dict[str, SkillEvidenceItem]:
    """Match candidate skills against fetched portfolio Markdown content."""
    if portfolio_data is None or portfolio_data.status != "success":
        return {}
    clean = clean_markdown(portfolio_data.markdown_content or portfolio_data.summary_excerpt)
    if not clean:
        return {}
    ev: dict[str, SkillEvidenceItem] = {}
    for skill in skills:
        key = _canonicalize_skill_key(skill.name)
        if key in ev:
            continue
        for alias in aliases_for_skill(skill.name):
            if m := find_term_match(clean, alias):
                snip = extract_snippet(clean, *m.span())
                ev[key] = SkillEvidenceItem(
                    source_type="portfolio", source_label=PORTFOLIO_SOURCE_LABEL,
                    source_url=portfolio_data.url,
                    proof_excerpt=truncate_text(
                        f"Nhắc tới trên Portfolio: '{snip}'", PROOF_EXCERPT_MAX_CHARS
                    ),
                )
                break
    return ev


def deduplicate_cv_skills(
    skills: Sequence[SkillItem],
    *,
    verified_sources: Sequence[str],
    experiences: Sequence[ExperienceItem] = (),
) -> list[SkillItem]:
    """Merge duplicate CV skills, attach experience/fallback evidence & rationale."""
    merged = merge_skill_items(skills, fixed_sources=verified_sources)
    for item in merged.values():
        if not item.evidence_items:
            key, aliases = _canonicalize_skill_key(item.name), aliases_for_skill(item.name)
            exp_ev: list[SkillEvidenceItem] = []
            for exp in experiences:
                desc = normalize_text(exp.description)
                hit = any(_canonicalize_skill_key(t) == key for t in exp.technologies) or (
                    bool(desc) and any(find_term_match(desc, a) for a in aliases)
                )
                if hit:
                    org = f" @ {exp.organization}" if exp.organization else ""
                    txt = desc or f"Công nghệ: {', '.join(exp.technologies)}"
                    exp_ev.append(SkillEvidenceItem(
                        source_type="cv", source_label=f"CV: {exp.title}{org}",
                        proof_excerpt=truncate_text(txt, PROOF_EXCERPT_MAX_CHARS),
                    ))
            item.evidence_items = deduplicate_evidence_items(exp_ev) or [
                SkillEvidenceItem(
                    source_type="cv", source_label=CV_FALLBACK_SOURCE_LABEL,
                    proof_excerpt=f"Kỹ năng {item.name} được liệt kê trong CV (mức {item.level}).",
                )
            ]
        item.level_rationale = ensure_specific_level_rationale(item, item.evidence_items)
    return list(merged.values())


def cross_verify_skills(
    skills: list[SkillItem],
    github_data: GitHubEnrichmentData,
    portfolio_data: JinaEnrichmentData | None = None,
) -> list[SkillItem]:
    """Cross-verify CV skills against GitHub & Portfolio evidence and attach provenance."""
    gh_ok = github_data.status == "success"
    pf_ok = portfolio_data is not None and portfolio_data.status == "success"
    if not gh_ok and not pf_ok:
        return [skill.model_copy(deep=True) for skill in skills]

    gh_evidence_map, discovered_skills = (
        extract_github_provenance(github_data, extra_skill_names=[s.name for s in skills])
        if gh_ok
        else ({}, [])
    )
    pf_evidence_map = extract_portfolio_provenance(portfolio_data, skills) if pf_ok else {}
    known_terms = frozenset(_CANONICAL_SKILLS.keys()) | frozenset(s.name.lower() for s in skills)

    updated_skills: list[SkillItem] = []
    existing_keys: set[str] = set()

    for skill in skills:
        canonical = _canonicalize_skill_key(skill.name)
        existing_keys.add(canonical)
        verified_by = list(skill.verified_by)
        evidence_list = list(skill.evidence_items)

        if canonical in gh_evidence_map:
            if VerificationSource.GITHUB.value not in verified_by:
                verified_by.append(VerificationSource.GITHUB.value)
            evidence_list.extend(gh_evidence_map[canonical])

        if canonical in pf_evidence_map:
            if VerificationSource.PORTFOLIO.value not in verified_by:
                verified_by.append(VerificationSource.PORTFOLIO.value)
            evidence_list.append(pf_evidence_map[canonical])

        deduped_evidence = deduplicate_evidence_items(evidence_list)
        rationale = ensure_specific_level_rationale(skill, deduped_evidence, known_terms)
        updated_skills.append(
            SkillItem(
                name=skill.name, category=skill.category, level=skill.level,
                verified_by=verified_by, level_rationale=rationale, evidence_items=deduped_evidence,
            )
        )

    for display_name, category in discovered_skills:
        canonical = display_name.lower()
        if canonical in existing_keys:
            continue
        existing_keys.add(canonical)
        gh_items = deduplicate_evidence_items(gh_evidence_map.get(canonical, []))
        seed_skill = SkillItem(
            name=display_name,
            category=category,
            level="intermediate",
            verified_by=[VerificationSource.GITHUB.value],
            evidence_items=gh_items,
        )
        rationale = ensure_specific_level_rationale(seed_skill, gh_items, known_terms)
        updated_skills.append(seed_skill.model_copy(update={"level_rationale": rationale}))

    return updated_skills


async def _run_with_timeout(
    source_name: str,
    coro: asyncio.Future[GitHubEnrichmentData] | asyncio.Future[JinaEnrichmentData] | object,
    timeout_seconds: float,
) -> GitHubEnrichmentData | JinaEnrichmentData | Exception:
    try:
        return await asyncio.wait_for(coro, timeout=timeout_seconds)  # type: ignore[arg-type]
    except TimeoutError:
        logger.warning("%s enrichment timed out after %.1fs.", source_name, timeout_seconds)
        return TimeoutError(f"{source_name} timed out after {timeout_seconds}s.")


async def enrich_profile(
    profile: CandidateProfileExtracted,
    *,
    has_linkedin_pdf: bool = False,
    cache: TTLCache | None = None,
    http_client: httpx.AsyncClient | None = None,
    timeout_seconds: float = ENRICHMENT_SOURCE_TIMEOUT_SECONDS,
) -> EnrichedProfileResult:
    """Enrich an extracted profile concurrently from GitHub and Portfolio URLs."""
    github_url = profile.external_links.github
    portfolio_url = profile.external_links.portfolio
    extra_github_urls = [
        *profile.external_links.other,
        *(
            ev.source_url
            for skill in profile.skills
            for ev in skill.evidence_items
            if ev.source_url
        ),
    ]

    github_task = _run_with_timeout(
        "github",
        fetch_github_enrichment(
            github_url, extra_github_urls=extra_github_urls,
            cache=cache, http_client=http_client, timeout_seconds=timeout_seconds,
        ),
        timeout_seconds,
    )
    portfolio_task = _run_with_timeout(
        "portfolio",
        fetch_jina_portfolio(
            portfolio_url, cache=cache, http_client=http_client, timeout_seconds=timeout_seconds,
        ),
        timeout_seconds,
    )
    github_raw, portfolio_raw = await asyncio.gather(
        github_task, portfolio_task, return_exceptions=True
    )
    github_data: GitHubEnrichmentData = (
        GitHubEnrichmentData(status="failed", error=str(github_raw))
        if isinstance(github_raw, BaseException)
        else github_raw  # type: ignore[assignment]
    )
    portfolio_data: JinaEnrichmentData = (
        JinaEnrichmentData(status="failed", error=str(portfolio_raw))
        if isinstance(portfolio_raw, BaseException)
        else portfolio_raw  # type: ignore[assignment]
    )

    verified_skills = cross_verify_skills(profile.skills, github_data, portfolio_data)
    enriched_profile = profile.model_copy(update={"skills": verified_skills})

    source_statuses = {
        "github": github_data.status,
        "portfolio": portfolio_data.status,
    }
    sources_fetched: list[str] = []
    if github_data.status == "success":
        sources_fetched.append(VerificationSource.GITHUB.value)
    if portfolio_data.status == "success":
        sources_fetched.append(VerificationSource.PORTFOLIO.value)
    if has_linkedin_pdf:
        sources_fetched.append(VerificationSource.LINKEDIN_PDF.value)

    fetch_warnings: list[str] = []
    if github_data.status == "failed" and github_data.error:
        fetch_warnings.append(f"GitHub: {github_data.error}")
    if portfolio_data.status == "failed" and portfolio_data.error:
        fetch_warnings.append(f"Portfolio: {portfolio_data.error}")

    summary = EnrichmentSummary(
        github_username=github_data.username,
        github_public_repos=github_data.public_repos,
        github_total_stars=github_data.total_stars,
        github_top_languages=github_data.top_languages,
        github_highlights=github_data.highlights,
        github_repos=compact_github_repos(github_data.repos),
        portfolio_summary=portfolio_data.summary_excerpt,
        linkedin_verified=has_linkedin_pdf,
        sources_fetched=sources_fetched,
        source_statuses=source_statuses,
        fetch_warnings=fetch_warnings,
    )
    return EnrichedProfileResult(profile=enriched_profile, enrichment_summary=summary)
