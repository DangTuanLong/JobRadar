"""Service layer for Mock Interview sessions, pre-stream validation, and SSE formatting."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Mapping
from typing import Any
from uuid import UUID

from google import genai

from app.agents.interview import MockInterviewAgent
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.db.repositories.interview_repository import InterviewRepository
from app.db.repositories.match_repository import MatchRepository
from app.db.repositories.profile_repository import ProfileRepository
from app.schemas.interview import (
    CreateInterviewSessionRequest,
    InterviewSessionResponse,
    RubricBreakdown,
    SubmitInterviewTurnRequest,
    SummaryFeedback,
    TurnFeedback,
)

logger = get_logger(__name__)

SSE_MEDIA_TYPE = "text/event-stream"
SSE_RESPONSE_HEADERS: dict[str, str] = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}

CODE_SESSION_NOT_FOUND = "SESSION_NOT_FOUND"
CODE_SESSION_ALREADY_COMPLETED = "SESSION_ALREADY_COMPLETED"
CODE_INTERVIEW_STREAM_FAILED = "INTERVIEW_STREAM_FAILED"

DEFAULT_STREAM_ERROR_MESSAGE_VI = (
    "Đã xảy ra sự cố kết nối với trợ lý phỏng vấn AI. Vui lòng thử gửi lại sau."
)
RATE_LIMIT_STREAM_ERROR_MESSAGE_VI = (
    "Hệ thống AI đang quá tải tạm thời. Vui lòng chờ vài giây rồi thử lại."
)


def _normalize_sse_payload(event_type: str, data: Mapping[str, Any]) -> dict[str, Any]:
    """Ensure turn_complete and evaluation frames serialize full Phase 7.4 DTO structures."""
    normalized = dict(data)
    if event_type == "turn_complete" and normalized.get("turn_feedback") is not None:
        normalized["turn_feedback"] = TurnFeedback.model_validate(
            normalized["turn_feedback"]
        ).model_dump(mode="json")
    elif event_type == "evaluation":
        if normalized.get("rubric_breakdown") is not None:
            normalized["rubric_breakdown"] = RubricBreakdown.model_validate(
                normalized["rubric_breakdown"]
            ).model_dump(mode="json")
        if normalized.get("summary_feedback") is not None:
            normalized["summary_feedback"] = SummaryFeedback.model_validate(
                normalized["summary_feedback"]
            ).model_dump(mode="json")
    return normalized


def format_sse_event(event_type: str, data: Mapping[str, Any]) -> str:
    """Serialize one SSE frame with single-line UTF-8 JSON to protect frame integrity."""
    payload = json.dumps(
        _normalize_sse_payload(event_type, data),
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return f"event: {event_type}\ndata: {payload}\n\n"


def _friendly_stream_error_message(exc: AppException) -> str:
    if exc.code == "AI_RATE_LIMITED" or exc.status_code == 429:
        return RATE_LIMIT_STREAM_ERROR_MESSAGE_VI
    return DEFAULT_STREAM_ERROR_MESSAGE_VI


def _parse_session_uuid(session_id: str) -> str:
    try:
        return str(UUID(session_id))
    except ValueError as exc:
        raise AppException(
            status_code=404,
            code=CODE_SESSION_NOT_FOUND,
            message="Không tìm thấy phiên phỏng vấn.",
        ) from exc


class InterviewService:
    """Orchestrates Mock Interview REST operations and safe Server-Sent Events streaming."""

    def __init__(
        self,
        *,
        interview_repo: InterviewRepository | None = None,
        match_repo: MatchRepository | None = None,
        profile_repo: ProfileRepository | None = None,
        agent: MockInterviewAgent | None = None,
        gemini_client: genai.Client | None = None,
    ) -> None:
        self._repo = interview_repo if interview_repo is not None else InterviewRepository()
        self._agent = (
            agent
            if agent is not None
            else MockInterviewAgent(
                interview_repo=self._repo,
                match_repo=match_repo,
                profile_repo=profile_repo,
                gemini_client=gemini_client,
            )
        )

    async def create_session(
        self,
        user_id: str,
        request: CreateInterviewSessionRequest,
    ) -> InterviewSessionResponse:
        """Start a new personalized Mock Interview session or resume an active one."""
        return await self._agent.start_session(
            user_id=user_id,
            match_id=str(request.match_id) if request.match_id is not None else None,
            job_posting_id=(
                str(request.job_posting_id) if request.job_posting_id is not None else None
            ),
            total_turns=request.total_turns,
            force_new=request.force_new,
        )

    async def get_session(
        self,
        session_id: str,
        user_id: str,
    ) -> InterviewSessionResponse:
        """Retrieve an owned Mock Interview session with full turn history and rubric."""
        canonical_id = _parse_session_uuid(session_id)
        return await self._agent.get_session_detail(canonical_id, user_id)

    async def prepare_turn_stream(
        self,
        session_id: str,
        user_id: str,
        request: SubmitInterviewTurnRequest,
    ) -> AsyncIterator[str]:
        """Validate session ownership/state before opening SSE, then return SSE generator."""
        canonical_id = _parse_session_uuid(session_id)
        clean_answer = request.answer_text.strip()
        if len(clean_answer) < 2:
            raise AppException(
                status_code=422,
                code="VALIDATION_ERROR",
                message="Nội dung câu trả lời không được để trống.",
            )

        session = await self._repo.get_session_for_user(canonical_id, user_id)
        if session is None:
            raise AppException(
                status_code=404,
                code=CODE_SESSION_NOT_FOUND,
                message="Không tìm thấy phiên phỏng vấn.",
            )
        if session.get("status") != "IN_PROGRESS":
            raise AppException(
                status_code=400,
                code=CODE_SESSION_ALREADY_COMPLETED,
                message="Phiên phỏng vấn đã kết thúc, không thể gửi thêm câu trả lời.",
            )

        return self._stream_turn_sse(
            session_id=canonical_id,
            user_id=user_id,
            answer_text=clean_answer,
            input_mode=request.input_mode,
        )

    async def _stream_turn_sse(
        self,
        *,
        session_id: str,
        user_id: str,
        answer_text: str,
        input_mode: str,
    ) -> AsyncIterator[str]:
        """Yield formatted SSE frames with graceful cancellation and mid-stream error mapping."""
        try:
            async for event_item in self._agent.stream_candidate_turn(
                session_id,
                user_id,
                answer_text=answer_text,
                input_mode=input_mode,
            ):
                yield format_sse_event(str(event_item["event"]), event_item["data"])
        except asyncio.CancelledError:
            logger.info(
                "Client cancelled mock interview SSE stream (session_id=%s, user_id=%s).",
                session_id,
                user_id,
            )
            raise
        except AppException as exc:
            logger.warning(
                "AI/domain error during interview SSE stream (session_id=%s, code=%s): %s",
                session_id,
                exc.code,
                exc.message,
            )
            yield format_sse_event(
                "error",
                {
                    "code": CODE_INTERVIEW_STREAM_FAILED,
                    "message": _friendly_stream_error_message(exc),
                },
            )
        except Exception as exc:
            logger.exception(
                "Unhandled error during interview SSE stream (session_id=%s)",
                session_id,
                exc_info=exc,
            )
            yield format_sse_event(
                "error",
                {
                    "code": CODE_INTERVIEW_STREAM_FAILED,
                    "message": DEFAULT_STREAM_ERROR_MESSAGE_VI,
                },
            )
