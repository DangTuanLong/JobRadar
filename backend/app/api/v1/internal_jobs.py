"""Internal scheduled JD synchronization endpoint protected by X-Job-Secret."""

from __future__ import annotations

import hmac
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Body, Depends, Header, status

from app.core.config import settings
from app.core.exceptions import AppException
from app.schemas.job_sync import JobSyncRequest, JobSyncTriggerResponse
from app.schemas.response import ApiResponse
from app.services.job_sync_service import JobSyncService, run_job_sync_background_task

CODE_INVALID_JOB_SECRET = "INVALID_JOB_SECRET"
_WEAK_DEFAULT_SECRETS = frozenset({"change-me-in-production", "change-me"})

router = APIRouter(prefix="/internal/jobs", tags=["internal"])


def verify_job_sync_secret(
    x_job_secret: Annotated[str | None, Header(alias="X-Job-Secret")] = None,
) -> None:
    """Verify X-Job-Secret header in constant time using hmac.compare_digest."""
    expected_secret = settings.job_sync_secret.strip()
    is_prod = settings.APP_ENV.strip().lower() == "production"

    if not expected_secret or (is_prod and expected_secret in _WEAK_DEFAULT_SECRETS):
        raise AppException(
            status_code=status.HTTP_403_FORBIDDEN,
            code=CODE_INVALID_JOB_SECRET,
            message="Internal job sync secret is not securely configured.",
        )

    if x_job_secret is None or not x_job_secret.strip():
        raise AppException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code=CODE_INVALID_JOB_SECRET,
            message="Missing X-Job-Secret authentication header.",
        )

    provided_bytes = x_job_secret.strip().encode("utf-8")
    expected_bytes = expected_secret.encode("utf-8")
    if not hmac.compare_digest(provided_bytes, expected_bytes):
        raise AppException(
            status_code=status.HTTP_403_FORBIDDEN,
            code=CODE_INVALID_JOB_SECRET,
            message="Invalid X-Job-Secret authentication header.",
        )


def get_job_sync_service() -> JobSyncService:
    """Provide JobSyncService dependency."""
    return JobSyncService()


JobSyncAuthDep = Annotated[None, Depends(verify_job_sync_secret)]
JobSyncServiceDep = Annotated[JobSyncService, Depends(get_job_sync_service)]


@router.post(
    "/sync",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=ApiResponse[JobSyncTriggerResponse],
)
async def trigger_job_sync(
    _auth: JobSyncAuthDep,
    background_tasks: BackgroundTasks,
    sync_service: JobSyncServiceDep,
    payload: Annotated[JobSyncRequest | None, Body()] = None,
) -> ApiResponse[JobSyncTriggerResponse]:
    """Schedule an asynchronous Round-Robin JD sync & semantic deduplication batch."""
    req = payload or JobSyncRequest()
    sync_run_id = str(uuid4())

    background_tasks.add_task(
        run_job_sync_background_task,
        max_companies=req.max_companies,
        sync_run_id=sync_run_id,
        service=sync_service,
    )

    return ApiResponse(
        success=True,
        data=JobSyncTriggerResponse(
            sync_run_id=sync_run_id,
            max_companies=req.max_companies,
            message="Round-Robin JD sync batch scheduled in background.",
        ),
        error=None,
    )
