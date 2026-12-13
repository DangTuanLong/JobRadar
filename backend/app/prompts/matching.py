"""Versioned prompt templates for 2-way evidence-backed hybrid job matching evaluation."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.core.constants import (
    MATCH_EXPLAIN_MAX_KEY_CLAIMS,
    MATCH_EXPLAIN_MAX_MATCHED_SKILLS,
    MATCH_EXPLAIN_MAX_MISSING_SKILLS,
    MATCH_EXPLAIN_MIN_KEY_CLAIMS,
)
from app.services.explainability.evidence_inventory import (
    EvidenceAnchor,
    build_candidate_anchors,
    build_company_anchors,
    normalize_text,
    truncate_text,
)

MATCHING_PROMPT_VERSION = "v1.2.0"

_MAX_DESCRIPTION_CHARS = 500
_MAX_EXPERIENCES_IN_PROMPT = 6
_ANCHOR_EXCERPT_CHARS = 150

MATCHING_SYSTEM_INSTRUCTION = f"""You are a senior IT technical recruiter and career advisor.
Your job is to evaluate how well a candidate matches each retrieved IT job posting and produce
transparent, Two-Way Evidence-Grounded scoring in the exact requested JSON schema.

Scoring rubric (0-100 integer per pillar):
1. skills (weight 50%): Overlap with required_skills and nice_to_have_skills.
   Give HIGHER confidence and weight to skills verified by "github" (proven public code)
   compared to CV-only claims.
2. experience (weight 25%): Alignment between the candidate's years_of_experience / role history
   and the job's level (intern, fresher, junior, mid, senior).
3. projects (weight 25%): Relevance of the candidate's projects, GitHub repositories, and portfolio
   to the company's domain, tech stack, and verified web research.

Strict Anti-Hallucination & Two-Way Attribution Rules (100% Mandatory, Vietnamese Prose):
- Copy job_posting_id and company_id VERBATIM from the provided candidate list. NEVER invent IDs.
- Evaluate ONLY the provided job postings; return one evaluation item per provided job_posting_id.
- NEVER invent repositories, projects, URLs, salaries, or company facts outside the provided
  [CANDIDATE EVIDENCE INVENTORY] and each job's [COMPANY/JD EVIDENCE ANCHORS].
- Write ALL natural-language explanations (`reasoning`, `pillar_explanations`, `skill_assessments`,
  `key_claims`) in clear, natural, concrete Vietnamese (keep technical terms & repo names intact).
- STRICT ANTI-VAGUENESS: NEVER write generic subjective filler ("rất tốt", "khá tốt", "khá ổn",
  "phù hợp cao", "rất phù hợp", "ấn tượng", "có kinh nghiệm") without naming concrete technical
  mechanisms, architectures, repositories/projects, or quantitative details.
- For `pillar_explanations` (`skills`, `experience`, `projects`):
  * `positive_factors`: 1-2 sentences citing specific candidate proofs vs JD/company context.
  * `limiting_factors`: 1 concise sentence naming concrete gaps/constraints (or null if none).
  * `source_tags`: 2-4 exact source labels/anchor IDs used (e.g., "GitHub: FoodieNow", "JD-REQ").
- TOKEN BUDGET FOR `skill_assessments`: Include at most {MATCH_EXPLAIN_MAX_MATCHED_SKILLS} most
  important `"matched"` skills and at most {MATCH_EXPLAIN_MAX_MISSING_SKILLS} most important
  `"missing"` skills per job posting (1-2 concise sentences per proof/rationale field):
  * Cite exact `candidate_anchor_id` (e.g., "GH-REPO-1", "CV-EXP-1", or "NONE" for missing) and
    `company_anchor_id` (e.g., "JD-REQ", "JD-NICE", "JD-DESC", "COMP-STACK", "WEB-1").
  * For `"missing"` skills, set `candidate_source_type="none"` and state clearly that no proof was
    found in CV/GitHub.
- For `key_claims`: Provide {MATCH_EXPLAIN_MIN_KEY_CLAIMS}-{MATCH_EXPLAIN_MAX_KEY_CLAIMS} concise
  technical claims, each pairing `candidate_cite` and `company_cite` from real anchors."""


def _render_anchor_lines(anchors: Sequence[EvidenceAnchor]) -> str:
    if not anchors:
        return "  (none)"
    return "\n".join(
        f"  - [{a.anchor_id}] {a.source_label} | {a.source_url or '-'} | "
        f"{truncate_text(normalize_text(a.excerpt), _ANCHOR_EXCERPT_CHARS)}"
        for a in anchors
    )


def _format_candidate_profile(profile: Mapping[str, Any]) -> str:
    lines: list[str] = []
    if profile.get("full_name"):
        lines.append(f"Candidate: {profile['full_name']}")
    if profile.get("headline"):
        lines.append(f"Headline: {profile['headline']}")
    lines.append(f"Years of Experience: {profile.get('years_of_experience', 0.0)}")

    github_verified: list[str] = []
    other_skills: list[str] = []
    for item in profile.get("skills") or []:
        if not isinstance(item, Mapping) or not item.get("name"):
            continue
        verified_by = item.get("verified_by") or []
        ev_items = item.get("evidence_items") or []
        top_ref = ""
        if isinstance(ev_items, list) and ev_items and isinstance(ev_items[0], Mapping):
            top_ref = f" -> {ev_items[0].get('source_label', '')}"
        label = f"{item['name']} ({item.get('level', 'intermediate')}){top_ref}"
        if "github" in verified_by:
            github_verified.append(f"{label} [verified: {', '.join(verified_by)}]")
        else:
            sources = ", ".join(verified_by) if verified_by else "cv"
            other_skills.append(f"{label} [{sources}]")

    if github_verified:
        lines.append(f"GitHub-Verified Skills (High Trust): {'; '.join(github_verified)}")
    if other_skills:
        lines.append(f"Other Declared Skills: {'; '.join(other_skills)}")

    experiences = list(profile.get("experiences") or [])[:_MAX_EXPERIENCES_IN_PROMPT]
    exp_lines: list[str] = []
    for exp in experiences:
        if not isinstance(exp, Mapping):
            continue
        title = exp.get("title") or "Untitled"
        org = exp.get("organization")
        techs = ", ".join(exp.get("technologies") or [])
        entry = f"{title} ({org})" if org else str(title)
        if techs:
            entry = f"{entry} - Tech: {techs}"
        exp_lines.append(entry)
    if exp_lines:
        lines.append("Projects & Experience: " + "; ".join(exp_lines))

    if profile.get("profile_summary"):
        lines.append(f"Summary: {profile['profile_summary']}")

    cand_anchors = build_candidate_anchors(profile)
    lines.append("[CANDIDATE EVIDENCE INVENTORY]:\n" + _render_anchor_lines(cand_anchors))
    return "\n".join(lines)


def _format_job_candidates(
    candidates: list[dict[str, Any]],
    web_research: dict[str, list[dict[str, str]]],
) -> str:
    blocks: list[str] = []
    for idx, job in enumerate(candidates, start=1):
        company_id = str(job.get("company_id", ""))
        job_posting_id = str(job.get("job_posting_id", ""))
        req_skills = ", ".join(job.get("required_skills") or [])
        nice_skills = ", ".join(job.get("nice_to_have_skills") or [])
        tech_stack = ", ".join(job.get("company_tech_stack") or [])
        desc = str(job.get("job_description") or "")[:_MAX_DESCRIPTION_CHARS]
        similarity = float(job.get("similarity") or 0.0)
        snippets = web_research.get(company_id) or []
        comp_anchors = build_company_anchors(job, snippets)

        lines = [
            f"### Candidate #{idx}",
            f"- job_posting_id: {job_posting_id}",
            f"- company_id: {company_id}",
            f"- company_name: {job.get('company_name', 'Unknown')}",
            (
                f"- industry: {job.get('company_industry', '')} | "
                f"location: {job.get('company_location', '')}"
            ),
            f"- job_title: {job.get('job_title', '')} | level: {job.get('job_level', '')}",
            f"- vector_similarity: {similarity:.3f}",
            f"- required_skills: {req_skills}",
            f"- nice_to_have_skills: {nice_skills}",
            f"- company_tech_stack: {tech_stack}",
            f"- job_description: {desc}",
            "- [COMPANY/JD EVIDENCE ANCHORS]:\n" + _render_anchor_lines(comp_anchors),
        ]
        blocks.append("\n".join(lines))

    return "\n\n".join(blocks)


def build_matching_user_prompt(
    profile: dict[str, Any],
    candidates: list[dict[str, Any]],
    web_research: dict[str, list[dict[str, str]]],
) -> str:
    """Build the evaluation prompt combining candidate profile, JDs, and 2-way evidence anchors."""
    profile_block = _format_candidate_profile(profile)
    candidates_block = _format_job_candidates(candidates, web_research)
    return (
        f"Prompt version: {MATCHING_PROMPT_VERSION}\n\n"
        "## CANDIDATE PROFILE\n"
        f"{profile_block}\n\n"
        "## RETRIEVED JOB POSTINGS\n"
        f"{candidates_block}\n\n"
        "Evaluate each retrieved job posting above and return the LLMMatchBatchResponse JSON."
    )
