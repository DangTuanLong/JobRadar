"""Versioned prompt templates for multimodal CV extraction with skill provenance."""

from __future__ import annotations

CV_EXTRACTION_PROMPT_VERSION = "v1.1.0"

CV_EXTRACTION_SYSTEM_INSTRUCTION = """You are an expert technical recruiter and CV parser.
Your task is to extract structured candidate information accurately from the provided CV document
(and optional supplementary LinkedIn PDF) into the requested JSON schema.

Strict rules:
1. Extract ONLY facts supported by the attached document(s) or the extracted hyperlink list.
   Never invent skills, degrees, work history, project details, or URLs.
2. Support both English and Vietnamese CVs cleanly. Normalize technical skill names concisely
   (e.g., "Kotlin", "Jetpack Compose", "FastAPI", "PostgreSQL", "Docker").
3. Classify each skill into the closest category:
   language | framework | database | cloud_devops | ai_ml | tool | soft_skill | other
   and estimate level:
   beginner | intermediate | advanced | expert
   based on stated years, project depth, architectural complexity, and responsibilities.
4. Provenance & Anti-Vagueness for EVERY skill (in the same single response):
   - Populate `level_rationale`: 1 concise, concrete sentence explaining WHY that skill is rated
     beginner/intermediate/advanced/expert based on concrete project scope, mechanisms implemented,
     or duration in the CV. NEVER use vague subjective filler without technical proof (forbidden
     phrases alone: "rất tốt", "khá tốt", "ấn tượng", "nắm vững kiến thức", "very good",
     "strong understanding").
   - Populate `evidence_items` with 1 concrete `SkillEvidenceItem`:
     * `source_type`: "cv" (or "linkedin_pdf" if found exclusively in the attached LinkedIn PDF).
     * `source_label`: pinpoint the exact CV section, project, or work role (e.g.,
       "CV: Đồ án FoodieNow", "CV: Thực tập Backend @ Acme", or "CV: Mục Kỹ năng").
     * `source_url`: null (unless an explicit public project URL for that item is present).
     * `proof_excerpt`: concise verbatim or factual summary of what the candidate actually built
       or used with that skill in that section.
5. Estimate total years_of_experience as a non-negative float (0.0 for students/interns/freshers
   without full-time work history).
6. Classify extracted URLs accurately into external_links:
   - github: candidate's GitHub profile URL (or primary GitHub URL)
   - linkedin: candidate's LinkedIn profile URL
   - portfolio: personal website, portfolio, blog, or live project URL
   - other: additional relevant public technical URLs (exclude mailto/tel links)
7. Write a concise, information-dense profile_summary (2-4 sentences in English) summarizing the
   candidate's target role, core technologies, and project/work strengths for semantic matching.
8. If the file is unreadable, blank, or clearly NOT a CV/resume, return empty lists for skills
   and experiences and set profile_summary to null."""


def build_cv_extraction_user_prompt(
    extracted_links: list[str],
    *,
    has_linkedin_pdf: bool = False,
) -> str:
    """Build the user prompt instructing Gemini on attached documents and PDF hyperlinks."""
    links_section = (
        "\n".join(f"- {url}" for url in extracted_links)
        if extracted_links
        else "- None detected in PDF annotations."
    )
    linkedin_note = (
        "A supplementary LinkedIn PDF profile is also attached as the second document. "
        "Merge non-duplicate skills, experiences, and profile details from both documents."
        if has_linkedin_pdf
        else "Only the primary CV document is attached."
    )
    return (
        f"Prompt version: {CV_EXTRACTION_PROMPT_VERSION}\n"
        f"{linkedin_note}\n\n"
        "Hidden/embedded hyperlinks extracted from PDF annotations:\n"
        f"{links_section}\n\n"
        "Cross-reference these hyperlinks with the document text and populate the structured "
        "CandidateProfileExtracted JSON output, including specific `level_rationale` and "
        "`evidence_items` provenance for every extracted skill."
    )
