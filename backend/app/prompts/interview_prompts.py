"""Versioned Vietnamese Tech Lead prompts for the Multi-turn Mock Interview Agent."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

INTERVIEW_PROMPT_VERSION = "v1.2.0"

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
        if not enrichment.get("github_highlights"):
            for repo in (enrichment.get("github_repos") or [])[:4]:
                if isinstance(repo, Mapping) and repo.get("name"):
                    r_name = str(repo.get("name")).strip()
                    r_lang = str(repo.get("language") or "N/A").strip()
                    r_stars = int(repo.get("stars") or 0)
                    r_desc = " ".join(str(repo.get("description") or "").split())[:160]
                    gh_lines.append(f"- Repo {r_name} ({r_lang}, {r_stars}★): {r_desc}")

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
    total_turns: int = 5,
    avoid_questions: Sequence[str] | None = None,
) -> str:
    """Build prompt for Turn 1 opening question and cohesive session question plan."""
    upcoming_specs = [
        f"- Lượt {idx + 1} (`turn_number`={idx + 1}, `target_skill`='{skill}')"
        for idx, skill in enumerate(focus_areas)
        if idx >= 1 and (idx + 1) <= total_turns
    ]
    upcoming_block = (
        "\n".join(upcoming_specs)
        if upcoming_specs
        else "- Không có lượt kế tiếp."
    )
    avoid_list = [q.strip() for q in (avoid_questions or []) if q and q.strip()][:5]
    avoid_block = (
        "\n=== CÁC CÂU HỎI ĐÃ DÙNG Ở PHIÊN TRƯỚC (TUYỆT ĐỐI KHÔNG LẶP LẠI) ===\n"
        + "\n".join(f"- {q}" for q in avoid_list)
        + "\nHãy khai thác tình huống/góc nhìn kỹ thuật mới, không lặp lại các câu trên.\n"
        if avoid_list
        else ""
    )
    return (
        f"Prompt Version: {INTERVIEW_PROMPT_VERSION}\n"
        f"{_summarize_job_context(job_context)}\n\n"
        f"=== HỒ SƠ & DỰ ÁN ỨNG VIÊN ===\n{_summarize_profile_context(profile)}\n\n"
        f"Danh sách chủ đề xuyên suốt {total_turns} lượt: {', '.join(focus_areas)}\n"
        f"Kỹ năng mục tiêu Lượt 1 (`target_skill`): {first_skill}\n"
        f"{avoid_block}\n"
        "Hãy thiết kế một kịch bản phỏng vấn liền mạch theo một mạch dự án xuyên suốt:\n"
        "1. `opening_question` & `target_skill`: Chào ngắn gọn ứng viên và đặt ngay câu hỏi mở "
        f"đầu Lượt 1 bằng tiếng Việt xoáy trực tiếp vào cách ứng viên đã thiết kế/áp dụng "
        f"'{first_skill}' trong một dự án/repo cụ thể có thật trong hồ sơ.\n"
        f"2. `upcoming_questions`: Lập sẵn câu hỏi cốt lõi (`core_question`) cho các lượt kế tiếp "
        "nối tiếp tự nhiên từ kiến trúc dự án hiện tại của ứng viên sang bài toán thực chiến tại "
        "vị trí công ty ứng tuyển theo đúng thứ tự:\n"
        f"{upcoming_block}\n"
        "Lưu ý cho mỗi `core_question` trong `upcoming_questions`: chỉ viết phần câu hỏi kỹ thuật "
        "trọng tâm bằng tiếng Việt (1-2 câu rõ ràng, không viết lời khen hay lời chào mở đầu vì "
        "phần phản hồi cầu nối sẽ được sinh trực tiếp sau mỗi câu trả lời của ứng viên)."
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
    planned_next_question: str | None = None,
) -> str:
    """Build prompt to evaluate candidate's answer and plan the bridge for next_skill."""
    clean_plan = (planned_next_question or "").strip()
    step2 = (
        f"2. Đề xuất `follow_up_angle` (1 câu ngắn) gợi ý cách bắc cầu tự nhiên từ một chi tiết "
        f"cụ thể trong câu trả lời vừa rồi sang câu hỏi Lượt {current_turn + 1} đã lên kế hoạch "
        f"về '{next_skill}': \"{clean_plan}\"."
        if clean_plan
        else f"2. Đề xuất `follow_up_angle` ngắn gọn để chuyển sang câu hỏi Lượt "
        f"{current_turn + 1} kiểm tra chủ đề kế tiếp '{next_skill}' (nếu thuộc missing_skills, "
        "hãy hỏi tình huống)."
    )
    return (
        f"Prompt Version: {INTERVIEW_PROMPT_VERSION}\n"
        f"{_summarize_job_context(job_context)}\n\n"
        f"=== HỒ SƠ ỨNG VIÊN ===\n{_summarize_profile_context(profile)}\n\n"
        f"=== LỊCH SỬ HỘI THOẠI ===\n{_format_turns_transcript(turns_history)}\n\n"
        f"Câu trả lời vừa gửi của ứng viên cho Lượt {current_turn}/{total_turns} "
        f"(chủ đề '{current_skill}'):\n\"{answer_text.strip()}\"\n\n"
        "Nhiệm vụ:\n"
        "1. Đánh giá câu trả lời vừa rồi vào `turn_feedback` (CẤM nhận xét chung chung sáo rỗng "
        "như 'Trả lời khá tốt', 'Nắm kiến thức ổn'):\n"
        "   - `score_hint`: good / partial / weak.\n"
        "   - `key_takeaway`: 1-2 câu tiếng Việt chỉ rõ nhận định kỹ thuật trọng tâm.\n"
        "   - `demonstrated_proof`: ý kỹ thuật/cơ chế cụ thể ứng viên vừa trình bày đúng (hoặc "
        "ghi rõ chưa nêu được cơ chế kỹ thuật cốt lõi nếu trả lời yếu).\n"
        "   - `missing_mechanics`: cơ chế nội tại, quyết định thiết kế hoặc edge case cụ thể còn "
        "thiếu/chưa chính xác (để null nếu câu trả lời đã đầy đủ chiều sâu).\n"
        "   - `reference_anchor`: căn cứ đối chiếu cụ thể gắn với yêu cầu JD hoặc repo GitHub/dự "
        "án thật trong hồ sơ (ví dụ 'GitHub: JobRadar - luồng StateFlow' hoặc 'JD: Yêu cầu bắt "
        f"buộc - {current_skill}').\n"
        f"{step2}"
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
    planned_next_question: str | None = None,
) -> str:
    """Build plain-text streaming prompt for real-time SSE generation of the next question."""
    clean_plan = (planned_next_question or "").strip()
    if clean_plan:
        directive = (
            f"Câu hỏi cốt lõi đã lên kế hoạch cho Lượt {current_turn + 1}/{total_turns} "
            f"(chủ đề '{next_skill}'):\n\"{clean_plan}\"\n"
            f"Gợi ý bắc cầu: {follow_up_angle}\n\n"
            "Hãy viết trực tiếp lời phản hồi của Tech Lead bằng tiếng Việt tự nhiên (KHÔNG bọc "
            "JSON, KHÔNG tiêu đề markdown) liền mạch gồm 2 phần:\n"
            f"1. Cầu nối phản hồi trực tiếp (1-2 câu): Phản hồi cụ thể vào ý kỹ thuật ứng viên "
            f"vừa trả lời ở Lượt {current_turn} (ghi nhận điểm đúng hoặc góp ý ngắn gọn nếu còn "
            f"thiếu), rồi dẫn mạch tự nhiên sang chủ đề '{next_skill}'.\n"
            f"2. Đặt câu hỏi Lượt {current_turn + 1}: Đưa ra câu hỏi dựa đúng trên Câu hỏi cốt "
            "lõi đã lên kế hoạch ở trên (được phép chỉnh nhẹ vài từ nối đầu câu cho mượt ngữ "
            "pháp với câu cầu nối, nhưng BẮT BUỘC giữ nguyên 100% bài toán và ý hỏi kỹ thuật cốt "
            "lõi, không tự ý đổi sang câu hỏi khác)."
        )
    else:
        directive = (
            f"Định hướng câu hỏi Lượt {current_turn + 1}/{total_turns} (chủ đề '{next_skill}'): "
            f"{follow_up_angle}\n\n"
            "Hãy viết trực tiếp lời phản hồi của Tech Lead bằng tiếng Việt tự nhiên (KHÔNG bọc "
            "JSON, KHÔNG tiêu đề markdown): ghi nhận ngắn gọn 1 câu về ý vừa trả lời của ứng "
            f"viên, sau đó đặt ĐÚNG 1 câu hỏi thực chiến cho Lượt {current_turn + 1} xoay quanh "
            f"'{next_skill}'."
        )
    return (
        f"{_summarize_job_context(job_context)}\n\n"
        f"=== HỒ SƠ ỨNG VIÊN ===\n{_summarize_profile_context(profile)}\n\n"
        f"=== LỊCH SỬ HỘI THOẠI ===\n{_format_turns_transcript(turns_history)}\n"
        f"[Lượt {current_turn} - Ứng viên]: {answer_text.strip()}\n\n"
        f"{directive}"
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
        "Phiên phỏng vấn đã kết thúc ở câu cuối cùng. Hãy xuất kết quả đánh giá tiếng Việt (TUYỆT "
        "ĐỐI CẤM nhận xét sáo rỗng kiểu 'Giao tiếp khá tốt', 'Nắm kiến thức ổn', 'Có tiềm năng'; "
        f"mọi nhận định phải trích dẫn đúng số lượt có thật trong 1..{total_turns} và chi tiết kỹ "
        "thuật ứng viên đã nói):\n"
        "1. `turn_feedback`: đánh giá câu cuối đầy đủ `score_hint`, `key_takeaway`, "
        "`demonstrated_proof`, `missing_mechanics`, `reference_anchor`.\n"
        "2. `closing_message`: lời cảm ơn và tổng kết ngắn gọn của Tech Lead.\n"
        "3. `rubric_breakdown`: chấm điểm (0-100) cho `fundamentals`, `project_depth`, "
        "`communication`.\n"
        "4. `summary_feedback`:\n"
        "   - `pillar_rationales`: giải thích cụ thể cả 3 trụ cột (`fundamentals`, "
        "`project_depth`, `communication`) với `score` khớp `rubric_breakdown`, `rationale` chỉ "
        f"rõ tốt/thiếu ở cơ chế nào kèm `[Lượt #X]`, `cited_turns` (chỉ số trong 1..{total_turns}) "
        "và `turn_quotes` tóm tắt sát ý câu trả lời thực tế của ứng viên ở các lượt đó.\n"
        "   - `cited_strengths` (2-4 mục) & `cited_improvements` (2-4 mục): mỗi mục gồm `claim` "
        f"cụ thể, `cited_turns` (trong 1..{total_turns}), `evidence` (ý ứng viên đã trả lời ở "
        "lượt đó) và `target_context` (yêu cầu JD hoặc thiết kế dự án/repo mục tiêu).\n"
        "   - `strengths` & `improvements`: bản chuỗi tóm tắt có chèn `[Lượt #X]` ở đầu câu để "
        "tương thích ngược, cùng 2-4 `recommended_topics` sát vị trí ứng tuyển."
    )
