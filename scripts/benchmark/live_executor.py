"""Live 3-branch Ablation executor (Dense-Only vs Hybrid RRF vs JobRadar Full)."""

from __future__ import annotations

import asyncio
import time
from typing import Any
from uuid import uuid4

from dotenv import load_dotenv

from . import ROOT_DIR
from .dataset import BenchmarkCvSpec, generate_cv_pdf
from .helpers import DryRunMatchRepository, build_cv_record, join_candidate_metadata


def _profile_to_payload(profile: Any, enrichment_summary: dict[str, Any]) -> dict[str, Any]:
    return {
        "full_name": "[REDACTED]",
        "headline": profile.headline,
        "years_of_experience": profile.years_of_experience,
        "skills": [s.model_dump() for s in profile.skills],
        "experiences": [e.model_dump() for e in profile.experiences],
        "external_links": profile.external_links.model_dump(),
        "enrichment_summary": enrichment_summary,
        "profile_summary": profile.profile_summary,
    }


async def _invoke_branch(
    graph: Any,
    dry_repo: DryRunMatchRepository,
    *,
    branch_tag: str,
    cv_id: str,
    payload: dict[str, Any],
    embedding: list[float],
    query_text: str,
    retrieval_mode: str,
) -> tuple[dict[str, Any], float]:
    t0 = time.perf_counter()
    state = await graph.ainvoke(
        {
            "job_id": str(uuid4()),
            "profile_id": str(uuid4()),
            "user_id": f"bench-{branch_tag}-{cv_id}",
            "candidate_profile": payload,
            "query_embedding": embedding,
            "query_text": query_text,
            "retrieval_mode": retrieval_mode,
            "filter_level": None,
            "warnings": [],
        },
        config={"configurable": {"match_repo": dry_repo, "retrieval_mode": retrieval_mode}},
    )
    return state, time.perf_counter() - t0


async def run_single_cv_live(
    spec: BenchmarkCvSpec,
    *,
    extraction_model: str | None = None,
    matching_model: str | None = None,
) -> dict[str, Any]:
    """Run one CV fairly across dense_baseline, hybrid_rrf, and jobradar_full live."""
    load_dotenv(ROOT_DIR / ".env", override=False)
    from app.agents.matching_graph import build_matching_graph
    from app.core.config import settings
    from app.core.constants import EMBEDDING_TASK_QUERY, MIME_PDF
    from app.db.repositories.match_repository import (
        MatchRepository,
        build_hybrid_query_text,
    )
    from app.schemas.profile import EnrichmentSummary, ExternalLinks, SkillItem
    from app.services.cv_parser_service import extract_pdf_links_sync, parse_cv_document
    from app.services.embedding_service import (
        build_profile_embedding_text,
        generate_embedding,
    )
    from app.services.enrichment.enrichment_service import (
        _canonicalize_skill_key,
        enrich_profile,
    )

    orig_extract = settings.GEMINI_MODEL_EXTRACTION
    orig_match = settings.GEMINI_MODEL_MATCHING
    orig_tavily = settings.TAVILY_API_KEY
    orig_mode = settings.MATCH_RETRIEVAL_MODE
    if extraction_model:
        settings.GEMINI_MODEL_EXTRACTION = extraction_model
    if matching_model:
        settings.GEMINI_MODEL_MATCHING = matching_model

    try:
        cv_bytes = generate_cv_pdf(spec)
        pdf_links = await asyncio.to_thread(extract_pdf_links_sync, cv_bytes)

        t0 = time.perf_counter()
        extracted = await parse_cv_document(cv_bytes, MIME_PDF)
        extraction_s = time.perf_counter() - t0
        cv_skill_keys = {_canonicalize_skill_key(s.name) for s in extracted.skills}

        dry_repo = DryRunMatchRepository(MatchRepository())
        graph = build_matching_graph()

        # Shared CV-Only profile & embedding for Branch 1 (Dense-Only) & Branch 2 (Hybrid RRF).
        base_skills = [
            SkillItem(name=s.name, category=s.category, level=s.level, verified_by=["cv"])
            for s in extracted.skills
        ]
        base_profile = extracted.model_copy(
            update={"skills": base_skills, "external_links": ExternalLinks()}
        )
        base_payload = _profile_to_payload(base_profile, EnrichmentSummary().model_dump())
        base_query_text = build_hybrid_query_text(base_payload)

        t0 = time.perf_counter()
        base_emb = await generate_embedding(
            build_profile_embedding_text(base_payload), task_type=EMBEDDING_TASK_QUERY
        )
        dense_embed_s = time.perf_counter() - t0

        settings.TAVILY_API_KEY = ""
        try:
            # Branch 1: Dense-Only (CV-Only + pgvector + LLM Scoring, no Tavily).
            dense_state, dense_match_s = await _invoke_branch(
                graph,
                dry_repo,
                branch_tag="dense",
                cv_id=spec.cv_id,
                payload=base_payload,
                embedding=base_emb,
                query_text=base_query_text,
                retrieval_mode="dense",
            )
            # Branch 2: Hybrid RRF (CV-Only + pgvector/FTS RRF + LLM Scoring, no Tavily).
            hybrid_state, hybrid_match_s = await _invoke_branch(
                graph,
                dry_repo,
                branch_tag="hybrid",
                cv_id=spec.cv_id,
                payload=base_payload,
                embedding=base_emb,
                query_text=base_query_text,
                retrieval_mode="hybrid",
            )
        finally:
            settings.TAVILY_API_KEY = orig_tavily

        # Branch 3: JobRadar Full (GitHub/Jina Enrichment + Hybrid RRF + Tavily Evidence).
        t0 = time.perf_counter()
        enriched = await enrich_profile(extracted, has_linkedin_pdf=False)
        enrichment_s = time.perf_counter() - t0

        full_payload = _profile_to_payload(
            enriched.profile, enriched.enrichment_summary.model_dump()
        )
        full_query_text = build_hybrid_query_text(full_payload)
        t0 = time.perf_counter()
        full_emb = await generate_embedding(
            build_profile_embedding_text(full_payload), task_type=EMBEDDING_TASK_QUERY
        )
        full_embed_s = time.perf_counter() - t0

        full_state, full_match_s = await _invoke_branch(
            graph,
            dry_repo,
            branch_tag="full",
            cv_id=spec.cv_id,
            payload=full_payload,
            embedding=full_emb,
            query_text=full_query_text,
            retrieval_mode="hybrid",
        )

        gh_verified = sum(1 for s in enriched.profile.skills if "github" in s.verified_by)
        gh_new = sum(
            1
            for s in enriched.profile.skills
            if s.verified_by == ["github"]
            and _canonicalize_skill_key(s.name) not in cv_skill_keys
        )
        return build_cv_record(
            spec,
            mode="live",
            dense_matches=join_candidate_metadata(dense_state),
            hybrid_matches=join_candidate_metadata(hybrid_state),
            full_matches=join_candidate_metadata(full_state),
            cv_total_skills=len(extracted.skills),
            full_total_skills=len(enriched.profile.skills),
            github_verified_skills=gh_verified,
            new_github_skills=gh_new,
            latencies={
                "extraction_s": extraction_s,
                "enrichment_s": enrichment_s,
                "dense_embed_s": dense_embed_s,
                "dense_match_s": dense_match_s,
                "hybrid_match_s": hybrid_match_s,
                "full_embed_s": full_embed_s,
                "full_match_s": full_match_s,
            },
            pdf_links=pdf_links,
            base_profile=base_payload,
            full_profile=full_payload,
        )
    finally:
        settings.GEMINI_MODEL_EXTRACTION = orig_extract
        settings.GEMINI_MODEL_MATCHING = orig_match
        settings.TAVILY_API_KEY = orig_tavily
        settings.MATCH_RETRIEVAL_MODE = orig_mode
