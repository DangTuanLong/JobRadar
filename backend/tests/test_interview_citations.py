"""Unit & SSE tests for Phase 7.4 Turn-Cited Mock Interview Feedback & 3-Pillar Rubric."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest
from google.genai import _transformers as genai_transformers

from app.agents.interview.citation_verifier import (
    verify_and_enrich_summary_feedback,
    verify_and_enrich_turn_feedback,
)
from app.api.v1.interviews import get_interview_service
from app.core.security import AuthenticatedUser, get_current_user
from app.main import app
from app.prompts.interview_prompts import (
    build_final_evaluation_prompt,
    build_turn_evaluation_prompt,
)
from app.schemas import interview as dto
from app.services.explainability import audit_claim_specificity
from app.services.interview_service import InterviewService, format_sse_event


def _sample_profile(user_id: str | None = None) -> dict[str, Any]:
    repo = {
        "name": "JobRadar", "html_url": "https://github.com/dev/JobRadar", "language": "Kotlin",
        "stars": 14, "topics": ["coroutines", "compose"],
        "description": "Android MVVM app using viewModelScope and StateFlow",
    }
    exp_item = {
        "title": "JobRadar Android", "organization": "Personal",
        "technologies": ["Kotlin", "Jetpack Compose", "Coroutines"],
        "description": "Xây dựng ứng dụng Android MVVM với StateFlow và OkHttp SSE.",
    }
    return {
        "id": str(uuid4()), "user_id": user_id or str(uuid4()),
        "headline": "Fresher Android Developer", "years_of_experience": 1.0,
        "skills": [{"name": "Kotlin", "verified_by": ["cv", "github"]}],
        "experiences": [exp_item],
        "enrichment_summary": {"github_top_languages": ["Kotlin"], "github_repos": [repo]},
    }


def _sample_job_ctx() -> dict[str, Any]:
    return {
        "company_name": "MoMo", "job_title": "Fresher Android Engineer", "job_level": "fresher",
        "required_skills": ["Kotlin", "Jetpack Compose", "Hilt", "gRPC", "CI/CD"],
        "missing_skills": ["Hilt", "gRPC", "CI/CD"],
        "job_description": "Phát triển tính năng ví điện tử Android với Kotlin & gRPC.",
    }


def _five_turn_history() -> list[dict[str, Any]]:
    pairs = [
        (1, "Kotlin", "Quản lý Coroutines ra sao?", "Em dùng viewModelScope và StateFlow."),
        (2, "Jetpack Compose", "Tối ưu recomposition?", "Em dùng remember và key ổn định."),
        (3, "Hilt", "Phân tách DI scope?", "Em tách @Singleton và @ViewModelScoped."),
        (4, "gRPC", "Xử lý gRPC đứt mạng?", "Em dùng Protobuf, HTTP/2 keepalive và backoff."),
    ]
    rows = [
        {"turn_number": t, "role": role, "target_skill": sk, "content": txt}
        for t, sk, q_txt, a_txt in pairs
        for role, txt in (("interviewer", q_txt), ("candidate", a_txt))
    ]
    rows.append({"turn_number": 5, "role": "interviewer", "target_skill": "CI/CD", "content": "?"})
    return rows


def test_phase_74_schemas_backward_compat_and_gemini_t_schema() -> None:
    """New schemas must inline cleanly in google-genai t_schema and deserialize legacy rows."""
    for cls in (dto.LLMOpeningQuestionOutput, dto.LLMTurnPlanOutput, dto.LLMFinalEvaluationOutput):
        schema = genai_transformers.t_schema(None, cls)
        assert schema is not None and schema.defs is None and schema.ref is None

    raw_tf = {"score_hint": "good", "key_takeaway": "Giải thích rõ."}
    legacy_tf = dto.TurnFeedback.model_validate(raw_tf)
    assert legacy_tf.demonstrated_proof is None and legacy_tf.reference_anchor is None

    legacy_sf = dto.SummaryFeedback.model_validate(
        {"strengths": ["Vững Kotlin"], "improvements": None, "pillar_rationales": None}
    )
    assert legacy_sf.improvements == [] and legacy_sf.cited_strengths == []


def test_prompts_enforce_anti_vagueness_and_turn_citations() -> None:
    """Turn and Final prompts must forbid vague filler and require [Lượt #X] & proof fields."""
    profile, job_ctx = _sample_profile(), _sample_job_ctx()
    p_turn = build_turn_evaluation_prompt(
        profile=profile, job_context=job_ctx, turns_history=[], current_turn=1, total_turns=5,
        current_skill="Kotlin", answer_text="Dùng viewModelScope.", next_skill="Hilt",
    )
    assert "demonstrated_proof" in p_turn and "missing_mechanics" in p_turn
    assert "reference_anchor" in p_turn and "JobRadar" in p_turn

    p_final = build_final_evaluation_prompt(
        profile=profile, job_context=job_ctx, turns_history=_five_turn_history(),
        total_turns=5, current_skill="CI/CD", answer_text="Chạy GitHub Actions chạy unit test.",
    )
    assert "Giao tiếp khá tốt" in p_final and "Nắm kiến thức ổn" in p_final
    assert "pillar_rationales" in p_final and "1..5" in p_final


def test_turn_feedback_verifier_enriches_omitted_fields_and_grounds_anchor() -> None:
    """Verifier populates proof, missing_mechanics, and GitHub/JD anchor with 0 LLM calls."""
    raw = dto.TurnFeedback(score_hint="partial", key_takeaway="Trả lời khá tốt.")
    verified = verify_and_enrich_turn_feedback(
        raw, answer_text="Em dùng viewModelScope và StateFlow để quản lý vòng đời UI.",
        current_skill="Kotlin", profile=_sample_profile(), job_context=_sample_job_ctx(),
    )
    assert verified.demonstrated_proof is not None
    assert "viewModelScope" in verified.demonstrated_proof
    assert verified.missing_mechanics is not None and "edge cases" in verified.missing_mechanics
    assert verified.reference_anchor is not None and "GitHub: JobRadar" in verified.reference_anchor
    assert audit_claim_specificity(verified.key_takeaway, {"kotlin", "stateflow"}).is_specific


def test_five_turn_citation_filter_strips_hallucinated_turns_and_enriches_vague_rubric() -> None:
    """In a 5-turn session, [2, 6] filters to [2]; all-invalid [7, 8] remaps to matching turn."""
    rubric = dto.RubricBreakdown(fundamentals=82, project_depth=86, communication=78)
    raw_summary = dto.SummaryFeedback(
        strengths=["Nắm kiến thức ổn"], improvements=["Cần cải thiện thêm về gRPC"],
        recommended_topics=["gRPC Retry Policy", "GitHub Actions Matrix"],
        pillar_rationales=dto.RubricPillarRationales(
            fundamentals=dto.PillarEvaluationDetail(
                score=10, rationale="Ở [Lượt #6] nắm kiến thức ổn.", cited_turns=[2, 6]
            ),
            project_depth=dto.PillarEvaluationDetail(
                score=86, cited_turns=[0, -1, 99],
                rationale="Áp dụng viewModelScope và StateFlow sát kiến trúc Android.",
            ),
            communication=dto.PillarEvaluationDetail(score=78, rationale="Giao tiếp khá tốt"),
        ),
        cited_strengths=[dto.CitedFeedbackItem(
            claim="Ở Lượt #6 giải thích rõ remember để giảm recomposition trong Compose",
            cited_turns=[2, 6],
        )],
        cited_improvements=[dto.CitedFeedbackItem(
            claim="Cần làm rõ hơn cơ chế retry backoff cho luồng gRPC streaming",
            cited_turns=[7, 8],
        )],
    )
    verified = verify_and_enrich_summary_feedback(
        raw_summary, rubric=rubric, turns_history=_five_turn_history(),
        current_turn=5, total_turns=5, current_skill="CI/CD",
        answer_text="Em cấu hình GitHub Actions chạy ruff và pytest tự động trên mỗi PR.",
        profile=_sample_profile(), job_context=_sample_job_ctx(),
    )
    assert verified.pillar_rationales is not None
    fund = verified.pillar_rationales.fundamentals
    assert fund.score == 82 and fund.cited_turns == [2]
    assert "#6" not in fund.rationale and "Lượt 6" not in fund.rationale
    assert any("Jetpack Compose" in q or "remember" in q for q in fund.turn_quotes)
    assert verified.pillar_rationales.project_depth.cited_turns == [1]
    comm = verified.pillar_rationales.communication
    assert all(1 <= t <= 5 for t in comm.cited_turns)
    assert audit_claim_specificity(comm.rationale, {"kotlin", "grpc", "ci/cd"}).is_specific

    assert verified.cited_strengths[0].cited_turns == [2]
    assert "#6" not in verified.cited_strengths[0].claim
    assert verified.cited_improvements[0].cited_turns == [4]
    assert "Protobuf" in verified.cited_improvements[0].evidence
    assert "[Lượt #2]" in verified.strengths[0] and "[Lượt #4]" in verified.improvements[0]


@pytest.mark.asyncio
async def test_sse_stream_carries_phase_74_fields_without_renaming_events() -> None:
    """SSE turn_complete & evaluation expose Phase 7.4 structures with 0 extra LLM calls."""
    uid, mid = str(uuid4()), str(uuid4())
    profile, job_ctx = _sample_profile(uid), _sample_job_ctx()
    sessions: dict[str, dict[str, Any]] = {}
    turns: list[dict[str, Any]] = []

    class _Repo:
        async def create_session(self, **kw: Any) -> dict[str, Any]:
            sid = str(uuid4())
            sessions[sid] = {"id": sid, "status": "IN_PROGRESS", "current_turn": 1, **kw}
            return dict(sessions[sid])
        async def get_session_for_user(self, sid: str, u: str) -> dict[str, Any] | None:
            if not (row := sessions.get(sid)) or row["user_id"] != u:
                return None
            jp = {**job_ctx, "title": job_ctx["job_title"], "companies": {"name": "MoMo"}}
            return {**row, "job_postings": jp}
        async def list_active_sessions_for_user(self, _u: str) -> list[dict[str, Any]]:
            return []
        async def update_session_for_user(self, sid: str, _u: str, up: dict[str, Any]) -> Any:
            sessions[sid].update(up)
            return dict(sessions[sid])
        async def create_turn(self, **kw: Any) -> dict[str, Any]:
            turns.append(rec := {"id": str(uuid4()), **kw})
            return rec
        async def list_turns_for_session(self, sid: str, _u: str) -> list[dict[str, Any]]:
            return [dict(t) for t in turns if t["session_id"] == sid]

    class _FakeModels:
        calls = 0

        async def generate_content(self, *, model: str, contents: Any, config: Any) -> Any:
            self.calls += 1
            sc = config.response_schema
            if sc is dto.LLMOpeningQuestionOutput:
                out: Any = dto.LLMOpeningQuestionOutput(
                    opening_question="Chào bạn! Trong JobRadar bạn dùng StateFlow thế nào?",
                    target_skill="Kotlin",
                )
            elif sc is dto.LLMTurnPlanOutput:
                tf = dto.TurnFeedback(score_hint="partial", key_takeaway="Khá tốt.")
                out = dto.LLMTurnPlanOutput(turn_feedback=tf, follow_up_angle="Chuyển sang Hilt.")
            else:
                rb = dto.RubricBreakdown(fundamentals=85, project_depth=88, communication=80)
                sf_raw = dto.SummaryFeedback(
                    strengths=["Hiểu rõ StateFlow"], improvements=["Đào sâu Hilt"]
                )
                out = dto.LLMFinalEvaluationOutput(
                    turn_feedback=dto.TurnFeedback(score_hint="good", key_takeaway="Trả lời ổn."),
                    closing_message="Cảm ơn bạn đã hoàn thành buổi phỏng vấn!",
                    rubric_breakdown=rb, summary_feedback=sf_raw,
                )
            return type("R", (), {"parsed": out})()

        async def generate_content_stream(self, **_kw: Any) -> Any:
            async def _gen() -> Any:
                yield type("C", (), {"text": "Ở Hilt bạn phân tách scope ra sao?"})()

            return _gen()

    fake_models = _FakeModels()
    match_row = {
        "id": mid, "job_posting_id": str(uuid4()), "missing_skills": ["Hilt"],
        "companies": {"name": "MoMo"}, "candidate_profiles": profile,
        "job_postings": {"title": "Android Engineer", "required_skills": ["Kotlin", "Hilt"]},
    }

    async def _get_match(_m: str, _u: str) -> dict[str, Any]:
        return match_row
    async def _get_prof(_u: str) -> dict[str, Any]:
        return profile
    svc = InterviewService(
        interview_repo=_Repo(),  # type: ignore[arg-type]
        match_repo=type("M", (), {"get_match_detail_for_user": staticmethod(_get_match)})(),  # type: ignore[arg-type]
        profile_repo=type("P", (), {"get_latest_profile": staticmethod(_get_prof)})(),  # type: ignore[arg-type]
        gemini_client=type("G", (), {"aio": type("A", (), {"models": fake_models})()})(),  # type: ignore[arg-type]
    )
    app.dependency_overrides[get_interview_service] = lambda: svc
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(user_id=uid)
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            body = {"match_id": mid, "total_turns": 3}
            r0 = await client.post("/api/v1/interviews/sessions", json=body)
            url = f"/api/v1/interviews/sessions/{r0.json()['data']['id']}/turns/stream"
            r1 = await client.post(url, json={"answer_text": "Em dùng viewModelScope & StateFlow."})
            f1 = _decode_sse(r1.text)
            assert [e for e, _ in f1] == ["token", "turn_complete", "done"]
            tf_1 = f1[1][1]["turn_feedback"]
            assert all(tf_1[k] for k in ("demonstrated_proof", "missing_mechanics"))
            assert tf_1["reference_anchor"]
            await client.post(url, json={"answer_text": "Em dùng @HiltViewModel và @Singleton."})
            r3 = await client.post(url, json={"answer_text": "Em viết unit test cho ViewModel."})
            f3 = _decode_sse(r3.text)
            assert [e for e, _ in f3] == ["token", "turn_complete", "evaluation", "done"]
            sf = f3[2][1]["summary_feedback"]
            pillars = {"fundamentals", "project_depth", "communication"}
            assert set(sf["pillar_rationales"]) == pillars
            assert sf["cited_strengths"][0]["cited_turns"] == [1]
            assert "[Lượt #1]" in sf["strengths"][0] and fake_models.calls == 4
    finally:
        app.dependency_overrides.pop(get_interview_service, None)
        app.dependency_overrides.pop(get_current_user, None)

    raw_ev = {"turn_number": 2, "turn_feedback": {"score_hint": "good", "key_takeaway": "Chuẩn."}}
    parsed_tf = _decode_sse(format_sse_event("turn_complete", raw_ev))[0][1]["turn_feedback"]
    assert "demonstrated_proof" in parsed_tf and "reference_anchor" in parsed_tf


def test_task_74_files_strictly_respect_300_line_ceiling() -> None:
    """Every created or updated Python file in Task 7.4 must remain <= 300 lines."""
    root = Path(__file__).resolve().parents[1]
    for rel in (
        "app/schemas/interview.py", "app/prompts/interview_prompts.py",
        "app/agents/interview/citation_verifier.py", "app/agents/interview/nodes.py",
        "app/services/interview_service.py", "tests/test_interview_citations.py",
    ):
        count = len((root / rel).read_text(encoding="utf-8").splitlines())
        assert count <= 300, f"{rel} exceeded 300 lines ({count})"


def _decode_sse(raw: str) -> list[tuple[str, dict[str, Any]]]:
    frames: list[tuple[str, dict[str, Any]]] = []
    for block in raw.strip().split("\n\n"):
        if block.strip():
            ev_l, data_l = block.splitlines()
            frames.append((ev_l.removeprefix("event: "), json.loads(data_l.removeprefix("data: "))))
    return frames
