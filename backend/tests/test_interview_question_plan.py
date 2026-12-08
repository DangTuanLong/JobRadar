"""Unit tests for Cohesive 5-Turn Question Planning, Dynamic Bridging, and Prep CLI."""

from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from app.agents.interview import MockInterviewAgent
from app.agents.interview.plan_store import InterviewPlanStore
from app.schemas.interview import (
    LLMFinalEvaluationOutput,
    LLMOpeningQuestionOutput,
    LLMPlannedTurnQuestion,
    LLMTurnPlanOutput,
    RubricBreakdown,
    SummaryFeedback,
    TurnFeedback,
)


class _PlanRepo:
    def __init__(self) -> None:
        self.sessions: dict[str, dict[str, Any]] = {}
        self.turns: list[dict[str, Any]] = []

    async def create_session(self, **kwargs: Any) -> dict[str, Any]:
        sid = str(uuid4())
        row = {"id": sid, "status": "IN_PROGRESS", "current_turn": 1, **kwargs}
        self.sessions[sid] = row
        return dict(row)

    async def get_session_for_user(self, session_id: str, user_id: str) -> dict[str, Any] | None:
        row = self.sessions.get(session_id)
        return dict(row) if row and row["user_id"] == user_id else None

    async def list_active_sessions_for_user(self, user_id: str) -> list[dict[str, Any]]:
        return [
            dict(r)
            for r in reversed(list(self.sessions.values()))
            if r["user_id"] == user_id and r["status"] == "IN_PROGRESS"
        ]

    async def update_session_for_user(
        self, session_id: str, user_id: str, updates: dict[str, Any]
    ) -> dict[str, Any] | None:
        row = self.sessions.get(session_id)
        if row and row["user_id"] == user_id:
            row.update(updates)
            return dict(row)
        return None

    async def create_turn(self, **kwargs: Any) -> dict[str, Any]:
        rec = {"id": str(uuid4()), **kwargs}
        self.turns.append(rec)
        return dict(rec)

    async def list_turns_for_session(self, session_id: str, user_id: str) -> list[dict[str, Any]]:
        return [dict(t) for t in self.turns if t["session_id"] == session_id]


class _PlannedFakeModels:
    def __init__(self) -> None:
        self.opening_prompts: list[str] = []
        self.eval_prompts: list[str] = []
        self.stream_prompts: list[str] = []
        self.batch_no = 0

    async def generate_content(self, *, model: str, contents: str, config: Any) -> Any:
        schema = getattr(config, "response_schema", None)
        if schema is LLMOpeningQuestionOutput:
            self.batch_no += 1
            self.opening_prompts.append(contents)
            out = LLMOpeningQuestionOutput(
                opening_question=(
                    f"[Batch {self.batch_no}] Chào bạn! Trong dự án JobRadar, bạn quản lý "
                    "StateFlow và vòng đời Coroutines như thế nào?"
                ),
                target_skill="Kotlin",
                upcoming_questions=[
                    LLMPlannedTurnQuestion(
                        turn_number=2,
                        target_skill="Hilt",
                        core_question=(
                            f"[Batch {self.batch_no} Q2] Khi mở rộng DI với Hilt, bạn tách scope "
                            "Singleton và ViewModelScoped ra sao để tránh giữ tham chiếu thừa?"
                        ),
                    ),
                    LLMPlannedTurnQuestion(
                        turn_number=3,
                        target_skill="gRPC",
                        core_question=(
                            f"[Batch {self.batch_no} Q3] Nếu chuyển tầng mạng của dự án sang gRPC "
                            "streaming tại KiotViet, bạn xử lý reconnect khi rớt mạng thế nào?"
                        ),
                    ),
                ],
            )
            return type("Resp", (), {"parsed": out})()
        if schema is LLMTurnPlanOutput:
            self.eval_prompts.append(contents)
            out_turn = LLMTurnPlanOutput(
                turn_feedback=TurnFeedback(
                    score_hint="good",
                    key_takeaway="Nêu đúng collectAsStateWithLifecycle và viewModelScope.",
                ),
                follow_up_angle="Nối từ vòng đời ViewModel sang quản lý scope DI của Hilt.",
            )
            return type("Resp", (), {"parsed": out_turn})()
        if schema is LLMFinalEvaluationOutput:
            out_final = LLMFinalEvaluationOutput(
                turn_feedback=TurnFeedback(score_hint="good", key_takeaway="Xử lý backoff rõ."),
                closing_message="Cảm ơn bạn đã hoàn thành buổi phỏng vấn!",
                rubric_breakdown=RubricBreakdown(
                    fundamentals=88, project_depth=90, communication=86
                ),
                summary_feedback=SummaryFeedback(strengths=["Rõ kiến trúc"], improvements=[]),
            )
            return type("Resp", (), {"parsed": out_final})()
        raise AssertionError(f"Unexpected schema: {schema}")

    async def generate_content_stream(self, *, model: str, contents: str, config: Any) -> Any:
        self.stream_prompts.append(contents)

        async def _iter() -> Any:
            yield type(
                "Chunk",
                (),
                {
                    "text": (
                        "Cách bạn dùng viewModelScope rất chuẩn. Nối tiếp vòng đời ViewModel đó, "
                        "khi mở rộng DI với Hilt, bạn tách scope Singleton và ViewModelScoped "
                        "ra sao để tránh giữ tham chiếu thừa?"
                    )
                },
            )()

        return _iter()


@pytest.mark.asyncio
async def test_session_plan_persists_silently_bridges_answers_and_survives_cache_deletion(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verify silent 5-turn plan caching, dynamic bridging, cache-delete fallback, and force_new."""
    user_id, match_id, comp_id, jp_id = str(uuid4()), str(uuid4()), str(uuid4()), str(uuid4())
    profile = {
        "id": str(uuid4()),
        "user_id": user_id,
        "headline": "Android Developer",
        "skills": [{"name": "Kotlin", "verified_by": ["cv", "github"]}],
        "experiences": [{"title": "JobRadar", "description": "MVVM Android app"}],
        "enrichment_summary": {"github_top_languages": ["Kotlin"]},
    }
    match_row = {
        "id": match_id,
        "company_id": comp_id,
        "job_posting_id": jp_id,
        "missing_skills": ["Hilt", "gRPC"],
        "companies": {"id": comp_id, "name": "KiotViet"},
        "job_postings": {
            "id": jp_id,
            "title": "Mobile Developer",
            "level": "fresher",
            "required_skills": ["Kotlin", "Hilt", "gRPC"],
            "description": "Build Android apps.",
        },
        "candidate_profiles": profile,
    }
    cache_file = tmp_path / "interview_plans.json"
    store = InterviewPlanStore(cache_path=cache_file)
    repo = _PlanRepo()
    fake_models = _PlannedFakeModels()
    fake_gemini = type("Gemini", (), {"aio": type("Aio", (), {"models": fake_models})()})()

    async def _get_match(mid: str, uid: str) -> dict[str, Any] | None:
        return match_row if mid == match_id and uid == user_id else None

    async def _get_prof(uid: str) -> dict[str, Any] | None:
        return profile if uid == user_id else None

    agent = MockInterviewAgent(
        interview_repo=repo,  # type: ignore[arg-type]
        match_repo=type("M", (), {"get_match_detail_for_user": staticmethod(_get_match)})(),  # type: ignore[arg-type]
        profile_repo=type("P", (), {"get_latest_profile": staticmethod(_get_prof)})(),  # type: ignore[arg-type]
        gemini_client=fake_gemini,  # type: ignore[arg-type]
        plan_store=store,
    )

    with caplog.at_level(logging.INFO):
        session = await agent.start_session(user_id, match_id=match_id, total_turns=3)

    sid = str(session.id)
    assert len(session.turns) == 1
    # Upcoming questions must NOT leak into INFO/WARNING logs on the uvicorn terminal.
    logged = " ".join(r.message for r in caplog.records)
    assert "[Batch 1 Q2]" not in logged and "[Batch 1 Q3]" not in logged

    # Plan file holds all 3 planned core questions for offline home preview.
    assert "[Batch 1 Q2]" in (store.get_planned_question(sid, 2) or "")
    assert "[Batch 1 Q3]" in (store.get_planned_question(sid, 3) or "")

    # Turn 1 -> Turn 2 passes both the candidate's live answer AND Planned Core Question 2.
    await agent.process_candidate_turn(
        sid, user_id, answer_text="Em dùng viewModelScope và collectAsStateWithLifecycle."
    )
    assert "[Batch 1 Q2]" in fake_models.eval_prompts[0]
    assert "Em dùng viewModelScope" in fake_models.stream_prompts[0]
    assert "[Batch 1 Q2]" in fake_models.stream_prompts[0]
    assert "Cầu nối phản hồi trực tiếp" in fake_models.stream_prompts[0]

    # Force-new passes previous session's questions as avoid_questions so Refresh yields fresh ones.
    session2 = await agent.start_session(
        user_id, match_id=match_id, total_turns=3, force_new=True
    )
    assert str(session2.id) != sid
    assert "TUYỆT ĐỐI KHÔNG LẶP LẠI" in fake_models.opening_prompts[1]
    assert "[Batch 1 Q2]" in fake_models.opening_prompts[1]

    # Deleting the cache file mid-session never breaks the main app (graceful dynamic fallback).
    cache_file.unlink()
    res_fallback = await agent.process_candidate_turn(
        str(session2.id), user_id, answer_text="Em quản lý coroutine scope rõ ràng."
    )
    assert res_fallback["turn_complete"]["turn_number"] == 2


def test_prep_interview_cli_decoupled_and_renders_questions_only(tmp_path: Path) -> None:
    """backend/app has zero imports of prep_interview, and CLI previews cached plans cleanly."""
    root_dir = Path(__file__).resolve().parents[2]
    for py_file in (root_dir / "backend" / "app").rglob("*.py"):
        assert "prep_interview" not in py_file.read_text(encoding="utf-8")

    cache_file = tmp_path / "plans.json"
    store = InterviewPlanStore(cache_path=cache_file)
    store.save_session_plan(
        session_row={
            "id": "00000000-0000-0000-0000-000000000099",
            "user_id": "u1",
            "total_turns": 2,
        },
        company_id="c1",
        profile={"headline": "Android Dev"},
        job_context={"company_name": "KiotViet", "job_title": "Mobile Developer"},
        planned_questions=[
            {"turn_number": 1, "target_skill": "Kotlin", "core_question": "Câu 1 mẫu về Kotlin?"},
            {"turn_number": 2, "target_skill": "Hilt", "core_question": "Câu 2 mẫu về Hilt DI?"},
        ],
    )
    proc = subprocess.run(
        [
            sys.executable,
            str(root_dir / "scripts" / "prep_interview.py"),
            "--questions-only",
            "--cache-file",
            str(cache_file),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "KiotViet" in proc.stdout
    assert "Câu 1 mẫu về Kotlin?" in proc.stdout
    assert "Câu 2 mẫu về Hilt DI?" in proc.stdout
