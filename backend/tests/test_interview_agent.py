"""Unit tests for the Stateful LangGraph Mock Interview Agent, Streaming, and Rubric."""

from __future__ import annotations

import asyncio
from typing import Any
from uuid import uuid4

from google.genai import _transformers as genai_transformers

from app.agents.interview import (
    MockInterviewAgent,
    pick_next_unasked_skill,
    select_interview_focus_areas,
)
from app.schemas.interview import (
    LLMFinalEvaluationOutput,
    LLMOpeningQuestionOutput,
    LLMTurnPlanOutput,
    RubricBreakdown,
    SummaryFeedback,
    TurnFeedback,
    compute_weighted_interview_score,
)


class InMemoryInterviewRepo:
    """In-memory repository storing interview_sessions and interview_turns by user_id."""

    def __init__(self) -> None:
        self.sessions: dict[str, dict[str, Any]] = {}
        self.turns: list[dict[str, Any]] = []

    async def create_session(self, **kwargs: Any) -> dict[str, Any]:
        sid = str(uuid4())
        row = {
            "id": sid,
            "status": "IN_PROGRESS",
            "current_turn": 1,
            "overall_score": None,
            "rubric_breakdown": None,
            "summary_feedback": None,
            **kwargs,
        }
        self.sessions[sid] = row
        return dict(row)

    async def get_session_for_user(self, session_id: str, user_id: str) -> dict[str, Any] | None:
        row = self.sessions.get(session_id)
        if row is None or row["user_id"] != user_id:
            return None
        return dict(row)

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


class StubMatchRepo:
    def __init__(self, row: dict[str, Any]) -> None:
        self._row = row

    async def get_match_detail_for_user(self, match_id: str, user_id: str) -> dict[str, Any] | None:
        profile = self._row.get("candidate_profiles") or {}
        if match_id == self._row["id"] and profile.get("user_id") == user_id:
            return self._row
        return None


class StubProfileRepo:
    def __init__(self, profile: dict[str, Any]) -> None:
        self._profile = profile

    async def get_latest_profile(self, user_id: str) -> dict[str, Any] | None:
        return self._profile if self._profile["user_id"] == user_id else None


class FakeGeminiModels:
    """Fake async Gemini models supporting both generate_content and generate_content_stream."""

    def __init__(self) -> None:
        self.used_models: list[str] = []

    async def generate_content(self, *, model: str, contents: Any, config: Any) -> Any:
        self.used_models.append(model)
        schema = getattr(config, "response_schema", None)
        if schema is LLMOpeningQuestionOutput:
            out = LLMOpeningQuestionOutput(
                opening_question=(
                    "Chào bạn! Trong dự án JobRadar trên GitHub, bạn đã thiết kế luồng "
                    "Kotlin Coroutines và StateFlow như thế nào để tránh rò rỉ bộ nhớ?"
                ),
                target_skill="Kotlin",
            )
            return type("Resp", (), {"parsed": out})()
        if schema is LLMTurnPlanOutput:
            out_turn = LLMTurnPlanOutput(
                turn_feedback=TurnFeedback(
                    score_hint="good",
                    key_takeaway="Giải thích rõ viewModelScope và collectAsStateWithLifecycle.",
                ),
                follow_up_angle="Chuyển sang hỏi tình huống xử lý DI với Hilt hoặc gRPC.",
            )
            return type("Resp", (), {"parsed": out_turn})()
        if schema is LLMFinalEvaluationOutput:
            out_final = LLMFinalEvaluationOutput(
                turn_feedback=TurnFeedback(
                    score_hint="partial",
                    key_takeaway="Nắm được khái niệm CI/CD cơ bản nhưng cần thêm thực tế.",
                ),
                closing_message="Cảm ơn bạn đã hoàn thành phiên phỏng vấn thử cùng Tech Lead!",
                rubric_breakdown=RubricBreakdown(
                    fundamentals=80, project_depth=85, communication=76
                ),
                summary_feedback=SummaryFeedback(
                    strengths=["Hiểu sâu dự án Android thực tế trên GitHub"],
                    improvements=["Cần đào sâu hơn về thiết kế gRPC và CI/CD"],
                    recommended_topics=["Protobuf & gRPC trên Android", "GitHub Actions"],
                ),
            )
            return type("Resp", (), {"parsed": out_final})()
        raise AssertionError(f"Unexpected schema: {schema}")

    async def generate_content_stream(self, *, model: str, contents: Any, config: Any) -> Any:
        self.used_models.append(model)

        async def _iter() -> Any:
            pieces = ("Cảm ơn chia sẻ. ", "Ở câu tiếp theo, ", "bạn thiết kế ra sao?")
            for piece in pieces:
                yield type("Chunk", (), {"text": piece})()

        return _iter()


def _sample_profile(user_id: str) -> dict[str, Any]:
    return {
        "id": str(uuid4()),
        "user_id": user_id,
        "headline": "Fresher Android Developer",
        "years_of_experience": 0.5,
        "skills": [
            {"name": "Kotlin", "verified_by": ["cv", "github"]},
            {"name": "Jetpack Compose", "verified_by": ["cv", "github"]},
            {"name": "SQL", "verified_by": ["cv"]},
        ],
        "experiences": [
            {
                "title": "JobRadar Android App",
                "organization": "Personal GitHub",
                "technologies": ["Kotlin", "Compose"],
                "description": "Built Clean Architecture Android app with StateFlow.",
            }
        ],
        "enrichment_summary": {
            "github_top_languages": ["Kotlin"],
            "github_highlights": ["Repo JobRadar: MVVM + Jetpack Compose + Coroutines"],
        },
    }


def test_interview_llm_schemas_compatible_with_gemini_t_schema() -> None:
    """All interview Structured Output schemas must convert cleanly via google-genai t_schema."""
    for cls in (LLMOpeningQuestionOutput, LLMTurnPlanOutput, LLMFinalEvaluationOutput):
        assert genai_transformers.t_schema(None, cls) is not None


def test_focus_area_selection_combines_github_and_missing_skills_without_repeats() -> None:
    """select_interview_focus_areas picks 2 GitHub skills + missing_skills and avoids repeats."""
    user_id = str(uuid4())
    profile = _sample_profile(user_id)
    job_ctx = {
        "required_skills": ["Kotlin", "Jetpack Compose", "Hilt", "gRPC", "CI/CD"],
        "missing_skills": ["Hilt", "gRPC", "CI/CD"],
    }
    focus = select_interview_focus_areas(profile, job_ctx, total_turns=5)
    assert focus == ["Kotlin", "Jetpack Compose", "Hilt", "gRPC", "CI/CD"]

    history = [
        {"role": "interviewer", "target_skill": "Kotlin"},
        {"role": "interviewer", "target_skill": "Jetpack Compose"},
    ]
    assert pick_next_unasked_skill(focus, history, current_skill="Jetpack Compose") == "Hilt"


def test_full_3_turn_mock_interview_flow_streaming_and_final_rubric() -> None:
    """Run 3-turn interview: start -> intermediate streaming turn -> final Rubric evaluation."""
    user_id = str(uuid4())
    match_id = str(uuid4())
    profile = _sample_profile(user_id)
    match_row = {
        "id": match_id,
        "job_posting_id": str(uuid4()),
        "missing_skills": ["Hilt", "gRPC"],
        "companies": {"name": "MoMo"},
        "job_postings": {
            "id": str(uuid4()),
            "title": "Fresher Android Engineer",
            "level": "fresher",
            "required_skills": ["Kotlin", "Jetpack Compose", "Hilt", "gRPC"],
            "description": "Develop high-traffic Android payment features.",
        },
        "candidate_profiles": profile,
    }
    repo = InMemoryInterviewRepo()
    fake_models = FakeGeminiModels()
    fake_gemini = type("Gemini", (), {"aio": type("Aio", (), {"models": fake_models})()})()
    agent = MockInterviewAgent(
        interview_repo=repo,  # type: ignore[arg-type]
        match_repo=StubMatchRepo(match_row),  # type: ignore[arg-type]
        profile_repo=StubProfileRepo(profile),  # type: ignore[arg-type]
        gemini_client=fake_gemini,  # type: ignore[arg-type]
    )

    async def _run() -> None:
        session = await agent.start_session(user_id, match_id=match_id, total_turns=3)
        sid = str(session.id)
        assert session.status == "IN_PROGRESS" and session.current_turn == 1
        assert len(session.focus_areas) == 3 and len(session.turns) == 1
        assert "JobRadar" in session.turns[0].content

        events_t1 = [
            ev
            async for ev in agent.stream_candidate_turn(
                sid, user_id, answer_text="Tôi dùng viewModelScope."
            )
        ]
        token_deltas = [e["data"]["delta"] for e in events_t1 if e["event"] == "token"]
        assert len(token_deltas) == 3
        complete_1 = next(e["data"] for e in events_t1 if e["event"] == "turn_complete")
        assert complete_1["turn_number"] == 2 and complete_1["is_final_turn"] is False
        assert complete_1["target_skill"] != "Kotlin"

        await agent.process_candidate_turn(sid, user_id, answer_text="Tôi dùng @HiltViewModel.")

        events_t3 = [
            ev
            async for ev in agent.stream_candidate_turn(
                sid, user_id, answer_text="Tôi dùng GitHub Actions."
            )
        ]
        eval_ev = next(e["data"] for e in events_t3 if e["event"] == "evaluation")
        expected_score = compute_weighted_interview_score(
            RubricBreakdown(fundamentals=80, project_depth=85, communication=76)
        )
        assert eval_ev["overall_score"] == expected_score == 81
        assert eval_ev["rubric_breakdown"] == {
            "fundamentals": 80,
            "project_depth": 85,
            "communication": 76,
        }
        done_ev = next(e["data"] for e in events_t3 if e["event"] == "done")
        assert done_ev["session_status"] == "COMPLETED"
        assert all(m == "gemini-3.5-flash-lite" for m in fake_models.used_models)

        detail = await agent.get_session_detail(sid, user_id)
        assert detail.status == "COMPLETED" and detail.overall_score == 81
        assert len(detail.turns) == 6

    asyncio.run(_run())
