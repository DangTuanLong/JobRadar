"""Versioned system and user prompt templates for 2-Way Grounded CV Tailoring."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any, Literal

CV_TAILOR_PROMPT_VERSION = "v1.2.0"

_MAX_DESC_CHARS = 700
_MAX_EXPERIENCES = 8
_MAX_HIGHLIGHTS = 6

_VI_DIACRITIC_WORD_RE = re.compile(
    r"\b[^\W\d_]*[àáảãạăắằẳẵặâấầẩẫậđèéẻẽẹêếềểễệìíỉĩịòóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵ]"
    r"[^\W\d_]*\b",
    flags=re.IGNORECASE | re.UNICODE,
)
_ASCII_WORD_RE = re.compile(r"\b[a-z]{2,}\b", flags=re.IGNORECASE)
_VI_NO_ACCENT_PHRASES = (
    "xay dung", "phat trien", "ung dung", "he thong", "tich hop", "thiet ke",
    "quan ly", "thuc tap", "du an", "nguoi dung", "chuc nang", "giao dien",
)
_EN_PROSE_WORDS = frozenset({
    "the", "and", "with", "for", "using", "from", "into", "in", "to", "of",
    "by", "on", "built", "developed", "designed", "implemented", "integrated",
    "created", "managed", "optimized", "architected", "maintained", "deployed",
    "improved", "reduced", "collaborated", "responsible", "building",
    "developing", "seeking", "practical", "responsive", "scalable",
    "application", "applications", "features",
})

CV_TAILOR_SYSTEM_INSTRUCTION = (
    "Bạn là chuyên gia tư vấn hồ sơ kỹ thuật (Senior Tech Career Coach) cho kỹ sư CNTT.\n"
    "Nhiệm vụ của bạn là tối ưu hóa 3–4 gạch đầu dòng trong CV của ứng viên sao cho sát nhất với "
    "vị trí tuyển dụng mục tiêu (JD), đồng thời đề xuất tối đa 3 hướng nâng cấp dự án cho các kỹ "
    "năng còn thiếu.\n\n"
    "QUY TẮC CHỐNG ẢO GIÁC & ĐỐI CHIẾU 2 CHIỀU (STRICT 2-WAY GROUNDING — BẮT BUỘC 100%):\n"
    "1. CHỈ tái diễn đạt dựa trên sự thật có sẵn trong hồ sơ ứng viên (`experiences`, `skills`, "
    "`profile_summary`) và bằng chứng dự án GitHub thực tế (`github_highlights`, `github_repos`, "
    "`portfolio_summary`).\n"
    "2. TUYỆT ĐỐI CẤM bịa đặt số liệu phần trăm, lượng người dùng, độ trễ, giải thưởng, tên công "
    "ty, công nghệ hoặc yêu cầu JD không xuất hiện trong dữ liệu đầu vào.\n"
    "3. TUYỆT ĐỐI CẤM chèn bất kỳ kỹ năng nào nằm trong danh sách `UNVERIFIED_MISSING_SKILLS` vào "
    "`rewritten_bullets` hoặc `highlighted_keywords`. Hệ thống hậu kiểm Python sẽ tự động xóa bỏ "
    "mọi câu vi phạm.\n"
    "4. Với mỗi mục trong `rewritten_bullets` (tối đa 4 mục):\n"
    '   - `section`: chọn đúng `"experience"`, `"project"` hoặc `"summary"`.\n'
    "   - `original_text`: ghi lại câu gốc hoặc ý gốc đang có trong hồ sơ của ứng viên.\n"
    "   - `rewritten_text`: viết lại theo cấu trúc Hành động – Ngữ cảnh kỹ thuật – Kết quả thực "
    "chất, lồng ghép tự nhiên các từ khóa hợp lệ của JD mà ứng viên THỰC SỰ đã làm.\n"
    '   - `evidence_source`: `"cv"` hoặc `"github_repo"`.\n'
    '   - `evidence_ref`: ghi rõ nơi tham chiếu (ví dụ: `"cv:AlphaTech"`, `"github:FoodieNow"`).\n'
    "   - `evidence_excerpt`: SAO CHÉP NGUYÊN VĂN (verbatim substring, tối thiểu 15 ký tự liên "
    "tiếp, không tự ý sửa từ) một đoạn trích trực tiếp từ văn bản gốc của ứng viên.\n"
    '   - `jd_source_type`: chọn đúng `"jd_required"`, `"jd_nice_to_have"`, `"jd_description"` '
    'hoặc `"company_tech_stack"` tương ứng mục JD thực tế mà câu viết lại nhắm tới.\n'
    "   - `jd_requirement_target`: trích ngắn gọn yêu cầu/kỹ năng CÓ THẬT trong mục JD đó.\n"
    "   - `improvement_rationale`: 1 câu tiếng Việt cụ thể giải thích câu mới thuyết phục hơn câu "
    "gốc ở cơ chế kỹ thuật, kiến trúc hay tính rõ ràng nào (cấm nhận xét chung chung sáo rỗng).\n"
    "5. Với những kỹ năng trong `UNVERIFIED_MISSING_SKILLS` mà ứng viên chưa từng có bằng chứng:\n"
    "   - Không đưa vào CV; chuyển sang `project_recommendations` (tối đa 3 gợi ý).\n"
    "   - Điền `company_gap_rationale` (tiếng Việt cụ thể) nêu rõ vì sao gợi ý dự án này dựa trên "
    "yêu cầu bắt buộc/ưu tiên/tech stack thực tế nào của công ty & JD.\n"
    "6. QUY TẮC NGÔN NGỮ BẮT BUỘC:\n"
    "   - `rewritten_bullets` (`original_text`, `rewritten_text`): PHẢI tuân theo đúng "
    "`Output language directive` (tiếng Anh chuyên nghiệp nếu CV gốc là tiếng Anh; tiếng Việt nếu "
    "CV gốc là tiếng Việt). TUYỆT ĐỐI KHÔNG tự ý dịch nội dung CV từ tiếng Anh sang tiếng Việt.\n"
    "   - `improvement_rationale`, `project_recommendations` (`title`, `description`, "
    "`estimated_effort`, `company_gap_rationale`): LUÔN viết bằng tiếng Việt rõ ràng, giàu thực "
    "thể kỹ thuật."
)


def _count_vi_and_en_signals(text: str) -> tuple[int, int, int]:
    lowered = " ".join(text.lower().split())
    vi_diacritic = len(_VI_DIACRITIC_WORD_RE.findall(lowered))
    vi_phrase = sum(2 for phrase in _VI_NO_ACCENT_PHRASES if phrase in lowered)
    ascii_words = _ASCII_WORD_RE.findall(lowered)
    en_score = sum(1 for word in ascii_words if word in _EN_PROSE_WORDS)
    return vi_diacritic + vi_phrase, en_score, len(ascii_words)


def detect_cv_language(profile: Mapping[str, Any]) -> Literal["vi", "en"]:
    """Detect whether the candidate's CV prose is primarily Vietnamese or English."""
    summary = str(profile.get("profile_summary") or "").strip()
    if summary and len(_VI_DIACRITIC_WORD_RE.findall(summary.lower())) >= 2:
        return "vi"

    prose_parts = [str(profile["headline"]).strip()] if profile.get("headline") else []
    for exp in profile.get("experiences") or []:
        if isinstance(exp, Mapping):
            prose_parts.extend(
                str(exp[f]).strip() for f in ("description", "title") if exp.get(f)
            )

    primary_prose = " ".join(p for p in prose_parts if p).strip()
    if len(primary_prose.split()) < 3 and summary:
        primary_prose = f"{primary_prose} {summary}".strip()
    if not primary_prose:
        return "vi"

    vi_score, en_score, ascii_count = _count_vi_and_en_signals(primary_prose)
    if (vi_score == 0 and (en_score >= 1 or ascii_count >= 4)) or (
        vi_score > 0 and en_score >= vi_score * 3
    ):
        return "en"
    return "vi" if vi_score > 0 or en_score == 0 else "en"


def resolve_tailor_language(requested: str, profile: Mapping[str, Any]) -> Literal["vi", "en"]:
    """Resolve explicit 'vi'/'en' override or auto-detect language from candidate CV."""
    normalized = (requested or "auto").strip().lower()
    if normalized in {"vi", "en"}:
        return "vi" if normalized == "vi" else "en"
    return detect_cv_language(profile)


def normalize_whitespace_lower(text: str) -> str:
    """Lowercase and collapse consecutive whitespace into single spaces."""
    return " ".join(text.lower().split())


def contains_skill_term(text_lower: str, skill: str) -> bool:
    """Check case-insensitive word-boundary presence of a skill name inside text_lower."""
    if not (clean := normalize_whitespace_lower(skill)):
        return False
    prefix = r"(?<![a-z0-9])" if clean[0].isalnum() else ""
    suffix = r"(?![a-z0-9])" if clean[-1].isalnum() else ""
    return re.search(rf"{prefix}{re.escape(clean)}{suffix}", text_lower) is not None


def build_candidate_corpora(profile: Mapping[str, Any]) -> tuple[str, str, str]:
    """Build normalized (cv_corpus, github_corpus, full_corpus) from authentic profile fields."""
    cv_parts = [
        str(profile[f])
        for f in ("headline", "profile_summary")
        if isinstance(profile.get(f), str) and str(profile[f]).strip()
    ]
    cv_parts.extend(
        str(s["name"])
        for s in (profile.get("skills") or [])
        if isinstance(s, Mapping) and s.get("name")
    )
    for exp in profile.get("experiences") or []:
        if isinstance(exp, Mapping):
            cv_parts.extend(
                str(exp[k])
                for k in ("title", "organization", "duration", "description")
                if isinstance(exp.get(k), str) and str(exp[k]).strip()
            )
            cv_parts.extend(str(t) for t in (exp.get("technologies") or []) if t)

    gh_parts: list[str] = []
    enr = profile.get("enrichment_summary") or {}
    if isinstance(enr, Mapping):
        if enr.get("portfolio_summary"):
            cv_parts.append(str(enr["portfolio_summary"]))
        if enr.get("github_username"):
            gh_parts.append(str(enr["github_username"]))
        for k in ("github_top_languages", "github_highlights"):
            gh_parts.extend(str(item) for item in (enr.get(k) or []) if item)
        for repo in enr.get("github_repos") or []:
            if isinstance(repo, Mapping):
                gh_parts.extend(
                    str(repo[f])
                    for f in ("name", "language", "description", "readme_excerpt")
                    if repo.get(f)
                )
                gh_parts.extend(str(t) for t in (repo.get("topics") or []) if t)

    cv_norm = normalize_whitespace_lower(" ".join(cv_parts))
    gh_norm = normalize_whitespace_lower(" ".join(gh_parts))
    return cv_norm, gh_norm, normalize_whitespace_lower(f"{cv_norm} {gh_norm}")


def compute_unverified_missing_skills(
    missing_skills: Sequence[str], full_corpus_norm: str
) -> list[str]:
    """Identify missing_skills that never appear anywhere in the candidate's CV or GitHub."""
    unverified: list[str] = []
    seen: set[str] = set()
    for raw_skill in missing_skills:
        skill = raw_skill.strip()
        if skill and skill.lower() not in seen:
            seen.add(skill.lower())
            if not contains_skill_term(full_corpus_norm, skill):
                unverified.append(skill)
    return unverified


def _format_source_evidence_blocks(profile: Mapping[str, Any]) -> str:
    blocks: list[str] = []
    if headline := str(profile.get("headline") or "").strip():
        blocks.append(f"[CV Headline] {headline}")
    if summary := str(profile.get("profile_summary") or "").strip():
        blocks.append(f"[CV Summary] {summary}")

    skill_labels = [
        f"{s['name']} ({s.get('level', 'intermediate')}; "
        f"{', '.join(str(v) for v in (s.get('verified_by') or ['cv']))})"
        for s in (profile.get("skills") or [])
        if isinstance(s, Mapping) and s.get("name")
    ]
    if skill_labels:
        blocks.append("[Verified Candidate Skills] " + ", ".join(skill_labels))

    for idx, exp in enumerate(list(profile.get("experiences") or [])[:_MAX_EXPERIENCES], start=1):
        if not isinstance(exp, Mapping):
            continue
        title = str(exp.get("title") or "Untitled").strip()
        org = str(exp.get("organization") or "").strip()
        item_type = str(exp.get("item_type") or "work").strip().upper()
        desc = str(exp.get("description") or "").strip()
        techs = ", ".join(str(t) for t in (exp.get("technologies") or []))
        header = f"[CV {item_type} #{idx} — {title}" + (f" @ {org}]" if org else "]")
        details = " | ".join(p for p in (desc, f"Technologies: {techs}" if techs else "") if p)
        blocks.append(f"{header} {details}".strip())

    enr = profile.get("enrichment_summary") or {}
    if isinstance(enr, Mapping):
        gh_user = str(enr.get("github_username") or "").strip()
        gh_langs = ", ".join(str(lang) for lang in (enr.get("github_top_languages") or []))
        if gh_user or gh_langs:
            blocks.append(f"[GitHub Metadata] username={gh_user} | top_languages={gh_langs}")
        for idx, hl in enumerate(list(enr.get("github_highlights") or [])[:_MAX_HIGHLIGHTS], 1):
            blocks.append(f"[GitHub Repo Highlight #{idx}] {hl}")
        if portfolio := str(enr.get("portfolio_summary") or "").strip():
            blocks.append(f"[CV Portfolio Summary] {portfolio[:400]}")
    return "\n".join(blocks) if blocks else "[Empty Profile]"


def build_cv_tailor_user_prompt(
    *,
    profile: Mapping[str, Any],
    company_name: str,
    job_title: str,
    job_level: str,
    required_skills: Sequence[str],
    nice_to_have_skills: Sequence[str],
    job_description: str,
    matched_skills: Sequence[str],
    missing_skills: Sequence[str],
    unverified_missing_skills: Sequence[str],
    focus_skills: Sequence[str],
    company_tech_stack: Sequence[str] = (),
    language: str = "vi",
) -> str:
    """Assemble the user prompt with verbatim candidate evidence and target JD constraints."""
    lang_directive = (
        "Viết `rewritten_bullets` (`original_text`, `rewritten_text`) bằng tiếng Việt "
        "chuyên nghiệp; viết toàn bộ `improvement_rationale` và `project_recommendations` "
        "(`title`, `description`, `estimated_effort`, `company_gap_rationale`) bằng tiếng Việt."
        if language == "vi"
        else "Write `rewritten_bullets` (`original_text`, `rewritten_text`) strictly in concise, "
        "professional ATS English (never translate English CV bullets into Vietnamese). "
        "Keep ALL `project_recommendations` (`title`, `description`, `estimated_effort`, "
        "`company_gap_rationale`) and `improvement_rationale` explanations in clear Vietnamese."
    )
    evidence_block = _format_source_evidence_blocks(profile)
    unverified_str = ", ".join(unverified_missing_skills) if unverified_missing_skills else "(None)"
    focus_str = ", ".join(focus_skills) if focus_skills else "(Auto)"

    return (
        f"Prompt version: {CV_TAILOR_PROMPT_VERSION}\n"
        f"Output language directive: {lang_directive}\n\n"
        "## 1. TARGET JOB POSTING (JD)\n"
        f"- Company: {company_name}\n"
        f"- Role: {job_title} (Level: {job_level or 'unspecified'})\n"
        f"- Required Skills [jd_required]: {', '.join(required_skills) or 'N/A'}\n"
        f"- Nice-to-Have Skills [jd_nice_to_have]: {', '.join(nice_to_have_skills) or 'N/A'}\n"
        f"- Company Tech Stack [company_tech_stack]: {', '.join(company_tech_stack) or 'N/A'}\n"
        f"- Matched Skills: {', '.join(matched_skills) or 'N/A'}\n"
        f"- Missing Skills from Match Analysis: {', '.join(missing_skills) or 'N/A'}\n"
        f"- Candidate Focus Skills (if grounded): {focus_str}\n"
        f"- JD Description [jd_description]: {job_description[:_MAX_DESC_CHARS]}\n\n"
        "## 2. FORBIDDEN UNVERIFIED SKILLS (DO NOT INSERT INTO rewritten_bullets)\n"
        f"UNVERIFIED_MISSING_SKILLS: {unverified_str}\n\n"
        "## 3. AUTHENTIC CANDIDATE SOURCE TEXT (COPY evidence_excerpt VERBATIM >= 15 CHARS)\n"
        f"{evidence_block}\n\n"
        "Return valid JSON matching LLMTailorCvOutput."
    )
