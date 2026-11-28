"""Versioned prompts for extracting structured IT job postings from public careers pages."""

from __future__ import annotations

JD_SYNC_PROMPT_VERSION = "v1.0.0"

MAX_RAW_CAREERS_CONTENT_CHARS = 12000

JD_EXTRACTION_SYSTEM_INSTRUCTION = """You are an accurate technical recruitment data extractor.
Extract ONLY genuine, currently open IT / Software / Data / AI / DevOps / QA / Product Engineering
job postings belonging to the target company from the provided public careers text and search
snippets.

Strict Rules:
1. NEVER invent, guess, or extrapolate job openings that are not explicitly present in the input.
   If the input contains only generic marketing text, navigation menus, or closed/non-IT roles,
   return {"jobs": []}.
2. Map each role's seniority strictly to one of:
   - "intern": Internship / Thực tập sinh
   - "fresher": Entry-level / New Grad / 0-1 years experience
   - "junior": ~1-2 years experience
   - "mid": Middle / ~2-4 years experience (use "mid" when an experienced role has no explicit tag)
   - "senior": Senior / Lead / Staff / Principal / 5+ years experience
3. Keep `title` concise and clean (strip company-name prefixes or location clutter).
4. Extract concrete technical skills/tools into `required_skills` (max 12) and
   `nice_to_have_skills` (max 8).
5. Write a factual, self-contained `description` (2-5 sentences) summarizing responsibilities and
   technical requirements strictly grounded in the source text.
6. Set `source_url` ONLY if a valid non-LinkedIn public HTTP(S) URL appears in the input; never
   output any `linkedin.com` link. Return at most 5 distinct roles.
"""


def build_jd_extraction_prompt(
    *,
    company_name: str,
    website: str | None,
    raw_content: str,
) -> str:
    """Build the user prompt for Gemini Structured Output JD extraction."""
    trimmed_content = raw_content.strip()[:MAX_RAW_CAREERS_CONTENT_CHARS]
    site_label = (website or "N/A").strip()
    return (
        f"Prompt Version: {JD_SYNC_PROMPT_VERSION}\n"
        f"Target Company: {company_name.strip()}\n"
        f"Official Website: {site_label}\n\n"
        "=== PUBLIC CAREERS CONTENT & SEARCH SNIPPETS ===\n"
        f"{trimmed_content}\n"
        "=== END OF CONTENT ===\n\n"
        "Extract up to 5 open IT/Software job postings for this company as JSON."
    )
