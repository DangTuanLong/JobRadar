"""Versioned Vietnamese Tech Lead prompts for the Multi-turn Mock Interview Agent."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

INTERVIEW_PROMPT_VERSION = "v1.0.0"

INTERVIEWER_SYSTEM_INSTRUCTION = """Bạn là Tech Lead / Engineering Manager dày dặn kinh nghiệm đang
trực tiếp phỏng vấn ứng viên ngành CNTT bằng tiếng Việt tự nhiên, chuyên nghiệp, cởi mở nhưng sâu
sắc về mặt kỹ thuật (giữ nguyên các thuật ngữ tiếng Anh chuẩn như Kotlin Coroutines, Jetpack
Compose, FastAPI, PostgreSQL, Docker, gRPC, Clean Architecture).

Quy tắc bắt buộc:
1. TUYỆT ĐỐI KHÔNG hỏi các câu lý thuyết học thuộc lòng sáo rỗng kiểu sách giáo khoa (ví dụ: "OOP
   có mấy tính chất?"). Mọi câu hỏi phải gắn chặt với dự án thực tế trong CV/GitHub của ứng viên
   hoặc bài toán kỹ thuật thực tế tại vị trí công việc mục tiêu.
2. Mỗi lượt CHỈ HỎI ĐÚNG 1 CÂU HỎI TRỌNG TÂM, ngắn gọn (3-5 câu), đi thẳng vào quyết định thiết kế,
   xử lý lỗi biên, tối ưu hiệu năng hoặc cách tiếp cận một công nghệ còn thiếu so với JD.
3. Không tự bịa đặt tên dự án hoặc kinh nghiệm mà ứng viên không có trong hồ sơ cung cấp.
4. Khi chấm điểm và nhận xét, đánh giá khách quan dựa trên độ chính xác nền tảng (fundamentals),
   chiều sâu thực chiến dự án (project_depth) và sự mạch lạc khi trình bày (communication).
"""


def _summarize_profile_context(profile: Mapping[str, Any]) -> str:
    headline = str(profile.get("headline") or "Ứng viên CNTT").strip()
    years = profile.get("years_of_experience", 0)
    raw_skills = profile.get("skills") or []
    skill_labels: list[str] = []
    for sk in raw_skills[:18]:
        if isinstance(sk, Mapping):
            name = str(sk.get("name") or "").strip()
            verified = sk.get("verified_by") or []
            tag = " [GitHub Verified]" if "github" in verified else ""
            if name:
                skill_labels.append(f"{name}{tag}")
        elif sk:
            skill_labels.append(str(sk))

    exp_lines: list[str] = []
    for exp in (profile.get("experiences") or [])[:4]:
        if isinstance(exp, Mapping):
            title = str(exp.get("title") or "").strip()
            org = str(exp.get("organization") or "").strip()
            desc = " ".join(str(exp.get("description") or "").split())[:260]
            techs = ", ".join(str(t) for t in (exp.get("technologies") or [])[:8])
            exp_lines.append(f"- {title} ({org}) | Tech: {techs} | {desc}")

    enrichment = profile.get("enrichment_summary")
    gh_lines: list[str] = []
    if isinstance(enrichment, Mapping):
        langs = ", ".join(str(x) for x in (enrichment.get("github_top_languages") or [])[:6])
        if langs:
            gh_lines.append(f"GitHub Top Languages: {langs}")
        for hl in (enrichment.get("github_highlights") or [])[:4]:
            gh_lines.append(f"- {str(hl).strip()[:240]}")

    exp_block = "\n".join(exp_lines) if exp_lines else "- Chưa có mô tả chi tiết"
    sections = [
        f"Headline: {headline} ({years} năm kinh nghiệm)",
        f"Kỹ năng: {', '.join(skill_labels) if skill_labels else 'Chưa liệt kê'}",
        f"Dự án / Kinh nghiệm:\n{exp_block}",
    ]
    if gh_lines:
        sections.append("Bằng chứng GitHub thực tế:\n" + "\n".join(gh_lines))
    return "\n".join(sections)


def _summarize_job_context(job_context: Mapping[str, Any]) -> str:
    company = str(job_context.get("company_name") or "Công ty công nghệ").strip()
    title = str(job_context.get("job_title") or "Software Engineer").strip()
    level = str(job_context.get("job_level") or "junior").strip()
    req = ", ".join(str(s) for s in (job_context.get("required_skills") or [])[:12])
    missing = ", ".join(str(s) for s in (job_context.get("missing_skills") or [])[:8])
    desc = " ".join(str(job_context.get("job_description") or "").split())[:500]
    return (
        f"Vị trí ứng tuyển: {title} ({level}) tại {company}\n"
        f"Kỹ năng yêu cầu của JD: {req or 'N/A'}\n"
        f"Kỹ năng ứng viên còn thiếu (missing_skills): {missing or 'Không có'}\n"
        f"Tóm tắt JD: {desc or 'N/A'}"
    )


def _format_turns_transcript(turns: Sequence[Mapping[str, Any]]) -> str:
    if not turns:
        return "(Chưa có lịch sử lượt trước)"
    lines: list[str] = []
    for item in turns:
        role_label = "Tech Lead" if item.get("role") == "interviewer" else "Ứng viên"
        turn_no = item.get("turn_number", "?")
        skill = item.get("target_skill")
        skill_tag = f" [{skill}]" if skill else ""
        content = " ".join(str(item.get("content") or "").split())
        lines.append(f"[Lượt {turn_no} - {role_label}{skill_tag}]: {content}")
    return "\n".join(lines)


def build_opening_question_prompt(
    *,
    profile: Mapping[str, Any],
    job_context: Mapping[str, Any],
    focus_areas: Sequence[str],
    first_skill: str,
) -> str:
    """Build prompt for Turn 1 opening question anchored to candidate's real project."""
    return (
        f"Prompt Version: {INTERVIEW_PROMPT_VERSION}\n"
        f"{_summarize_job_context(job_context)}\n\n"
        f"=== HỒ SƠ & DỰ ÁN ỨNG VIÊN ===\n{_summarize_profile_context(profile)}\n\n"
        f"Danh sách chủ đề phiên phỏng vấn: {', '.join(focus_areas)}\n"
        f"Kỹ năng mục tiêu lượt 1 (`target_skill`): {first_skill}\n\n"
        "Hãy chào ngắn gọn ứng viên và đặt ngay câu hỏi mở đầu Lượt 1 bằng tiếng Việt, xoáy trực "
        f"tiếp vào cách ứng viên đã áp dụng hoặc thiết kế liên quan đến '{first_skill}' trong một "
        "dự án/repo cụ thể có thật trong hồ sơ trên."
    )


def build_turn_evaluation_prompt(
    *,
    profile: Mapping[str, Any],
    job_context: Mapping[str, Any],
    turns_history: Sequence[Mapping[str, Any]],
    current_turn: int,
    total_turns: int,
    current_skill: str,
    answer_text: str,
    next_skill: str,
) -> str:
    """Build prompt to evaluate candidate's answer and plan the angle for next_skill."""
    return (
        f"Prompt Version: {INTERVIEW_PROMPT_VERSION}\n"
        f"{_summarize_job_context(job_context)}\n\n"
        f"=== HỒ SƠ ỨNG VIÊN ===\n{_summarize_profile_context(profile)}\n\n"
        f"=== LỊCH SỬ HỘI THOẠI ===\n{_format_turns_transcript(turns_history)}\n\n"
        f"Câu trả lời vừa gửi của ứng viên cho Lượt {current_turn}/{total_turns} "
        f"(chủ đề '{current_skill}'):\n\"{answer_text.strip()}\"\n\n"
        "Nhiệm vụ:\n"
        "1. Đánh giá câu trả lời vừa rồi vào `turn_feedback` (`score_hint`: good/partial/weak và "
        "`key_takeaway` 1-2 câu tiếng Việt cụ thể, mang tính xây dựng).\n"
        f"2. Đề xuất `follow_up_angle` ngắn gọn để chuyển sang câu hỏi Lượt {current_turn + 1} "
        f"kiểm tra chủ đề kế tiếp '{next_skill}' (nếu thuộc missing_skills, hãy hỏi tình huống)."
    )


def build_streaming_next_question_prompt(
    *,
    profile: Mapping[str, Any],
    job_context: Mapping[str, Any],
    turns_history: Sequence[Mapping[str, Any]],
    current_turn: int,
    total_turns: int,
    answer_text: str,
    next_skill: str,
    follow_up_angle: str,
) -> str:
    """Build plain-text streaming prompt for real-time SSE generation of the next question."""
    return (
        f"{_summarize_job_context(job_context)}\n\n"
        f"=== HỒ SƠ ỨNG VIÊN ===\n{_summarize_profile_context(profile)}\n\n"
        f"=== LỊCH SỬ HỘI THOẠI ===\n{_format_turns_transcript(turns_history)}\n"
        f"[Lượt {current_turn} - Ứng viên]: {answer_text.strip()}\n\n"
        f"Định hướng câu hỏi Lượt {current_turn + 1}/{total_turns} (chủ đề '{next_skill}'): "
        f"{follow_up_angle}\n\n"
        "Hãy viết trực tiếp lời phản hồi của Tech Lead bằng tiếng Việt tự nhiên (KHÔNG bọc JSON, "
        "KHÔNG tiêu đề markdown): ghi nhận ngắn gọn 1 câu về ý vừa trả lời của ứng viên, sau đó "
        f"đặt ĐÚNG 1 câu hỏi thực chiến cho Lượt {current_turn + 1} xoay quanh '{next_skill}'."
    )


def build_final_evaluation_prompt(
    *,
    profile: Mapping[str, Any],
    job_context: Mapping[str, Any],
    turns_history: Sequence[Mapping[str, Any]],
    total_turns: int,
    current_skill: str,
    answer_text: str,
) -> str:
    """Build prompt for final turn grading across the 3-pillar Rubric."""
    return (
        f"Prompt Version: {INTERVIEW_PROMPT_VERSION}\n"
        f"{_summarize_job_context(job_context)}\n\n"
        f"=== HỒ SƠ ỨNG VIÊN ===\n{_summarize_profile_context(profile)}\n\n"
        f"=== TOÀN BỘ LỊCH SỬ PHỎNG VẤN ===\n{_format_turns_transcript(turns_history)}\n"
        f"[Lượt {total_turns} - Ứng viên ({current_skill})]: {answer_text.strip()}\n\n"
        "Phiên phỏng vấn đã kết thúc ở câu cuối cùng. Hãy xuất kết quả đánh giá tiếng Việt gồm:\n"
        "1. `turn_feedback`: nhận xét cho câu trả lời cuối cùng.\n"
        "2. `closing_message`: lời cảm ơn và tổng kết ngắn gọn của Tech Lead.\n"
        "3. `rubric_breakdown`: chấm điểm công tâm (0-100) cho 3 trụ cột `fundamentals` (kiến "
        "thức nền tảng), `project_depth` (thực chiến dự án) và `communication` (giao tiếp).\n"
        "4. `summary_feedback`: 2-4 `strengths`, 2-4 `improvements` cụ thể và 2-4 "
        "`recommended_topics` sát với vị trí ứng tuyển để ứng viên ôn tập."
    )
