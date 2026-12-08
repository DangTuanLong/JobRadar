"""Async repository for interview_sessions and interview_turns via Supabase REST SDK."""

from __future__ import annotations

from typing import Any

from supabase import Client

from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.db.supabase_client import execute_supabase_query, get_supabase_client

logger = get_logger(__name__)

TABLE_INTERVIEW_SESSIONS = "interview_sessions"
TABLE_INTERVIEW_TURNS = "interview_turns"
TABLE_JOB_POSTINGS = "job_postings"

SESSION_SELECT_WITH_RELATIONS = (
    "*, "
    "job_postings(id, title, level, required_skills, nice_to_have_skills, description, "
    "companies(id, name, website, industry, tech_stack))"
)


class InterviewRepository:
    """Data access layer for stateful AI Mock Interview sessions and turns."""

    def __init__(self, client: Client | None = None) -> None:
        self._client = client

    @property
    def client(self) -> Client:
        return self._client if self._client is not None else get_supabase_client()

    async def create_session(
        self,
        *,
        user_id: str,
        profile_id: str,
        match_id: str | None,
        job_posting_id: str | None,
        total_turns: int,
        focus_areas: list[str],
    ) -> dict[str, Any]:
        """Insert a new IN_PROGRESS interview session owned by user_id."""
        payload: dict[str, Any] = {
            "user_id": user_id,
            "profile_id": profile_id,
            "match_id": match_id,
            "job_posting_id": job_posting_id,
            "status": "IN_PROGRESS",
            "total_turns": total_turns,
            "current_turn": 1,
            "focus_areas": focus_areas,
        }
        response = await execute_supabase_query(
            "create_interview_session",
            lambda: self.client.table(TABLE_INTERVIEW_SESSIONS).insert(payload).execute(),
        )
        rows = list(response.data or [])
        if not rows:
            logger.error("create_interview_session returned no rows for user_id=%s", user_id)
            raise AppException(
                status_code=500,
                code="DB_INSERT_FAILED",
                message="Failed to create interview session.",
            )
        return dict(rows[0])

    async def get_session_for_user(
        self,
        session_id: str,
        user_id: str,
    ) -> dict[str, Any] | None:
        """Fetch an interview session (with target JD & company) only if owned by user_id."""
        response = await execute_supabase_query(
            "get_interview_session_for_user",
            lambda: (
                self.client.table(TABLE_INTERVIEW_SESSIONS)
                .select(SESSION_SELECT_WITH_RELATIONS)
                .eq("id", session_id)
                .eq("user_id", user_id)
                .limit(1)
                .execute()
            ),
        )
        rows = list(response.data or [])
        return dict(rows[0]) if rows else None

    async def update_session_for_user(
        self,
        session_id: str,
        user_id: str,
        updates: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Update mutable progress/evaluation columns on an owned interview session."""
        if not updates:
            return await self.get_session_for_user(session_id, user_id)

        response = await execute_supabase_query(
            "update_interview_session",
            lambda: (
                self.client.table(TABLE_INTERVIEW_SESSIONS)
                .update(updates)
                .eq("id", session_id)
                .eq("user_id", user_id)
                .execute()
            ),
        )
        rows = list(response.data or [])
        return dict(rows[0]) if rows else None

    async def create_turn(
        self,
        *,
        session_id: str,
        turn_number: int,
        role: str,
        content: str,
        target_skill: str | None = None,
        turn_feedback: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Insert a single interviewer or candidate turn record."""
        payload: dict[str, Any] = {
            "session_id": session_id,
            "turn_number": turn_number,
            "role": role,
            "content": content,
            "target_skill": target_skill,
            "turn_feedback": turn_feedback,
        }
        response = await execute_supabase_query(
            "create_interview_turn",
            lambda: (
                self.client.table(TABLE_INTERVIEW_TURNS)
                .upsert(payload, on_conflict="session_id,turn_number,role")
                .execute()
            ),
        )
        rows = list(response.data or [])
        if not rows:
            logger.error("create_interview_turn returned no rows for session_id=%s", session_id)
            raise AppException(
                status_code=500,
                code="DB_INSERT_FAILED",
                message="Failed to persist interview turn.",
            )
        return dict(rows[0])

    async def list_turns_for_session(
        self,
        session_id: str,
        user_id: str,
    ) -> list[dict[str, Any]]:
        """List all turns ordered chronologically after verifying session ownership."""
        session = await self.get_session_for_user(session_id, user_id)
        if session is None:
            return []

        response = await execute_supabase_query(
            "list_interview_turns",
            lambda: (
                self.client.table(TABLE_INTERVIEW_TURNS)
                .select("*")
                .eq("session_id", session_id)
                .order("turn_number", desc=False)
                .order("created_at", desc=False)
                .execute()
            ),
        )
        return [dict(item) for item in (response.data or [])]

    async def list_active_sessions_for_user(
        self,
        user_id: str,
        *,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """List IN_PROGRESS sessions for user_id ordered by most recently created."""
        response = await execute_supabase_query(
            "list_active_interview_sessions",
            lambda: (
                self.client.table(TABLE_INTERVIEW_SESSIONS)
                .select(SESSION_SELECT_WITH_RELATIONS)
                .eq("user_id", user_id)
                .eq("status", "IN_PROGRESS")
                .order("created_at", desc=True)
                .limit(limit)
                .execute()
            ),
        )
        return [dict(item) for item in (response.data or [])]

    async def get_job_posting_with_company(
        self,
        job_posting_id: str,
    ) -> dict[str, Any] | None:
        """Fetch an active job posting with its company metadata for standalone interview init."""
        select_query = (
            "id, company_id, title, level, required_skills, nice_to_have_skills, description, "
            "is_active, companies(id, name, website, industry, tech_stack)"
        )
        response = await execute_supabase_query(
            "get_job_posting_for_interview",
            lambda: (
                self.client.table(TABLE_JOB_POSTINGS)
                .select(select_query)
                .eq("id", job_posting_id)
                .limit(1)
                .execute()
            ),
        )
        rows = list(response.data or [])
        return dict(rows[0]) if rows else None
