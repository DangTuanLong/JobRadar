"""Compiled LangGraph workflows and stateful orchestrator for AI Mock Interviews."""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from typing import Any

from google import genai
from langgraph.graph import END, START, StateGraph

from app.agents.interview.nodes import (
    evaluate_final_rubric_node,
    evaluate_turn_node,
    generate_next_question_node,
    generate_opening_question_node,
    plan_focus_areas_node,
    route_after_turn_eval,
    route_turn_mode,
    stream_next_question_tokens,
)
from app.agents.interview.state import (
    InterviewGraphState,
    InterviewJobContext,
    extract_job_context,
    to_session_response,
)
from app.core.exceptions import AppException
from app.db.repositories.interview_repository import InterviewRepository
from app.db.repositories.match_repository import MatchRepository
from app.db.repositories.profile_repository import ProfileRepository
from app.schemas.interview import DEFAULT_INTERVIEW_TOTAL_TURNS, InterviewSessionResponse


def build_start_session_graph() -> Any:
    """Compile LangGraph StateGraph for initializing an interview session and Turn 1."""
    builder = StateGraph(InterviewGraphState)
    builder.add_node("plan_focus_areas", plan_focus_areas_node)
    builder.add_node("generate_opening_question", generate_opening_question_node)
    builder.add_edge(START, "plan_focus_areas")
    builder.add_edge("plan_focus_areas", "generate_opening_question")
    builder.add_edge("generate_opening_question", END)
    return builder.compile()


def build_interview_turn_graph() -> Any:
    """Compile LangGraph StateGraph for candidate turn evaluation and final Rubric grading."""
    builder = StateGraph(InterviewGraphState)
    builder.add_node("evaluate_turn", evaluate_turn_node)
    builder.add_node("generate_next", generate_next_question_node)
    builder.add_node("evaluate_final", evaluate_final_rubric_node)

    builder.add_conditional_edges(
        START,
        route_turn_mode,
        {"evaluate_turn": "evaluate_turn", "evaluate_final": "evaluate_final"},
    )
    builder.add_conditional_edges(
        "evaluate_turn",
        route_after_turn_eval,
        {"generate_next": "generate_next", "end": END},
    )
    builder.add_edge("generate_next", END)
    builder.add_edge("evaluate_final", END)
    return builder.compile()


start_session_graph = build_start_session_graph()
interview_turn_graph = build_interview_turn_graph()


class MockInterviewAgent:
    """Stateful multi-turn Mock Interview orchestrator backed by LangGraph + Supabase REST."""

    def __init__(
        self,
        *,
        interview_repo: InterviewRepository | None = None,
        match_repo: MatchRepository | None = None,
        profile_repo: ProfileRepository | None = None,
        gemini_client: genai.Client | None = None,
    ) -> None:
        self._repo = interview_repo if interview_repo is not None else InterviewRepository()
        self._match_repo = match_repo if match_repo is not None else MatchRepository()
        self._profile_repo = profile_repo if profile_repo is not None else ProfileRepository()
        self._gemini = gemini_client

    async def _resolve_start_inputs(
        self, user_id: str, match_id: str | None, job_posting_id: str | None
    ) -> tuple[dict[str, Any], str | None, str | None, InterviewJobContext]:
        if match_id:
            match_row = await self._match_repo.get_match_detail_for_user(match_id, user_id)
            if match_row is None:
                raise AppException(404, "MATCH_NOT_FOUND", "Match result not found.")
            profile = match_row.get("candidate_profiles")
            if not isinstance(profile, Mapping):
                raise AppException(404, "PROFILE_NOT_FOUND", "Candidate profile not found.")
            jp = match_row.get("job_postings")
            jp_dict = jp if isinstance(jp, dict) else {}
            comp = match_row.get("companies")
            comp_dict = comp if isinstance(comp, dict) else {}
            resolved_jp_id = str(match_row.get("job_posting_id") or jp_dict.get("id") or "") or None
            ctx = extract_job_context(
                {"job_postings": {**jp_dict, "companies": comp_dict}},
                missing_skills=list(match_row.get("missing_skills") or []),
            )
            return dict(profile), match_id, resolved_jp_id, ctx

        if not job_posting_id:
            raise AppException(400, "MISSING_INTERVIEW_TARGET", "Target match or JD is required.")
        profile_row = await self._profile_repo.get_latest_profile(user_id)
        if profile_row is None:
            raise AppException(404, "PROFILE_NOT_FOUND", "Candidate profile not found.")
        jp_row = await self._repo.get_job_posting_with_company(job_posting_id)
        if jp_row is None:
            raise AppException(404, "JOB_POSTING_NOT_FOUND", "Job posting not found.")
        job_ctx = extract_job_context({"job_postings": jp_row})
        return dict(profile_row), None, job_posting_id, job_ctx

    async def start_session(
        self,
        user_id: str,
        *,
        match_id: str | None = None,
        job_posting_id: str | None = None,
        total_turns: int = DEFAULT_INTERVIEW_TOTAL_TURNS,
    ) -> InterviewSessionResponse:
        """Initialize an interview session, persist metadata + Turn 1, and return DTO."""
        profile, m_id, jp_id, job_ctx = await self._resolve_start_inputs(
            user_id, match_id, job_posting_id
        )
        init_state: InterviewGraphState = {
            "user_id": user_id,
            "total_turns": total_turns,
            "candidate_profile": profile,
            "job_context": job_ctx,
        }
        result = await start_session_graph.ainvoke(
            init_state, config={"configurable": {"gemini_client": self._gemini}}
        )
        session_row = await self._repo.create_session(
            user_id=user_id,
            profile_id=str(profile["id"]),
            match_id=m_id,
            job_posting_id=jp_id,
            total_turns=total_turns,
            focus_areas=list(result.get("focus_areas") or []),
        )
        turn_row = await self._repo.create_turn(
            session_id=str(session_row["id"]),
            turn_number=1,
            role="interviewer",
            content=str(result["opening_question"]),
            target_skill=str(result.get("current_target_skill") or ""),
        )
        jp_meta = {"title": job_ctx["job_title"], "companies": {"name": job_ctx["company_name"]}}
        return to_session_response({**session_row, "job_postings": jp_meta}, [turn_row])

    async def get_session_detail(self, session_id: str, user_id: str) -> InterviewSessionResponse:
        """Load owned interview session along with its chronological turn history."""
        session_row = await self._repo.get_session_for_user(session_id, user_id)
        if session_row is None:
            raise AppException(404, "SESSION_NOT_FOUND", "Interview session not found.")
        turns = await self._repo.list_turns_for_session(session_id, user_id)
        return to_session_response(session_row, turns)

    async def stream_candidate_turn(
        self,
        session_id: str,
        user_id: str,
        *,
        answer_text: str,
        input_mode: str = "text",
    ) -> AsyncIterator[dict[str, Any]]:
        """Process candidate turn through LangGraph and stream SSE-ready event dicts."""
        session = await self._repo.get_session_for_user(session_id, user_id)
        if session is None:
            raise AppException(404, "SESSION_NOT_FOUND", "Interview session not found.")
        if session.get("status") != "IN_PROGRESS":
            raise AppException(409, "SESSION_ALREADY_ENDED", "Session is no longer active.")

        profile = await self._profile_repo.get_latest_profile(user_id) or {}
        turns = await self._repo.list_turns_for_session(session_id, user_id)
        current_turn = int(session.get("current_turn") or 1)
        total_turns = int(session.get("total_turns") or DEFAULT_INTERVIEW_TOTAL_TURNS)
        last_ask = next((t for t in reversed(turns) if t.get("role") == "interviewer"), {})
        focus_list = list(session.get("focus_areas") or [])
        current_skill = str(last_ask.get("target_skill") or (focus_list[0] if focus_list else ""))

        eval_state = await interview_turn_graph.ainvoke(
            {
                "session_id": session_id,
                "user_id": user_id,
                "current_turn": current_turn,
                "total_turns": total_turns,
                "candidate_profile": dict(profile),
                "job_context": extract_job_context(session),
                "focus_areas": focus_list,
                "turns_history": turns,
                "current_target_skill": current_skill,
                "answer_text": answer_text.strip(),
                "input_mode": input_mode,
                "skip_question_generation": True,
            },
            config={"configurable": {"gemini_client": self._gemini}},
        )

        await self._repo.create_turn(
            session_id=session_id,
            turn_number=current_turn,
            role="candidate",
            content=answer_text.strip(),
            target_skill=current_skill,
            turn_feedback=eval_state.get("turn_feedback"),
        )

        if eval_state.get("is_final_turn"):
            closing = str(eval_state.get("closing_message") or "")
            if closing:
                yield {"event": "token", "data": {"delta": closing}}
            await self._repo.update_session_for_user(
                session_id,
                user_id,
                {
                    "status": "COMPLETED",
                    "overall_score": eval_state["overall_score"],
                    "rubric_breakdown": eval_state["rubric_breakdown"],
                    "summary_feedback": eval_state["summary_feedback"],
                },
            )
            yield {
                "event": "turn_complete",
                "data": {
                    "turn_number": current_turn,
                    "next_question": closing,
                    "target_skill": current_skill,
                    "turn_feedback": eval_state.get("turn_feedback"),
                    "is_final_turn": True,
                },
            }
            yield {
                "event": "evaluation",
                "data": {
                    "overall_score": eval_state["overall_score"],
                    "rubric_breakdown": eval_state["rubric_breakdown"],
                    "summary_feedback": eval_state["summary_feedback"],
                },
            }
            yield {"event": "done", "data": {"session_status": "COMPLETED"}}
            return

        chunks: list[str] = []
        token_stream = stream_next_question_tokens(state=eval_state, gemini_client=self._gemini)
        async for delta in token_stream:
            chunks.append(delta)
            yield {"event": "token", "data": {"delta": delta}}

        next_question = "".join(chunks).strip()
        next_turn = current_turn + 1
        next_skill = str(eval_state.get("next_target_skill") or "")
        await self._repo.create_turn(
            session_id=session_id,
            turn_number=next_turn,
            role="interviewer",
            content=next_question,
            target_skill=next_skill,
        )
        await self._repo.update_session_for_user(session_id, user_id, {"current_turn": next_turn})
        yield {
            "event": "turn_complete",
            "data": {
                "turn_number": next_turn,
                "next_question": next_question,
                "target_skill": next_skill,
                "turn_feedback": eval_state.get("turn_feedback"),
                "is_final_turn": False,
            },
        }
        yield {"event": "done", "data": {"session_status": "IN_PROGRESS"}}

    async def process_candidate_turn(
        self,
        session_id: str,
        user_id: str,
        *,
        answer_text: str,
        input_mode: str = "text",
    ) -> dict[str, Any]:
        """Execute a candidate turn to completion and return aggregated turn/rubric payload."""
        events = [
            ev
            async for ev in self.stream_candidate_turn(
                session_id, user_id, answer_text=answer_text, input_mode=input_mode
            )
        ]
        turn_complete = next((e["data"] for e in events if e["event"] == "turn_complete"), {})
        evaluation = next((e["data"] for e in events if e["event"] == "evaluation"), None)
        return {"turn_complete": turn_complete, "evaluation": evaluation}
