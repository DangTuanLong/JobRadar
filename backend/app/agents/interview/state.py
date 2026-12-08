"""LangGraph state schemas and deterministic focus-area selectors for AI Mock Interviews."""

from __future__ import annotations

import operator
from collections.abc import Mapping, Sequence
from typing import Annotated, Any, TypedDict

from app.core.exceptions import AppException
from app.schemas.interview import (
    DEFAULT_INTERVIEW_TOTAL_TURNS,
    InterviewSessionResponse,
    InterviewTurnResponse,
)

FALLBACK_TOPICS = ("System Architecture", "Error Handling & Testing", "Performance Optimization")


class InterviewJobContext(TypedDict, total=False):
    """Normalized target job and company context for an interview session."""

    company_name: str
    job_title: str
    job_level: str
    required_skills: list[str]
    missing_skills: list[str]
    job_description: str


class InterviewGraphState(TypedDict, total=False):
    """Shared state across session initialization, turn evaluation, and rubric nodes."""

    session_id: str
    user_id: str
    total_turns: int
    current_turn: int
    candidate_profile: dict[str, Any]
    job_context: InterviewJobContext
    focus_areas: list[str]
    turns_history: list[dict[str, Any]]
    answer_text: str
    input_mode: str
    skip_question_generation: bool
    avoid_questions: list[str]
    planned_questions: list[dict[str, Any]]
    planned_next_question: str | None

    current_target_skill: str
    next_target_skill: str
    follow_up_angle: str
    opening_question: str
    next_question: str
    closing_message: str

    turn_feedback: dict[str, Any]
    overall_score: int
    rubric_breakdown: dict[str, int]
    summary_feedback: dict[str, list[str]]
    is_final_turn: bool
    session_status: str
    warnings: Annotated[list[str], operator.add]


def select_interview_focus_areas(
    profile: Mapping[str, Any],
    job_context: Mapping[str, Any],
    total_turns: int = DEFAULT_INTERVIEW_TOTAL_TURNS,
) -> list[str]:
    """Select focus_areas: ~2 GitHub/project skills + ~2-3 JD missing/required skills."""
    req = [str(s).strip() for s in (job_context.get("required_skills") or []) if str(s).strip()]
    missing = [str(s).strip() for s in (job_context.get("missing_skills") or []) if str(s).strip()]
    req_lower = {s.lower() for s in req}

    gh_verified: list[str] = []
    candidate_skills: list[str] = []
    for item in profile.get("skills") or []:
        if isinstance(item, Mapping):
            name = str(item.get("name") or "").strip()
            if not name:
                continue
            candidate_skills.append(name)
            if "github" in (item.get("verified_by") or []):
                gh_verified.append(name)
        elif item and str(item).strip():
            candidate_skills.append(str(item).strip())

    enrichment = profile.get("enrichment_summary")
    if isinstance(enrichment, Mapping):
        for lang in enrichment.get("github_top_languages") or []:
            if str(lang).strip():
                gh_verified.append(str(lang).strip())

    project_pool = sorted(
        gh_verified + candidate_skills,
        key=lambda s: (s.lower() not in req_lower,),
    )
    chosen: list[str] = []
    seen: set[str] = set()

    def _add_many(candidates: Sequence[str], max_items: int) -> None:
        added = 0
        for raw in candidates:
            clean = raw.strip()
            if not clean or clean.lower() in seen:
                continue
            seen.add(clean.lower())
            chosen.append(clean)
            added += 1
            if added >= max_items or len(chosen) >= total_turns:
                break

    project_quota = min(2, max(1, total_turns // 2))
    _add_many(project_pool, project_quota)
    _add_many(missing, total_turns - len(chosen))
    _add_many(req, total_turns - len(chosen))
    _add_many(candidate_skills, total_turns - len(chosen))
    _add_many(FALLBACK_TOPICS, total_turns - len(chosen))
    return chosen[:total_turns]


def pick_next_unasked_skill(
    focus_areas: Sequence[str],
    turns_history: Sequence[Mapping[str, Any]],
    current_skill: str | None = None,
) -> str:
    """Pick the next skill from focus_areas not yet asked in prior interviewer turns."""
    asked = {
        str(t.get("target_skill") or "").strip().lower()
        for t in turns_history
        if t.get("role") == "interviewer" and t.get("target_skill")
    }
    if current_skill:
        asked.add(current_skill.strip().lower())

    for skill in focus_areas:
        if skill.strip() and skill.strip().lower() not in asked:
            return skill.strip()
    return focus_areas[-1].strip() if focus_areas else FALLBACK_TOPICS[0]


def extract_job_context(
    session_row: Mapping[str, Any],
    missing_skills: list[str] | None = None,
) -> InterviewJobContext:
    """Extract normalized InterviewJobContext from a session/job_postings join row."""
    posting = session_row.get("job_postings")
    jp = posting if isinstance(posting, Mapping) else {}
    company = jp.get("companies") if isinstance(jp.get("companies"), Mapping) else {}
    return {
        "company_name": str(company.get("name") or "Công ty công nghệ"),
        "job_title": str(jp.get("title") or "Software Engineer"),
        "job_level": str(jp.get("level") or "junior"),
        "required_skills": [str(s) for s in (jp.get("required_skills") or [])],
        "missing_skills": [str(s) for s in (missing_skills or [])],
        "job_description": str(jp.get("description") or ""),
    }


def match_active_session_for_target(
    active_sessions: Sequence[Mapping[str, Any]],
    *,
    match_id: str | None,
    job_posting_id: str | None,
    company_id: str | None = None,
) -> dict[str, Any] | None:
    """Find the most recent active session matching match_id, job_posting_id, or company_id."""
    if match_id:
        for row in active_sessions:
            if str(row.get("match_id") or "") == match_id:
                return dict(row)
    if job_posting_id:
        for row in active_sessions:
            if str(row.get("job_posting_id") or "") == job_posting_id:
                return dict(row)
    if company_id:
        for row in active_sessions:
            jp = row.get("job_postings") if isinstance(row.get("job_postings"), Mapping) else {}
            comp = jp.get("companies") if isinstance(jp.get("companies"), Mapping) else {}
            if str(comp.get("id") or "") == company_id:
                return dict(row)
    return None


async def resume_or_cleanup_active_session(
    interview_repo: Any,
    user_id: str,
    *,
    match_id: str | None,
    job_posting_id: str | None,
    company_id: str | None,
    jp_meta: Mapping[str, Any],
    force_new: bool,
) -> InterviewSessionResponse | None:
    """Resume active session with non-empty turns, or mark stale/forced sessions ABANDONED."""
    list_active = getattr(interview_repo, "list_active_sessions_for_user", None)
    active_rows = list(await list_active(user_id)) if callable(list_active) else []
    if force_new:
        remaining = list(active_rows)
        while (
            hit := match_active_session_for_target(
                remaining, match_id=match_id, job_posting_id=job_posting_id, company_id=company_id
            )
        ) is not None:
            hit_id = str(hit["id"])
            await interview_repo.update_session_for_user(hit_id, user_id, {"status": "ABANDONED"})
            remaining = [row for row in remaining if str(row.get("id") or "") != hit_id]
        return None

    existing = match_active_session_for_target(
        active_rows, match_id=match_id, job_posting_id=job_posting_id, company_id=company_id
    )
    if existing is None:
        return None
    existing_id = str(existing["id"])
    existing_turns = await interview_repo.list_turns_for_session(existing_id, user_id)
    if not existing_turns:
        await interview_repo.update_session_for_user(existing_id, user_id, {"status": "ABANDONED"})
        return None
    if match_id and str(existing.get("match_id") or "") != match_id:
        await interview_repo.update_session_for_user(existing_id, user_id, {"match_id": match_id})
        existing = {**existing, "match_id": match_id}
    if not existing.get("job_postings"):
        existing = {**existing, "job_postings": dict(jp_meta)}
    return to_session_response(existing, existing_turns)


async def resolve_interview_target(
    *,
    match_repo: Any,
    profile_repo: Any,
    interview_repo: Any,
    user_id: str,
    match_id: str | None,
    job_posting_id: str | None,
) -> tuple[dict[str, Any], str | None, str | None, str | None, InterviewJobContext]:
    """Resolve candidate profile, canonical target IDs, and InterviewJobContext."""
    if match_id:
        match_row = await match_repo.get_match_detail_for_user(match_id, user_id)
        if match_row is None:
            raise AppException(404, "MATCH_NOT_FOUND", "Match result not found.")
        profile = match_row.get("candidate_profiles")
        if not isinstance(profile, Mapping):
            raise AppException(404, "PROFILE_NOT_FOUND", "Candidate profile not found.")
        jp = match_row.get("job_postings")
        jp_dict = jp if isinstance(jp, dict) else {}
        comp = match_row.get("companies")
        comp_dict = comp if isinstance(comp, dict) else {}
        resolved_jp_id = str(match_row.get("job_posting_id") or jp_dict.get("id") or "") or None
        resolved_comp_id = (
            str(match_row.get("company_id") or comp_dict.get("id") or "") or None
        )
        ctx = extract_job_context(
            {"job_postings": {**jp_dict, "companies": comp_dict}},
            missing_skills=list(match_row.get("missing_skills") or []),
        )
        return dict(profile), match_id, resolved_jp_id, resolved_comp_id, ctx

    if not job_posting_id:
        raise AppException(400, "MISSING_INTERVIEW_TARGET", "Target match or JD is required.")
    profile_row = await profile_repo.get_latest_profile(user_id)
    if profile_row is None:
        raise AppException(404, "PROFILE_NOT_FOUND", "Candidate profile not found.")
    jp_row = await interview_repo.get_job_posting_with_company(job_posting_id)
    if jp_row is None:
        raise AppException(404, "JOB_POSTING_NOT_FOUND", "Job posting not found.")
    comp_row = jp_row.get("companies") if isinstance(jp_row.get("companies"), Mapping) else {}
    resolved_comp_id = str(jp_row.get("company_id") or comp_row.get("id") or "") or None
    job_ctx = extract_job_context({"job_postings": jp_row})
    return dict(profile_row), None, job_posting_id, resolved_comp_id, job_ctx


def to_session_response(
    session_row: Mapping[str, Any],
    turns: list[dict[str, Any]],
) -> InterviewSessionResponse:
    """Convert raw Supabase session + turns dicts into InterviewSessionResponse DTO."""
    ctx = extract_job_context(session_row)
    payload = {
        **dict(session_row),
        "company_name": ctx.get("company_name"),
        "job_title": ctx.get("job_title"),
        "turns": [InterviewTurnResponse.model_validate(t) for t in turns],
    }
    return InterviewSessionResponse.model_validate(payload)
