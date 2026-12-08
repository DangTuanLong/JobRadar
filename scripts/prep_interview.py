"""Standalone home-prep CLI to preview planned Mock Interview questions & sample answers.

This utility is 100% decoupled from backend/app and mobile: deleting, renaming, or not running
this script has zero impact on the main application.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from google.genai import types
from pydantic import BaseModel, Field

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
DEFAULT_CACHE_FILE = BACKEND_DIR / ".cache" / "interview_plans.json"
DEFAULT_OUTPUT_MD = ROOT_DIR / "scripts" / "output" / "interview_prep_latest.md"

load_dotenv(ROOT_DIR / ".env")
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


class PrepAnswerItem(BaseModel):
    """Concise high-scoring answer guide for a single planned interview turn."""

    turn_number: int = Field(ge=1, le=10)
    key_points: list[str] = Field(default_factory=list)
    sample_answer: str = Field(min_length=10, max_length=1000)


class PrepAnswerBatch(BaseModel):
    """Structured batch of model answers across all planned turns of a session."""

    guides: list[PrepAnswerItem] = Field(default_factory=list)


def _configure_io() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")
    for noisy in ("httpx", "httpcore", "google_genai"):
        logging.getLogger(noisy).setLevel(logging.ERROR)


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Preview planned 5-turn Mock Interview questions and concise model answers."
    )
    parser.add_argument("--company", type=str, default="", help="Filter by company name.")
    parser.add_argument("--session-id", type=str, default="", help="Filter by exact session UUID.")
    parser.add_argument(
        "--questions-only",
        action="store_true",
        help="Only show cached planned questions without calling Gemini for sample answers.",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Show all matching cached sessions instead of only the latest one.",
    )
    parser.add_argument(
        "--cache-file",
        type=Path,
        default=DEFAULT_CACHE_FILE,
        help="Path to interview_plans.json cache.",
    )
    return parser.parse_args(argv)


def load_cached_plans(cache_file: Path) -> list[dict[str, Any]]:
    """Load cached session plans sorted newest-first without raising on missing files."""
    if not cache_file.is_file():
        return []
    try:
        payload = json.loads(cache_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    sessions = payload.get("sessions") if isinstance(payload, Mapping) else None
    if not isinstance(sessions, Mapping):
        return []
    entries = [dict(v) for v in sessions.values() if isinstance(v, Mapping)]
    return sorted(entries, key=lambda item: str(item.get("created_at") or ""), reverse=True)


def _try_fetch_live_statuses(session_ids: list[str]) -> dict[str, tuple[str, int]]:
    """Best-effort lookup of live (status, current_turn) from Supabase if configured."""
    if not session_ids:
        return {}
    try:
        from app.core.config import settings
        from app.db.supabase_client import get_supabase_client

        if not settings.SUPABASE_URL.strip() or not settings.SUPABASE_SECRET_KEY.strip():
            return {}
        resp = (
            get_supabase_client()
            .table("interview_sessions")
            .select("id, status, current_turn")
            .in_("id", session_ids)
            .execute()
        )
        return {
            str(r["id"]): (str(r.get("status") or "UNKNOWN"), int(r.get("current_turn") or 1))
            for r in (resp.data or [])
            if isinstance(r, Mapping) and r.get("id")
        }
    except Exception:
        return {}


async def _generate_answer_guides(plan: Mapping[str, Any]) -> dict[int, PrepAnswerItem]:
    """Generate concise 2-3 sentence high-scoring sample answers grounded in CV/GitHub."""
    from app.core.config import settings
    from app.prompts.interview_prompts import _summarize_job_context, _summarize_profile_context
    from app.services.gemini_client import (
        build_thinking_config,
        call_gemini_with_fallback,
        get_gemini_client,
    )

    questions = [q for q in (plan.get("questions") or []) if isinstance(q, Mapping)]
    if not questions:
        return {}

    q_lines = "\n".join(
        f"- Lượt {q.get('turn_number')} [{q.get('target_skill')}]: {q.get('core_question')}"
        for q in questions
    )
    prompt = (
        f"{_summarize_job_context(plan.get('job_context') or {})}\n\n"
        f"=== HỒ SƠ & DỰ ÁN THẬT CỦA ỨNG VIÊN ===\n"
        f"{_summarize_profile_context(plan.get('profile_snapshot') or {})}\n\n"
        f"=== DANH SÁCH CÂU HỎI CỦA PHIÊN ===\n{q_lines}\n\n"
        "Hãy đóng vai ứng viên trên và soạn gợi ý trả lời mẫu xuất sắc (đạt 88-95/100 theo Rubric "
        "fundamentals + project_depth + communication) cho từng lượt:\n"
        "- `key_points`: đúng 3 cụm từ khóa/ý cốt lõi ngắn gọn để ứng viên liếc nhanh nhớ ý.\n"
        "- `sample_answer`: 2-3 câu tiếng Việt tự nhiên ở ngôi thứ nhất ('Trong dự án..., em đã "
        "dùng...'), đi thẳng vào kỹ thuật và dự án có thật trong hồ sơ (không bịa dự án), ngắn "
        "gọn khoảng 35-55 từ để gõ hoặc nói trực tiếp chỉ mất 15-20 giây."
    )
    client = get_gemini_client()

    async def _invoke(model_name: str) -> Any:
        cfg = types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=PrepAnswerBatch,
            thinking_config=build_thinking_config(model_name, "low"),
        )
        return await client.aio.models.generate_content(
            model=model_name, contents=prompt, config=cfg
        )

    resp = await call_gemini_with_fallback(
        "interview_demo_prep",
        _invoke,
        primary_model=settings.GEMINI_MODEL_INTERVIEW,
        fallback_model=settings.GEMINI_MODEL_FALLBACK,
        timeout_seconds=settings.GEMINI_INTERVIEW_TIMEOUT_SECONDS,
    )
    parsed = getattr(resp, "parsed", None)
    batch = (
        parsed
        if isinstance(parsed, PrepAnswerBatch)
        else PrepAnswerBatch.model_validate_json(str(getattr(resp, "text", "{}")))
    )
    return {item.turn_number: item for item in batch.guides}


def format_plan_markdown(
    plan: Mapping[str, Any],
    *,
    live_meta: tuple[str, int] | None,
    guides: Mapping[int, PrepAnswerItem],
) -> str:
    """Render one interview session's 5-turn plan and sample answers as clean Markdown."""
    sid = str(plan.get("session_id") or "")
    company = str(plan.get("company_name") or "Công ty mục tiêu")
    title = str(plan.get("job_title") or "Vị trí ứng tuyển")
    total = int(plan.get("total_turns") or len(plan.get("questions") or []))
    status_txt = (
        f"{live_meta[0]} (Đang ở Câu {live_meta[1]}/{total})" if live_meta else "CACHED_LOCAL"
    )
    lines = [
        f"# Chuẩn bị Phỏng vấn Demo — {company} ({title})",
        f"- **Session ID:** `{sid}`",
        f"- **Trạng thái:** `{status_txt}`",
        f"- **Chủ đề xuyên suốt:** {', '.join(str(x) for x in (plan.get('focus_areas') or []))}",
        "",
    ]
    for q in plan.get("questions") or []:
        if not isinstance(q, Mapping):
            continue
        t_no = int(q.get("turn_number") or 0)
        skill = str(q.get("target_skill") or "")
        core_q = str(q.get("core_question") or "")
        lines.append(f"## Câu {t_no}/{total} — Chủ đề: `{skill}`")
        lines.append(f"**Câu hỏi cốt lõi:**\n> {core_q}\n")
        guide = guides.get(t_no)
        if guide is not None:
            if guide.key_points:
                lines.append("**3 ý từ khóa cần nhớ:** " + " • ".join(guide.key_points))
            lines.append(f"\n**Câu trả lời mẫu ngắn gọn (2–3 câu):**\n{guide.sample_answer}\n")
    return "\n".join(lines)


async def _run_cli(args: argparse.Namespace) -> int:
    plans = load_cached_plans(args.cache_file)
    if args.session_id.strip():
        plans = [p for p in plans if str(p.get("session_id") or "") == args.session_id.strip()]
    if args.company.strip():
        needle = args.company.strip().lower()
        plans = [p for p in plans if needle in str(p.get("company_name") or "").lower()]

    if not plans:
        sys.stdout.write(
            "Chưa tìm thấy kịch bản phiên phỏng vấn nào trong bộ nhớ đệm cục bộ.\n"
            "Hướng dẫn: Mở app trên máy ảo -> chọn công ty muốn demo -> bấm "
            "'Luyện phỏng vấn AI cho vị trí này' để tạo Câu 1, sau đó chạy lại lệnh này.\n"
        )
        return 0

    live_map = _try_fetch_live_statuses([str(p.get("session_id") or "") for p in plans])
    plans.sort(
        key=lambda p: (
            0 if live_map.get(str(p.get("session_id")), ("", 1))[0] == "IN_PROGRESS" else 1,
        )
    )
    selected = plans if args.all else plans[:1]
    rendered_blocks: list[str] = []
    for plan in selected:
        guides: dict[int, PrepAnswerItem] = {}
        if not args.questions_only:
            try:
                guides = await _generate_answer_guides(plan)
            except Exception as exc:
                sys.stdout.write(f"(Lưu ý: Không gọi được Gemini tạo đáp án mẫu: {exc})\n\n")
        sid = str(plan.get("session_id") or "")
        rendered_blocks.append(
            format_plan_markdown(plan, live_meta=live_map.get(sid), guides=guides)
        )

    final_output = ("\n" + ("=" * 72) + "\n\n").join(rendered_blocks) + "\n"
    sys.stdout.write(final_output)
    try:
        DEFAULT_OUTPUT_MD.parent.mkdir(parents=True, exist_ok=True)
        DEFAULT_OUTPUT_MD.write_text(final_output, encoding="utf-8")
        sys.stdout.write(f"\n[Đã lưu bản ghi dễ đọc tại: {DEFAULT_OUTPUT_MD}]\n")
    except OSError:
        pass
    return 0


def main() -> int:
    _configure_io()
    return asyncio.run(_run_cli(_parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
