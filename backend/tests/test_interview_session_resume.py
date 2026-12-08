"""Unit & API tests for persistent Mock Interview session resumption and abandonment."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import httpx
import pytest

from app.api.v1.interviews import get_interview_service
from app.core.security import AuthenticatedUser, get_current_user
from app.main import app
from app.schemas.interview import (
    LLMFinalEvaluationOutput,
    LLMOpeningQuestionOutput,
    LLMTurnPlanOutput,
    RubricBreakdown,
    SummaryFeedback,
    TurnFeedback,
)
from app.services.interview_service import InterviewService


class ResumableMemoryInterviewRepo:
    """In-memory interview repository modeling Supabase list_active_sessions_for_user."""

    def __init__(self) -> None:
        self.sessions: dict[str, dict[str, Any]] = {}
        self.turns: list[dict[str, Any]] = []
        self.matches: dict[str, dict[str, Any]] = {}

    async def create_session(self, **kwargs: Any) -> dict[str, Any]:
        sid = str(uuid4())
        jp_id = kwargs.get("job_posting_id")
        row = {
            "id": sid,
            "status": "IN_PROGRESS",
            "current_turn": 1,
            "overall_score": None,
            "rubric_breakdown": None,
            "summary_feedback": None,
            "job_postings": self._jp_meta_for(jp_id),
            **kwargs,
        }
        self.sessions[sid] = row
        return dict(row)

    def _jp_meta_for(self, jp_id: str | None) -> dict[str, Any]:
        for match in self.matches.values():
            if match.get("job_posting_id") == jp_id:
                return {**match["job_postings"], "companies": match["companies"]}
        return {}

    async def get_session_for_user(self, session_id: str, user_id: str) -> dict[str, Any] | None:
        row = self.sessions.get(session_id)
        return dict(row) if row is not None and row["user_id"] == user_id else None

    async def list_active_sessions_for_user(
        self, user_id: str, *, limit: int = 10
    ) -> list[dict[str, Any]]:
        active = [
            dict(row)
            for row in reversed(list(self.sessions.values()))
            if row["user_id"] == user_id and row["status"] == "IN_PROGRESS"
        ]
        return active[:limit]

    async def update_session_for_user(
        self, session_id: str, user_id: str, updates: dict[str, Any]
    ) -> dict[str, Any] | None:
        row = self.sessions.get(session_id)
        if row is None or row["user_id"] != user_id:
            return None
        row.update(updates)
        return dict(row)

    async def create_turn(self, **kwargs: Any) -> dict[str, Any]:
        for existing in self.turns:
            if (
                existing["session_id"] == kwargs["session_id"]
                and existing["turn_number"] == kwargs["turn_number"]
                and existing["role"] == kwargs["role"]
            ):
                existing.update(kwargs)
                return dict(existing)
        record = {"id": str(uuid4()), **kwargs}
        self.turns.append(record)
        return dict(record)

    async def list_turns_for_session(self, session_id: str, user_id: str) -> list[dict[str, Any]]:
        if await self.get_session_for_user(session_id, user_id) is None:
            return []
        return [dict(t) for t in self.turns if t["session_id"] == session_id]


class CountingFakeModels:
    """Fake Gemini models counting opening-question calls to verify cache/DB resumption."""

    def __init__(self) -> None:
        self.opening_calls = 0

    async def generate_content(self, *, model: str, contents: Any, config: Any) -> Any:
        schema = getattr(config, "response_schema", None)
        if schema is LLMOpeningQuestionOutput:
            self.opening_calls += 1
            out = LLMOpeningQuestionOutput(
                opening_question=f"Câu hỏi mở đầu #{self.opening_calls}: Bạn thiết kế Room ra sao?",
                target_skill="Kotlin",
            )
            return type("Resp", (), {"parsed": out})()
        if schema is LLMTurnPlanOutput:
            out_turn = LLMTurnPlanOutput(
                turn_feedback=TurnFeedback(
                    score_hint="good", key_takeaway="Giải thích rõ trọng tâm."
                ),
                follow_up_angle="Hỏi tiếp về Jetpack Compose.",
            )
            return type("Resp", (), {"parsed": out_turn})()
        if schema is LLMFinalEvaluationOutput:
            out_final = LLMFinalEvaluationOutput(
                turn_feedback=TurnFeedback(score_hint="good", key_takeaway="Hoàn chỉnh."),
                closing_message="Cảm ơn bạn đã hoàn thành phỏng vấn!",
                rubric_breakdown=RubricBreakdown(
                    fundamentals=85, project_depth=85, communication=85
                ),
                summary_feedback=SummaryFeedback(
                    strengths=["Vững Kotlin"], improvements=[], recommended_topics=[]
                ),
            )
            return type("Resp", (), {"parsed": out_final})()
        raise AssertionError(f"Unexpected schema {schema}")

    async def generate_content_stream(self, *, model: str, contents: Any, config: Any) -> Any:
        async def _iter() -> Any:
            yield type("Chunk", (), {"text": "Bạn tối ưu recomposition trong Compose thế nào?"})()

        return _iter()


@pytest.mark.asyncio
async def test_unanswered_and_in_progress_sessions_resume_across_logins_and_match_reruns() -> None:
    """Unfinished company interviews resume cleanly, and force_new abandons the prior session."""
    user_id, match_id_1, match_id_2 = str(uuid4()), str(uuid4()), str(uuid4())
    jp_id, comp_id = str(uuid4()), str(uuid4())
    profile = {
        "id": str(uuid4()),
        "user_id": user_id,
        "headline": "Android Developer",
        "years_of_experience": 1.0,
        "skills": [{"name": "Kotlin", "verified_by": ["cv", "github"]}],
        "experiences": [],
        "enrichment_summary": {"github_top_languages": ["Kotlin"]},
    }
    base_match = {
        "company_id": comp_id,
        "job_posting_id": jp_id,
        "missing_skills": ["Hilt"],
        "companies": {"id": comp_id, "name": "KiotViet"},
        "job_postings": {
            "id": jp_id,
            "title": "Mobile Developer",
            "level": "fresher",
            "required_skills": ["Kotlin", "Hilt"],
            "description": "Build mobile apps.",
        },
        "candidate_profiles": profile,
    }
    repo = ResumableMemoryInterviewRepo()
    repo.matches = {
        match_id_1: {**base_match, "id": match_id_1},
        match_id_2: {**base_match, "id": match_id_2},
    }
    fake_models = CountingFakeModels()
    fake_gemini = type("Gemini", (), {"aio": type("Aio", (), {"models": fake_models})()})()
    service = InterviewService(
        interview_repo=repo,  # type: ignore[arg-type]
        match_repo=type(
            "MatchRepo",
            (),
            {
                "get_match_detail_for_user": staticmethod(
                    lambda mid, uid: _async_return(
                        repo.matches.get(mid) if uid == user_id else None
                    )
                )
            },
        )(),  # type: ignore[arg-type]
        profile_repo=type(
            "ProfRepo",
            (),
            {
                "get_latest_profile": staticmethod(
                    lambda uid: _async_return(profile if uid == user_id else None)
                )
            },
        )(),  # type: ignore[arg-type]
        gemini_client=fake_gemini,  # type: ignore[arg-type]
    )

    app.dependency_overrides[get_interview_service] = lambda: service
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(user_id=user_id)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            # 1. First visit creates session at Turn 1 (unanswered)
            r1 = await client.post(
                "/api/v1/interviews/sessions", json={"match_id": match_id_1, "total_turns": 3}
            )
            assert r1.status_code == 201
            sid1 = r1.json()["data"]["id"]
            assert fake_models.opening_calls == 1

            # 2. User returns after re-login without answering -> exact same session & 0 LLM calls
            r2 = await client.post(
                "/api/v1/interviews/sessions", json={"match_id": match_id_1, "total_turns": 3}
            )
            assert r2.json()["data"]["id"] == sid1
            assert len(r2.json()["data"]["turns"]) == 1
            assert fake_models.opening_calls == 1

            # 3. User answers Turn 1 -> current_turn advances to 2 with 3 persisted turns
            stream_res = await client.post(
                f"/api/v1/interviews/sessions/{sid1}/turns/stream",
                json={"answer_text": "Tôi dùng Room với Flow.", "input_mode": "text"},
            )
            assert stream_res.status_code == 200
            assert "event: turn_complete" in stream_res.text

            # 4. After match rerun (new match_id_2 for same JD), reopening resumes sid1 at Turn 2
            r3 = await client.post(
                "/api/v1/interviews/sessions", json={"match_id": match_id_2, "total_turns": 3}
            )
            resumed = r3.json()["data"]
            assert resumed["id"] == sid1
            assert resumed["match_id"] == match_id_2
            assert resumed["current_turn"] == 2
            assert len(resumed["turns"]) == 3
            assert fake_models.opening_calls == 1

            # 5. force_new=True abandons sid1 and starts a fresh session
            r4 = await client.post(
                "/api/v1/interviews/sessions",
                json={"match_id": match_id_2, "total_turns": 3, "force_new": True},
            )
            fresh = r4.json()["data"]
            assert fresh["id"] != sid1
            assert fresh["current_turn"] == 1 and len(fresh["turns"]) == 1
            assert repo.sessions[sid1]["status"] == "ABANDONED"
            assert fake_models.opening_calls == 2

            # 6. Once fresh session completes, starting again creates a brand-new session
            for ans in ("Trả lời lượt 1 hợp lệ.", "Trả lời lượt 2 hợp lệ.", "Trả lời lượt 3."):
                res_turn = await client.post(
                    f"/api/v1/interviews/sessions/{fresh['id']}/turns/stream",
                    json={"answer_text": ans, "input_mode": "text"},
                )
                assert res_turn.status_code == 200
            assert repo.sessions[fresh["id"]]["status"] == "COMPLETED"
            r5 = await client.post(
                "/api/v1/interviews/sessions", json={"match_id": match_id_2, "total_turns": 3}
            )
            assert r5.json()["data"]["id"] != fresh["id"]
            assert fake_models.opening_calls == 3
    finally:
        app.dependency_overrides.pop(get_interview_service, None)
        app.dependency_overrides.pop(get_current_user, None)


async def _async_return(value: Any) -> Any:
    return value
