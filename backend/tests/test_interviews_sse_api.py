"""Integration & unit tests for Mock Interview REST and SSE Streaming API endpoints."""

from __future__ import annotations

import asyncio
import json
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
    SubmitInterviewTurnRequest,
    SummaryFeedback,
    TurnFeedback,
)
from app.services.interview_service import InterviewService, format_sse_event


class MemoryInterviewRepo:
    """In-memory interview repository simulating Supabase ownership checks."""

    def __init__(self) -> None:
        self.sessions: dict[str, dict[str, Any]] = {}
        self.turns: list[dict[str, Any]] = []

    async def create_session(self, **kwargs: Any) -> dict[str, Any]:
        sid = str(uuid4())
        row = dict(
            id=sid,
            status="IN_PROGRESS",
            current_turn=1,
            overall_score=None,
            rubric_breakdown=None,
            summary_feedback=None,
            **kwargs,
        )
        self.sessions[sid] = row
        return dict(row)

    async def get_session_for_user(self, session_id: str, user_id: str) -> dict[str, Any] | None:
        row = self.sessions.get(session_id)
        return dict(row) if row is not None and row["user_id"] == user_id else None

    async def update_session_for_user(
        self, session_id: str, user_id: str, updates: dict[str, Any]
    ) -> dict[str, Any] | None:
        row = self.sessions.get(session_id)
        if row is None or row["user_id"] != user_id:
            return None
        row.update(updates)
        return dict(row)

    async def create_turn(self, **kwargs: Any) -> dict[str, Any]:
        record = {"id": str(uuid4()), **kwargs}
        self.turns.append(record)
        return dict(record)

    async def list_turns_for_session(self, session_id: str, user_id: str) -> list[dict[str, Any]]:
        if await self.get_session_for_user(session_id, user_id) is None:
            return []
        return [dict(t) for t in self.turns if t["session_id"] == session_id]


class StreamingFakeModels:
    """Fake Gemini models supporting streaming deltas (with newlines) and mid-stream failures."""

    def __init__(self, *, fail_on_stream: bool = False) -> None:
        self.fail_on_stream = fail_on_stream

    async def generate_content(self, *, model: str, contents: Any, config: Any) -> Any:
        schema = getattr(config, "response_schema", None)
        if schema is LLMOpeningQuestionOutput:
            out = LLMOpeningQuestionOutput(
                opening_question="Chào bạn! Trong dự án JobRadar, bạn thiết kế StateFlow ra sao?",
                target_skill="Kotlin",
            )
            return type("Resp", (), {"parsed": out})()
        if schema is LLMTurnPlanOutput:
            out_turn = LLMTurnPlanOutput(
                turn_feedback=TurnFeedback(score_hint="good", key_takeaway="Đúng trọng tâm."),
                follow_up_angle="Hỏi tình huống về Hilt DI.",
            )
            return type("Resp", (), {"parsed": out_turn})()
        if schema is LLMFinalEvaluationOutput:
            rubric = RubricBreakdown(fundamentals=84, project_depth=88, communication=80)
            out_final = LLMFinalEvaluationOutput(
                turn_feedback=TurnFeedback(score_hint="good", key_takeaway="Tư duy hệ thống tốt."),
                closing_message="Cảm ơn bạn đã tham gia buổi phỏng vấn thử!",
                rubric_breakdown=rubric,
                summary_feedback=SummaryFeedback(
                    strengths=["Vững nền tảng Kotlin & Compose"],
                    improvements=["Cần đào sâu thêm về gRPC streaming"],
                    recommended_topics=["gRPC & Protobuf"],
                ),
            )
            return type("Resp", (), {"parsed": out_final})()
        raise AssertionError(f"Unexpected schema {schema}")

    async def generate_content_stream(self, *, model: str, contents: Any, config: Any) -> Any:
        async def _iter() -> Any:
            yield type("Chunk", (), {"text": "Rất tốt!\n"})()
            if self.fail_on_stream:
                raise RuntimeError("Upstream stream dropped unexpectedly")
            yield type("Chunk", (), {"text": "Câu tiếp theo về Hilt: bạn cấu hình scope ra sao?"})()

        return _iter()


def _parse_sse_frames(raw_body: str) -> list[tuple[str, dict[str, Any]]]:
    frames: list[tuple[str, dict[str, Any]]] = []
    for block in raw_body.strip().split("\n\n"):
        if not block.strip():
            continue
        lines = block.splitlines()
        assert len(lines) == 2 and lines[0].startswith("event: ") and lines[1].startswith("data: ")
        frames.append((lines[0][len("event: ") :], json.loads(lines[1][len("data: ") :])))
    return frames


def _build_service(
    owner_id: str, match_id: str, *, fail_on_stream: bool = False
) -> InterviewService:
    profile = {
        "id": str(uuid4()),
        "user_id": owner_id,
        "headline": "Fresher Android Developer",
        "years_of_experience": 1.0,
        "skills": [{"name": "Kotlin", "verified_by": ["cv", "github"]}],
        "experiences": [],
        "enrichment_summary": {"github_top_languages": ["Kotlin"]},
    }
    match_row = {
        "id": match_id,
        "job_posting_id": str(uuid4()),
        "missing_skills": ["Hilt", "gRPC"],
        "companies": {"name": "MoMo"},
        "job_postings": {
            "id": str(uuid4()),
            "title": "Fresher Android Engineer",
            "level": "fresher",
            "required_skills": ["Kotlin", "Hilt", "gRPC"],
            "description": "Build Android mobile features.",
        },
        "candidate_profiles": profile,
    }

    async def _get_match(mid: str, uid: str) -> dict[str, Any] | None:
        return match_row if mid == match_id and uid == owner_id else None

    async def _get_prof(uid: str) -> dict[str, Any] | None:
        return profile if uid == owner_id else None

    fake_models = StreamingFakeModels(fail_on_stream=fail_on_stream)
    fake_gemini = type("Gemini", (), {"aio": type("Aio", (), {"models": fake_models})()})()
    return InterviewService(
        interview_repo=MemoryInterviewRepo(),  # type: ignore[arg-type]
        match_repo=type("MatchRepo", (), {"get_match_detail_for_user": staticmethod(_get_match)})(),  # type: ignore[arg-type]
        profile_repo=type("ProfRepo", (), {"get_latest_profile": staticmethod(_get_prof)})(),  # type: ignore[arg-type]
        gemini_client=fake_gemini,  # type: ignore[arg-type]
    )


def test_format_sse_event_keeps_vietnamese_newlines_on_single_data_line() -> None:
    """format_sse_event escapes newlines inside JSON so data: stays a single line."""
    frame = format_sse_event("token", {"delta": "Xin chào\nDòng thứ 2"})
    assert frame.startswith("event: token\ndata: ") and frame.endswith("\n\n")
    assert _parse_sse_frames(frame) == [("token", {"delta": "Xin chào\nDòng thứ 2"})]


def test_interview_rest_and_full_3_turn_sse_stream_flow() -> None:
    """Test POST /sessions, GET /sessions/{id}, IDOR 404, SSE headers, frames, and 400 after end."""
    owner_id, other_id, match_id = str(uuid4()), str(uuid4()), str(uuid4())
    service = _build_service(owner_id, match_id)
    uid_box = {"id": owner_id}
    app.dependency_overrides[get_interview_service] = lambda: service
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(user_id=uid_box["id"])

    async def _run() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            res_create = await client.post(
                "/api/v1/interviews/sessions", json={"match_id": match_id, "total_turns": 3}
            )
            assert res_create.status_code == 201
            session_data = res_create.json()["data"]
            sid = session_data["id"]
            assert session_data["status"] == "IN_PROGRESS" and len(session_data["turns"]) == 1

            uid_box["id"] = other_id
            assert (await client.get(f"/api/v1/interviews/sessions/{sid}")).status_code == 404
            uid_box["id"] = owner_id

            res_empty = await client.post(
                f"/api/v1/interviews/sessions/{sid}/turns/stream",
                json={"answer_text": "   ", "input_mode": "text"},
            )
            assert res_empty.status_code == 422

            async with client.stream(
                "POST",
                f"/api/v1/interviews/sessions/{sid}/turns/stream",
                json={"answer_text": "Dùng StateFlow và viewModelScope.", "input_mode": "voice"},
            ) as resp:
                assert resp.status_code == 200
                assert resp.headers["content-type"].startswith("text/event-stream")
                assert resp.headers["cache-control"] == "no-cache"
                assert resp.headers["x-accel-buffering"] == "no"
                raw_t1 = (await resp.aread()).decode("utf-8")

            frames_t1 = _parse_sse_frames(raw_t1)
            assert [ev for ev, _ in frames_t1] == ["token", "token", "turn_complete", "done"]
            assert frames_t1[0][1]["delta"] == "Rất tốt!\n"
            assert frames_t1[2][1]["turn_number"] == 2 and frames_t1[2][1]["is_final_turn"] is False
            assert frames_t1[3][1]["session_status"] == "IN_PROGRESS"

            await client.post(
                f"/api/v1/interviews/sessions/{sid}/turns/stream",
                json={"answer_text": "Tôi dùng @HiltViewModel cho DI.", "input_mode": "text"},
            )
            res_final = await client.post(
                f"/api/v1/interviews/sessions/{sid}/turns/stream",
                json={"answer_text": "gRPC dùng HTTP/2 và Protobuf.", "input_mode": "voice"},
            )
            frames_t3 = _parse_sse_frames(res_final.text)
            assert [ev for ev, _ in frames_t3] == ["token", "turn_complete", "evaluation", "done"]
            assert frames_t3[2][1]["overall_score"] == 85
            assert frames_t3[3][1]["session_status"] == "COMPLETED"

            res_after = await client.post(
                f"/api/v1/interviews/sessions/{sid}/turns/stream",
                json={"answer_text": "Câu trả lời trễ.", "input_mode": "text"},
            )
            assert res_after.status_code == 400
            assert res_after.json()["error"]["code"] == "SESSION_ALREADY_COMPLETED"

            res_get = await client.get(f"/api/v1/interviews/sessions/{sid}")
            assert res_get.status_code == 200
            detail = res_get.json()["data"]
            assert detail["status"] == "COMPLETED" and detail["overall_score"] == 85
            assert len(detail["turns"]) == 6

    try:
        asyncio.run(_run())
    finally:
        app.dependency_overrides.pop(get_interview_service, None)
        app.dependency_overrides.pop(get_current_user, None)


def test_mid_stream_error_emits_sse_error_frame_and_cancellation_propagates() -> None:
    """Mid-stream failure emits event: error cleanly; asyncio.CancelledError re-raises."""
    owner_id, match_id = str(uuid4()), str(uuid4())
    service = _build_service(owner_id, match_id, fail_on_stream=True)
    app.dependency_overrides[get_interview_service] = lambda: service
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(user_id=owner_id)

    async def _run() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            res_c = await client.post(
                "/api/v1/interviews/sessions", json={"match_id": match_id, "total_turns": 3}
            )
            sid = res_c.json()["data"]["id"]
            res_err = await client.post(
                f"/api/v1/interviews/sessions/{sid}/turns/stream",
                json={"answer_text": "Câu trả lời test lỗi stream.", "input_mode": "text"},
            )
            assert res_err.status_code == 200
            frames = _parse_sse_frames(res_err.text)
            assert frames[0][0] == "token" and frames[-1][0] == "error"
            assert frames[-1][1]["code"] == "INTERVIEW_STREAM_FAILED"

        class CancelAgent:
            async def stream_candidate_turn(self, *_args: Any, **_kwargs: Any) -> Any:
                yield {"event": "token", "data": {"delta": "chunk-1"}}
                raise asyncio.CancelledError()

        cancel_svc = InterviewService(interview_repo=service._repo, agent=CancelAgent())  # type: ignore[arg-type]
        gen = await cancel_svc.prepare_turn_stream(
            sid, owner_id, SubmitInterviewTurnRequest(answer_text="Test cancel", input_mode="text")
        )
        assert (await anext(gen)).startswith("event: token")
        with pytest.raises(asyncio.CancelledError):
            await anext(gen)

    try:
        asyncio.run(_run())
    finally:
        app.dependency_overrides.pop(get_interview_service, None)
        app.dependency_overrides.pop(get_current_user, None)
