"""Legitimate public JD collector using Jina Reader, bounded Tavily search, and Gemini."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import httpx
from google import genai
from google.genai import types
from pydantic import ValidationError

from app.agents.tools.tavily_client import TAVILY_SEARCH_URL, USER_AGENT_HEADER
from app.core.config import settings
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.prompts.jd_sync_prompt import (
    JD_EXTRACTION_SYSTEM_INSTRUCTION,
    build_jd_extraction_prompt,
)
from app.schemas.job_sync import ExtractedJobPostingItem, LLMExtractedJobBatch
from app.services.enrichment.jina_client import JINA_READER_BASE, validate_safe_public_url
from app.services.gemini_client import (
    build_thinking_config,
    call_gemini_with_fallback,
    get_gemini_client,
)

logger = get_logger(__name__)

COLLECTOR_HTTP_TIMEOUT_SECONDS = 10.0
JINA_CAREERS_MAX_CHARS = 8000
TAVILY_SYNC_MAX_RESULTS = 3
TAVILY_SYNC_SNIPPET_CHARS = 600
MAX_EXTRACTED_JDS_PER_COMPANY = 5
MIN_COMBINED_CORPUS_CHARS = 40
BLOCKED_TAVILY_DOMAINS = ["linkedin.com", "www.linkedin.com"]


def _clean_skill_list(skills: list[str], *, limit: int) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in skills:
        item = " ".join(str(raw or "").strip().split())
        if not item or item.lower() in seen:
            continue
        seen.add(item.lower())
        cleaned.append(item)
        if len(cleaned) >= limit:
            break
    return cleaned


def _parse_extracted_batch(response: object) -> LLMExtractedJobBatch:
    parsed = getattr(response, "parsed", None)
    if isinstance(parsed, LLMExtractedJobBatch):
        return parsed
    if isinstance(parsed, dict):
        return LLMExtractedJobBatch.model_validate(parsed)
    raw_text = getattr(response, "text", None)
    if isinstance(raw_text, str) and raw_text.strip():
        return LLMExtractedJobBatch.model_validate_json(raw_text)
    raise ValueError("Gemini JD extraction response contained neither parsed object nor JSON text.")


def sanitize_extracted_jobs(
    raw_jobs: list[ExtractedJobPostingItem],
    *,
    default_source_url: str | None,
) -> list[ExtractedJobPostingItem]:
    """Deduplicate extracted JDs in-batch and strip any unsafe or LinkedIn URLs."""
    safe_default: str | None = None
    if default_source_url:
        ok, norm = validate_safe_public_url(default_source_url)
        if ok:
            safe_default = norm

    sanitized: list[ExtractedJobPostingItem] = []
    seen_keys: set[tuple[str, str]] = set()
    for item in raw_jobs:
        clean_title = " ".join(item.title.strip().split())
        clean_desc = " ".join(item.description.strip().split())
        if len(clean_title) < 2 or len(clean_desc) < 10:
            continue

        dedup_key = (clean_title.lower(), item.level)
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        resolved_url = safe_default
        if item.source_url:
            is_safe, normalized = validate_safe_public_url(item.source_url)
            if is_safe:
                resolved_url = normalized
            else:
                logger.warning(
                    "Stripped unsafe JD source_url '%s': %s", item.source_url, normalized
                )

        sanitized.append(
            ExtractedJobPostingItem(
                title=clean_title,
                level=item.level,
                required_skills=_clean_skill_list(item.required_skills, limit=12),
                nice_to_have_skills=_clean_skill_list(item.nice_to_have_skills, limit=8),
                description=clean_desc,
                source_url=resolved_url,
            )
        )
        if len(sanitized) >= MAX_EXTRACTED_JDS_PER_COMPANY:
            break

    return sanitized


class JdCollectorService:
    """Fetches public careers pages and extracts structured IT job postings."""

    def __init__(
        self,
        *,
        http_client: httpx.AsyncClient | None = None,
        gemini_client: genai.Client | None = None,
        timeout_seconds: float = COLLECTOR_HTTP_TIMEOUT_SECONDS,
    ) -> None:
        self._http_client = http_client
        self._gemini_client = gemini_client
        self._timeout_seconds = timeout_seconds

    async def _fetch_jina_markdown(
        self,
        client: httpx.AsyncClient,
        raw_url: str,
    ) -> tuple[str | None, str]:
        is_safe, norm_or_err = validate_safe_public_url(raw_url)
        if not is_safe:
            logger.warning("Blocked unsafe careers URL '%s': %s", raw_url, norm_or_err)
            return None, ""

        response = await client.get(
            f"{JINA_READER_BASE}{norm_or_err}",
            headers={"Accept": "text/markdown", "User-Agent": USER_AGENT_HEADER},
        )
        if response.status_code != 200:
            return norm_or_err, ""
        return norm_or_err, response.text.strip()[:JINA_CAREERS_MAX_CHARS]

    async def _fetch_careers_corpus(
        self,
        client: httpx.AsyncClient,
        website: str | None,
    ) -> tuple[str | None, str]:
        if not website or not website.strip():
            return None, ""

        is_safe, base_url_or_err = validate_safe_public_url(website)
        if not is_safe:
            logger.warning("Skipping unsafe company website '%s': %s", website, base_url_or_err)
            return None, ""

        careers_candidate = f"{base_url_or_err.rstrip('/')}/careers"
        careers_url, markdown = await self._fetch_jina_markdown(client, careers_candidate)
        if markdown:
            return careers_url, markdown

        root_url, root_markdown = await self._fetch_jina_markdown(client, base_url_or_err)
        return root_url or base_url_or_err, root_markdown

    async def _fetch_tavily_snippets(
        self,
        client: httpx.AsyncClient,
        company_name: str,
    ) -> str:
        api_key = settings.TAVILY_API_KEY.strip()
        if not api_key:
            return ""

        query = f'"{company_name.strip()}" careers hiring software developer Vietnam'
        payload: dict[str, Any] = {
            "api_key": api_key,
            "query": query,
            "search_depth": "basic",
            "max_results": TAVILY_SYNC_MAX_RESULTS,
            "include_answer": False,
            "exclude_domains": BLOCKED_TAVILY_DOMAINS,
        }
        try:
            resp = await client.post(
                TAVILY_SEARCH_URL,
                json=payload,
                headers={"Content-Type": "application/json", "User-Agent": USER_AGENT_HEADER},
            )
            if resp.status_code != 200:
                logger.warning(
                    "Tavily JD query returned HTTP %d for '%s'.", resp.status_code, company_name
                )
                return ""
            results = resp.json().get("results")
        except (httpx.TimeoutException, httpx.HTTPError, ValueError) as exc:
            logger.warning("Tavily JD query failed for '%s': %s", company_name, exc)
            return ""

        if not isinstance(results, list):
            return ""

        snippets: list[str] = []
        for item in results:
            if not isinstance(item, dict):
                continue
            is_safe, safe_url = validate_safe_public_url(str(item.get("url") or ""))
            if not is_safe:
                continue
            title = " ".join(str(item.get("title") or "").split())
            content = " ".join(str(item.get("content") or "").split())[:TAVILY_SYNC_SNIPPET_CHARS]
            if content:
                snippets.append(f"Source: {safe_url}\nTitle: {title}\nSnippet: {content}")
        return "\n\n".join(snippets)

    async def collect_company_jobs(
        self,
        company: Mapping[str, Any],
    ) -> list[ExtractedJobPostingItem]:
        """Collect and extract structured open IT JDs for a single company."""
        company_name = str(company.get("name") or "").strip()
        if not company_name:
            return []

        website = str(company.get("website") or "").strip() or None
        owns_http = self._http_client is None
        http = (
            self._http_client
            if self._http_client is not None
            else httpx.AsyncClient(timeout=self._timeout_seconds)
        )
        try:
            source_url, careers_md = await self._fetch_careers_corpus(http, website)
            tavily_text = await self._fetch_tavily_snippets(http, company_name)
        finally:
            if owns_http:
                await http.aclose()

        combined = "\n\n".join(part for part in (careers_md, tavily_text) if part).strip()
        if len(combined) < MIN_COMBINED_CORPUS_CHARS:
            logger.info("No sufficient public JD text found for company='%s'.", company_name)
            return []

        prompt = build_jd_extraction_prompt(
            company_name=company_name,
            website=source_url or website,
            raw_content=combined,
        )
        gemini = self._gemini_client or get_gemini_client()

        async def _call(model: str) -> Any:
            thinking = build_thinking_config(model, settings.GEMINI_EXTRACTION_THINKING_LEVEL)
            cfg = types.GenerateContentConfig(
                system_instruction=JD_EXTRACTION_SYSTEM_INSTRUCTION,
                response_mime_type="application/json",
                response_schema=LLMExtractedJobBatch,
                thinking_config=thinking,
            )
            return await gemini.aio.models.generate_content(
                model=model,
                contents=prompt,
                config=cfg,
            )

        response = await call_gemini_with_fallback(
            "jd_sync_extraction",
            _call,
            primary_model=settings.GEMINI_MODEL_EXTRACTION,
            fallback_model=settings.GEMINI_MODEL_FALLBACK,
            timeout_seconds=settings.GEMINI_EXTRACTION_TIMEOUT_SECONDS,
        )
        try:
            batch = _parse_extracted_batch(response)
        except (ValidationError, ValueError) as exc:
            raise AppException(
                status_code=502,
                code="JD_EXTRACTION_PARSE_FAILED",
                message=f"Failed to parse extracted JDs for {company_name}.",
            ) from exc

        return sanitize_extracted_jobs(batch.jobs, default_source_url=source_url)
