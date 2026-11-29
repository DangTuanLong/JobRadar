"""Unit tests for POST /api/v1/internal/jobs/sync auth, validation, and cron workflow YAML."""

from __future__ import annotations

from pathlib import Path
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.api.v1.internal_jobs import get_job_sync_service
from app.core.config import settings
from app.main import app
from app.schemas.job_sync import JobSyncStats

REPO_ROOT = Path(__file__).resolve().parents[2]
CRON_WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "jd_sync_cron.yml"


class RecordingSyncService:
    """Stub JobSyncService that records scheduled background invocations."""

    def __init__(self) -> None:
        self.invocations: list[tuple[int, str | None]] = []

    async def run_sync_batch(
        self,
        max_companies: int = 6,
        *,
        sync_run_id: str | None = None,
    ) -> JobSyncStats:
        self.invocations.append((max_companies, sync_run_id))
        return JobSyncStats(companies_scanned=max_companies)


def _with_stub_service(stub: RecordingSyncService) -> TestClient:
    app.dependency_overrides[get_job_sync_service] = lambda: stub
    return TestClient(app)


def test_internal_sync_missing_and_blank_secret_returns_401(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing or blank X-Job-Secret must fail with 401 INVALID_JOB_SECRET."""
    stub = RecordingSyncService()
    monkeypatch.setattr(settings, "JOB_SYNC_SECRET", "prod-secret-value-2026")
    monkeypatch.setattr(settings, "APP_ENV", "production")

    try:
        client = _with_stub_service(stub)

        res_missing = client.post("/api/v1/internal/jobs/sync")
        assert res_missing.status_code == 401
        body_missing = res_missing.json()
        assert body_missing["success"] is False
        assert body_missing["error"]["code"] == "INVALID_JOB_SECRET"

        res_blank = client.post("/api/v1/internal/jobs/sync", headers={"X-Job-Secret": "   "})
        assert res_blank.status_code == 401
        assert res_blank.json()["error"]["code"] == "INVALID_JOB_SECRET"
        assert stub.invocations == []
    finally:
        app.dependency_overrides.pop(get_job_sync_service, None)


def test_internal_sync_wrong_or_insecure_secret_returns_403(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Wrong secret, empty server secret, or weak default in production must return 403."""
    stub = RecordingSyncService()
    try:
        client = _with_stub_service(stub)

        monkeypatch.setattr(settings, "JOB_SYNC_SECRET", "prod-secret-value-2026")
        monkeypatch.setattr(settings, "APP_ENV", "production")
        res_wrong = client.post(
            "/api/v1/internal/jobs/sync", headers={"X-Job-Secret": "wrong-token"}
        )
        assert res_wrong.status_code == 403
        assert res_wrong.json()["error"]["code"] == "INVALID_JOB_SECRET"

        monkeypatch.setattr(settings, "JOB_SYNC_SECRET", "")
        monkeypatch.setattr(settings, "APP_ENV", "development")
        res_unconfigured = client.post(
            "/api/v1/internal/jobs/sync", headers={"X-Job-Secret": "anything"}
        )
        assert res_unconfigured.status_code == 403

        monkeypatch.setattr(settings, "JOB_SYNC_SECRET", "change-me-in-production")
        monkeypatch.setattr(settings, "APP_ENV", "production")
        res_weak = client.post(
            "/api/v1/internal/jobs/sync",
            headers={"X-Job-Secret": "change-me-in-production"},
        )
        assert res_weak.status_code == 403
        assert stub.invocations == []
    finally:
        app.dependency_overrides.pop(get_job_sync_service, None)


def test_internal_sync_valid_secret_returns_202_and_schedules_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Valid X-Job-Secret returns 202 Accepted immediately and schedules BackgroundTasks."""
    stub = RecordingSyncService()
    monkeypatch.setattr(settings, "JOB_SYNC_SECRET", "prod-secret-value-2026")
    monkeypatch.setattr(settings, "APP_ENV", "production")

    try:
        client = _with_stub_service(stub)

        res_default = client.post(
            "/api/v1/internal/jobs/sync",
            headers={"X-Job-Secret": "prod-secret-value-2026"},
        )
        assert res_default.status_code == 202
        body_default = res_default.json()
        assert body_default["success"] is True
        assert body_default["error"] is None
        assert body_default["data"]["status"] == "ACCEPTED"
        assert body_default["data"]["max_companies"] == 6
        run_id_1 = str(UUID(body_default["data"]["sync_run_id"]))

        res_custom = client.post(
            "/api/v1/internal/jobs/sync",
            headers={"X-Job-Secret": "prod-secret-value-2026"},
            json={"max_companies": 8},
        )
        assert res_custom.status_code == 202
        body_custom = res_custom.json()
        assert body_custom["data"]["max_companies"] == 8
        run_id_2 = str(UUID(body_custom["data"]["sync_run_id"]))

        assert stub.invocations == [(6, run_id_1), (8, run_id_2)]
    finally:
        app.dependency_overrides.pop(get_job_sync_service, None)


def test_internal_sync_rejects_invalid_max_companies_422(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Out-of-range max_companies payload fails fast with 422 VALIDATION_ERROR."""
    stub = RecordingSyncService()
    monkeypatch.setattr(settings, "JOB_SYNC_SECRET", "prod-secret-value-2026")
    monkeypatch.setattr(settings, "APP_ENV", "development")

    try:
        client = _with_stub_service(stub)
        for bad_value in (0, 21, -3):
            res = client.post(
                "/api/v1/internal/jobs/sync",
                headers={"X-Job-Secret": "prod-secret-value-2026"},
                json={"max_companies": bad_value},
            )
            assert res.status_code == 422
            assert res.json()["error"]["code"] == "VALIDATION_ERROR"
        assert stub.invocations == []
    finally:
        app.dependency_overrides.pop(get_job_sync_service, None)


def test_jd_sync_cron_workflow_structure_and_secret_safety() -> None:
    """Verify jd_sync_cron.yml schedule, wake-up retries, 202 check, and safe env usage."""
    assert CRON_WORKFLOW_PATH.is_file(), "Missing .github/workflows/jd_sync_cron.yml"
    content = CRON_WORKFLOW_PATH.read_text(encoding="utf-8")

    assert "schedule:" in content
    assert 'cron: "15 20 * * 2,5"' in content
    assert "workflow_dispatch:" in content
    assert "max_companies:" in content
    assert "/api/v1/health" in content
    assert "/api/v1/internal/jobs/sync" in content
    assert 'HTTP_CODE}" != "202"' in content
    assert "JOB_SYNC_SECRET: ${{ secrets.JOB_SYNC_SECRET }}" in content
    assert "BACKEND_BASE_URL: ${{ secrets.BACKEND_BASE_URL }}" in content

    # Ensure secrets are never interpolated directly inside a shell run block.
    in_run_block = False
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("run:"):
            in_run_block = True
            continue
        if in_run_block and line and not line.startswith(" " * 10):
            in_run_block = False
        if in_run_block:
            assert "${{ secrets." not in line
