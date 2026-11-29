"""AI Mock Interview REST and Server-Sent Events (SSE) streaming endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, status
from fastapi.responses import StreamingResponse

from app.api.v1.cv import get_profile_repository
from app.api.v1.matches import get_match_repository
from app.core.security import CurrentUser
from app.db.repositories.interview_repository import InterviewRepository
from app.db.repositories.match_repository import MatchRepository
from app.db.repositories.profile_repository import ProfileRepository
from app.schemas.interview import (
    CreateInterviewSessionRequest,
    InterviewSessionResponse,
    SubmitInterviewTurnRequest,
)
from app.schemas.response import ApiResponse
from app.services.interview_service import (
    SSE_MEDIA_TYPE,
    SSE_RESPONSE_HEADERS,
    InterviewService,
)

router = APIRouter(prefix="/interviews", tags=["interviews"])


def get_interview_repository() -> InterviewRepository:
    """Provide InterviewRepository dependency."""
    return InterviewRepository()


def get_interview_service(
    interview_repo: Annotated[InterviewRepository, Depends(get_interview_repository)],
    match_repo: Annotated[MatchRepository, Depends(get_match_repository)],
    profile_repo: Annotated[ProfileRepository, Depends(get_profile_repository)],
) -> InterviewService:
    """Provide InterviewService dependency."""
    return InterviewService(
        interview_repo=interview_repo,
        match_repo=match_repo,
        profile_repo=profile_repo,
    )


InterviewServiceDep = Annotated[InterviewService, Depends(get_interview_service)]


@router.post(
    "/sessions",
    status_code=status.HTTP_201_CREATED,
    response_model=ApiResponse[InterviewSessionResponse],
)
async def create_interview_session(
    payload: CreateInterviewSessionRequest,
    current_user: CurrentUser,
    interview_service: InterviewServiceDep,
) -> ApiResponse[InterviewSessionResponse]:
    """Initialize a personalized AI Mock Interview session and return Turn 1."""
    session = await interview_service.create_session(
        user_id=current_user.user_id,
        request=payload,
    )
    return ApiResponse(success=True, data=session, error=None)


@router.get(
    "/sessions/{session_id}",
    response_model=ApiResponse[InterviewSessionResponse],
)
async def get_interview_session(
    session_id: str,
    current_user: CurrentUser,
    interview_service: InterviewServiceDep,
) -> ApiResponse[InterviewSessionResponse]:
    """Retrieve details, turn history, and Rubric evaluation for an owned interview session."""
    session = await interview_service.get_session(
        session_id=session_id,
        user_id=current_user.user_id,
    )
    return ApiResponse(success=True, data=session, error=None)


@router.post("/sessions/{session_id}/turns/stream")
async def stream_interview_turn(
    session_id: str,
    payload: SubmitInterviewTurnRequest,
    current_user: CurrentUser,
    interview_service: InterviewServiceDep,
) -> StreamingResponse:
    """Submit a candidate answer and stream the interviewer response via SSE."""
    event_stream = await interview_service.prepare_turn_stream(
        session_id=session_id,
        user_id=current_user.user_id,
        request=payload,
    )
    return StreamingResponse(
        event_stream,
        media_type=SSE_MEDIA_TYPE,
        headers=SSE_RESPONSE_HEADERS,
    )
