"""LangGraph nodes and real-time Gemini token streamer for AI Mock Interviews."""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from typing import Any, Literal

from google import genai
from google.genai import types
from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, ValidationError

from app.agents.interview.citation_verifier import (
    verify_final_for_state,
    verify_turn_for_state,
)
from app.agents.interview.plan_store import normalize_planned_questions
from app.agents.interview.state import (
    FALLBACK_TOPICS,
    InterviewGraphState,
    pick_next_unasked_skill,
    select_interview_focus_areas,
)
from app.core.config import settings
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.prompts.interview_prompts import (
    INTERVIEWER_SYSTEM_INSTRUCTION,
    build_final_evaluation_prompt,
    build_opening_question_prompt,
    build_streaming_next_question_prompt,
    build_turn_evaluation_prompt,
)
from app.schemas.interview import (
    DEFAULT_INTERVIEW_TOTAL_TURNS,
    LLMFinalEvaluationOutput,
    LLMOpeningQuestionOutput,
    LLMTurnPlanOutput,
    compute_weighted_interview_score,
)
from app.services.gemini_client import (
    build_thinking_config,
    call_gemini_with_fallback,
    get_gemini_client,
)

logger = get_logger(__name__)


def _get_gemini_from_config(config: RunnableConfig | None) -> genai.Client:
    configurable = config.get("configurable") if config else None
    if isinstance(configurable, dict) and configurable.get("gemini_client") is not None:
        return configurable["gemini_client"]
    return get_gemini_client()


def _parse_structured(response: object, model_cls: type[BaseModel]) -> Any:
    parsed = getattr(response, "parsed", None)
    if isinstance(parsed, model_cls):
        return parsed
    if isinstance(parsed, dict):
        return model_cls.model_validate(parsed)
    raw_text = getattr(response, "text", None)
    if isinstance(raw_text, str) and raw_text.strip():
        return model_cls.model_validate_json(raw_text)
    raise ValueError(f"Empty or unparseable Gemini structured output for {model_cls.__name__}.")


async def _call_interview_structured(
    operation: str,
    prompt: str,
    schema_cls: type[BaseModel],
    gemini_client: genai.Client,
) -> Any:
    async def _invoke(model_name: str) -> Any:
        cfg = types.GenerateContentConfig(
            system_instruction=INTERVIEWER_SYSTEM_INSTRUCTION,
            response_mime_type="application/json",
            response_schema=schema_cls,
            thinking_config=build_thinking_config(model_name, "low"),
        )
        return await gemini_client.aio.models.generate_content(
            model=model_name,
            contents=prompt,
            config=cfg,
        )

    response = await call_gemini_with_fallback(
        operation,
        _invoke,
        primary_model=settings.GEMINI_MODEL_INTERVIEW,
        fallback_model=settings.GEMINI_MODEL_FALLBACK,
        timeout_seconds=settings.GEMINI_INTERVIEW_TIMEOUT_SECONDS,
    )
    try:
        return _parse_structured(response, schema_cls)
    except (ValidationError, ValueError) as exc:
        logger.warning("Gemini structured output failed during %s: %s", operation, exc)
        raise AppException(
            status_code=502,
            code="INTERVIEW_AI_PARSE_FAILED",
            message=f"Could not parse structured AI output during {operation}.",
        ) from exc


async def plan_focus_areas_node(state: InterviewGraphState) -> dict[str, Any]:
    """Compute personalized focus_areas and initial target_skill for Turn 1."""
    total_turns = int(state.get("total_turns") or DEFAULT_INTERVIEW_TOTAL_TURNS)
    focus = select_interview_focus_areas(
        state.get("candidate_profile") or {},
        state.get("job_context") or {},
        total_turns=total_turns,
    )
    return {"focus_areas": focus, "current_target_skill": focus[0]}


async def generate_opening_question_node(
    state: InterviewGraphState,
    config: RunnableConfig,
) -> dict[str, Any]:
    """Generate Turn 1 opening question and cohesive session question plan."""
    total_turns = int(state.get("total_turns") or DEFAULT_INTERVIEW_TOTAL_TURNS)
    focus = state.get("focus_areas") or [FALLBACK_TOPICS[0]]
    first_skill = str(state.get("current_target_skill") or focus[0])
    prompt = build_opening_question_prompt(
        profile=state.get("candidate_profile") or {},
        job_context=state.get("job_context") or {},
        focus_areas=focus,
        first_skill=first_skill,
        total_turns=total_turns,
        avoid_questions=state.get("avoid_questions"),
    )
    out: LLMOpeningQuestionOutput = await _call_interview_structured(
        "interview_opening_question",
        prompt,
        LLMOpeningQuestionOutput,
        _get_gemini_from_config(config),
    )
    opening_q = out.opening_question.strip()
    resolved_first = out.target_skill.strip() or first_skill
    planned = normalize_planned_questions(
        opening_question=opening_q,
        first_skill=resolved_first,
        focus_areas=focus,
        raw_upcoming=out.upcoming_questions,
        total_turns=total_turns,
    )
    return {
        "opening_question": opening_q,
        "current_target_skill": resolved_first,
        "planned_questions": planned,
        "session_status": "IN_PROGRESS",
    }


def route_turn_mode(state: InterviewGraphState) -> Literal["evaluate_final", "evaluate_turn"]:
    """Branch between intermediate follow-up turns and final 3-pillar Rubric grading."""
    current = int(state.get("current_turn") or 1)
    total = int(state.get("total_turns") or DEFAULT_INTERVIEW_TOTAL_TURNS)
    return "evaluate_final" if current >= total else "evaluate_turn"


async def evaluate_turn_node(
    state: InterviewGraphState,
    config: RunnableConfig,
) -> dict[str, Any]:
    """Evaluate candidate's intermediate answer and select non-repeating next_target_skill."""
    current_turn = int(state.get("current_turn") or 1)
    total_turns = int(state.get("total_turns") or DEFAULT_INTERVIEW_TOTAL_TURNS)
    history = state.get("turns_history") or []
    focus = state.get("focus_areas") or [FALLBACK_TOPICS[0]]
    current_skill = str(state.get("current_target_skill") or focus[0])
    next_skill = pick_next_unasked_skill(focus, history, current_skill=current_skill)

    prompt = build_turn_evaluation_prompt(
        profile=state.get("candidate_profile") or {},
        job_context=state.get("job_context") or {},
        turns_history=history,
        current_turn=current_turn,
        total_turns=total_turns,
        current_skill=current_skill,
        answer_text=str(state.get("answer_text") or ""),
        next_skill=next_skill,
        planned_next_question=state.get("planned_next_question"),
    )
    out: LLMTurnPlanOutput = await _call_interview_structured(
        "interview_turn_evaluation",
        prompt,
        LLMTurnPlanOutput,
        _get_gemini_from_config(config),
    )
    return {
        "turn_feedback": verify_turn_for_state(out.turn_feedback, state, current_skill),
        "next_target_skill": next_skill,
        "follow_up_angle": out.follow_up_angle.strip(),
        "is_final_turn": False,
        "session_status": "IN_PROGRESS",
    }


def route_after_turn_eval(state: InterviewGraphState) -> Literal["generate_next", "end"]:
    """Skip eager question generation when caller streams tokens via SSE."""
    return "end" if state.get("skip_question_generation") else "generate_next"


async def generate_next_question_node(
    state: InterviewGraphState,
    config: RunnableConfig,
) -> dict[str, Any]:
    """Collect streamed chunks into next_question for non-SSE callers."""
    chunks = [
        delta
        async for delta in stream_next_question_tokens(
            state=state,
            gemini_client=_get_gemini_from_config(config),
        )
    ]
    return {"next_question": "".join(chunks).strip()}


async def evaluate_final_rubric_node(
    state: InterviewGraphState,
    config: RunnableConfig,
) -> dict[str, Any]:
    """Grade all interview turns across the 3-pillar Rubric at the final turn."""
    total_turns = int(state.get("total_turns") or DEFAULT_INTERVIEW_TOTAL_TURNS)
    current_skill = str(state.get("current_target_skill") or FALLBACK_TOPICS[0])
    prompt = build_final_evaluation_prompt(
        profile=state.get("candidate_profile") or {},
        job_context=state.get("job_context") or {},
        turns_history=state.get("turns_history") or [],
        total_turns=total_turns,
        current_skill=current_skill,
        answer_text=str(state.get("answer_text") or ""),
    )
    out: LLMFinalEvaluationOutput = await _call_interview_structured(
        "interview_final_rubric",
        prompt,
        LLMFinalEvaluationOutput,
        _get_gemini_from_config(config),
    )
    verified_tf, verified_summary = verify_final_for_state(
        out, state, current_skill=current_skill, total_turns=total_turns
    )
    return {
        "turn_feedback": verified_tf,
        "closing_message": out.closing_message.strip(),
        "overall_score": compute_weighted_interview_score(out.rubric_breakdown),
        "rubric_breakdown": out.rubric_breakdown.model_dump(mode="json"),
        "summary_feedback": verified_summary,
        "is_final_turn": True,
        "session_status": "COMPLETED",
    }


async def stream_next_question_tokens(
    *,
    state: Mapping[str, Any],
    gemini_client: genai.Client | None = None,
) -> AsyncIterator[str]:
    """Async generator yielding live text chunks from GEMINI_MODEL_INTERVIEW (<1s TTFT)."""
    client = gemini_client if gemini_client is not None else get_gemini_client()
    prompt = build_streaming_next_question_prompt(
        profile=state.get("candidate_profile") or {},
        job_context=state.get("job_context") or {},
        turns_history=state.get("turns_history") or [],
        current_turn=int(state.get("current_turn") or 1),
        total_turns=int(state.get("total_turns") or DEFAULT_INTERVIEW_TOTAL_TURNS),
        answer_text=str(state.get("answer_text") or ""),
        next_skill=str(state.get("next_target_skill") or FALLBACK_TOPICS[0]),
        follow_up_angle=str(state.get("follow_up_angle") or ""),
        planned_next_question=state.get("planned_next_question"),
    )
    model_name = settings.GEMINI_MODEL_INTERVIEW.strip()
    cfg = types.GenerateContentConfig(
        system_instruction=INTERVIEWER_SYSTEM_INSTRUCTION,
        thinking_config=build_thinking_config(model_name, "low"),
    )
    stream = await client.aio.models.generate_content_stream(
        model=model_name,
        contents=prompt,
        config=cfg,
    )
    async for chunk in stream:
        delta = getattr(chunk, "text", None)
        if isinstance(delta, str) and delta:
            yield delta
