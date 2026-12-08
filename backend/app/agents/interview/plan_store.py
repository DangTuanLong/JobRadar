"""Fault-tolerant local JSON store for per-session Mock Interview question plans."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)

DEFAULT_PLAN_CACHE_PATH = Path(__file__).resolve().parents[3] / ".cache" / "interview_plans.json"
MAX_CACHED_SESSIONS = 30
_PROFILE_SNAPSHOT_KEYS = (
    "headline",
    "years_of_experience",
    "skills",
    "experiences",
    "enrichment_summary",
)


def normalize_planned_questions(
    *,
    opening_question: str,
    first_skill: str,
    focus_areas: Sequence[str],
    raw_upcoming: Sequence[Any],
    total_turns: int,
) -> list[dict[str, Any]]:
    """Normalize Turn 1 + upcoming Turns 2..N into an ordered plan aligned with focus_areas."""
    clean_opening = opening_question.strip()
    clean_first = first_skill.strip() or (focus_areas[0] if focus_areas else "Technical Depth")
    normalized: list[dict[str, Any]] = [
        {"turn_number": 1, "target_skill": clean_first, "core_question": clean_opening}
    ]
    if not raw_upcoming or total_turns <= 1:
        return normalized

    by_turn: dict[int, Any] = {}
    ordered_items: list[Any] = []
    for item in raw_upcoming:
        ordered_items.append(item)
        t_no = getattr(item, "turn_number", None)
        if t_no is None and isinstance(item, Mapping):
            t_no = item.get("turn_number")
        if isinstance(t_no, int) and t_no not in by_turn:
            by_turn[t_no] = item

    for turn_no in range(2, total_turns + 1):
        candidate = by_turn.get(turn_no)
        if candidate is None and (turn_no - 2) < len(ordered_items):
            candidate = ordered_items[turn_no - 2]
        if candidate is None:
            continue

        raw_q = (
            candidate.get("core_question")
            if isinstance(candidate, Mapping)
            else getattr(candidate, "core_question", "")
        )
        raw_skill = (
            candidate.get("target_skill")
            if isinstance(candidate, Mapping)
            else getattr(candidate, "target_skill", "")
        )
        core_q = str(raw_q or "").strip()
        if not core_q:
            continue

        aligned_skill = (
            str(focus_areas[turn_no - 1]).strip()
            if (turn_no - 1) < len(focus_areas) and str(focus_areas[turn_no - 1]).strip()
            else str(raw_skill or "").strip() or clean_first
        )
        normalized.append(
            {
                "turn_number": turn_no,
                "target_skill": aligned_skill,
                "core_question": core_q,
            }
        )
    return normalized


class InterviewPlanStore:
    """Persists session question plans locally with silent fallback if cache is missing/deleted."""

    def __init__(self, cache_path: Path | None = None) -> None:
        self._path = cache_path if cache_path is not None else DEFAULT_PLAN_CACHE_PATH

    @property
    def cache_path(self) -> Path:
        return self._path

    def _read_sessions(self) -> dict[str, dict[str, Any]]:
        if not self._path.is_file():
            return {}
        try:
            payload = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError) as exc:
            logger.debug("Skipping unreadable interview plan cache: %s", exc)
            return {}
        raw_sessions = payload.get("sessions") if isinstance(payload, Mapping) else None
        if not isinstance(raw_sessions, Mapping):
            return {}
        return {
            str(sid): dict(entry)
            for sid, entry in raw_sessions.items()
            if isinstance(entry, Mapping)
        }

    def _write_sessions(self, sessions: dict[str, dict[str, Any]]) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            sorted_items = sorted(
                sessions.items(),
                key=lambda pair: str(pair[1].get("created_at") or ""),
                reverse=True,
            )[:MAX_CACHED_SESSIONS]
            trimmed = dict(reversed(sorted_items))
            tmp_path = self._path.with_suffix(f".{os.getpid()}.tmp")
            tmp_path.write_text(
                json.dumps({"sessions": trimmed}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(tmp_path, self._path)
        except (OSError, ValueError, TypeError) as exc:
            logger.debug("Could not write interview plan cache: %s", exc)

    def save_session_plan(
        self,
        *,
        session_row: Mapping[str, Any],
        company_id: str | None,
        profile: Mapping[str, Any],
        job_context: Mapping[str, Any],
        planned_questions: Sequence[Mapping[str, Any]],
    ) -> None:
        """Persist a compact session question plan snapshot keyed by session_id."""
        session_id = str(session_row.get("id") or "").strip()
        if not session_id or not planned_questions:
            return
        sessions = self._read_sessions()
        profile_snapshot = {k: profile.get(k) for k in _PROFILE_SNAPSHOT_KEYS if k in profile}
        sessions[session_id] = {
            "session_id": session_id,
            "user_id": str(session_row.get("user_id") or ""),
            "match_id": session_row.get("match_id"),
            "job_posting_id": session_row.get("job_posting_id"),
            "company_id": company_id,
            "company_name": str(job_context.get("company_name") or ""),
            "job_title": str(job_context.get("job_title") or ""),
            "job_level": str(job_context.get("job_level") or ""),
            "total_turns": int(session_row.get("total_turns") or len(planned_questions)),
            "focus_areas": list(session_row.get("focus_areas") or []),
            "created_at": datetime.now(UTC).isoformat(),
            "profile_snapshot": profile_snapshot,
            "job_context": dict(job_context),
            "questions": [dict(q) for q in planned_questions],
        }
        self._write_sessions(sessions)

    def get_planned_question(self, session_id: str, turn_number: int) -> str | None:
        """Return the planned core question for (session_id, turn_number), or None if absent."""
        entry = self._read_sessions().get(str(session_id))
        if not isinstance(entry, Mapping):
            return None
        for item in entry.get("questions") or []:
            if isinstance(item, Mapping) and int(item.get("turn_number") or 0) == turn_number:
                question = str(item.get("core_question") or "").strip()
                return question or None
        return None

    def get_recent_questions(
        self,
        user_id: str,
        *,
        match_id: str | None = None,
        job_posting_id: str | None = None,
        company_id: str | None = None,
        limit: int = 5,
    ) -> list[str]:
        """Collect recent planned questions for the same user & target to avoid repeats."""
        if not user_id:
            return []
        collected: list[str] = []
        seen: set[str] = set()
        for plan in self.list_plans():
            if str(plan.get("user_id") or "") != user_id:
                continue
            same_match = bool(match_id and str(plan.get("match_id") or "") == match_id)
            same_jp = bool(
                job_posting_id and str(plan.get("job_posting_id") or "") == job_posting_id
            )
            same_comp = bool(company_id and str(plan.get("company_id") or "") == company_id)
            if not (same_match or same_jp or same_comp):
                continue
            for item in plan.get("questions") or []:
                if not isinstance(item, Mapping):
                    continue
                q_text = str(item.get("core_question") or "").strip()
                if q_text and q_text.lower() not in seen:
                    seen.add(q_text.lower())
                    collected.append(q_text)
                    if len(collected) >= limit:
                        return collected
        return collected

    def list_plans(self) -> list[dict[str, Any]]:
        """Return all cached session plans ordered from newest to oldest."""
        sessions = self._read_sessions()
        return sorted(
            sessions.values(),
            key=lambda item: str(item.get("created_at") or ""),
            reverse=True,
        )


default_plan_store = InterviewPlanStore()
