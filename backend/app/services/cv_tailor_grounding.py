"""Deterministic 2-way candidate & JD grounding verification for CV Tailoring."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from app.core.logging import get_logger
from app.prompts.cv_tailor_prompt import (
    build_candidate_corpora,
    compute_unverified_missing_skills,
    contains_skill_term,
    normalize_whitespace_lower,
)
from app.schemas.cv_tailor import (
    MAX_PROJECT_RECOMMENDATIONS,
    MAX_REWRITTEN_BULLETS,
    MIN_EVIDENCE_EXCERPT_CHARS,
    GroundedBulletRewrite,
    JdSourceType,
    LLMBulletRewriteItem,
    ProjectUpgradeSuggestion,
)
from app.services.explainability import audit_claim_specificity
from app.services.explainability.evidence_inventory import (
    extract_keyword_tokens,
    normalize_text,
    truncate_text,
)

logger = get_logger(__name__)

CORE_TOKEN_OVERLAP_THRESHOLD = 0.80
MIN_OVERLAP_TOKENS = 3
JD_TARGET_OVERLAP_THRESHOLD = 0.60

_CORE_TOKEN_RE = re.compile(r"[\w.+#-]+", flags=re.UNICODE)
_QUOTE_STRIP_CHARS = " \t\r\n\"'«»“”‘’…"
_JD_FILLER_TOKENS = frozenset(
    {"jd", "yêu", "cầu", "bắt", "buộc", "ưu", "tiên", "mô", "tả", "công", "việc", "ty", "vị", "trí"}
)


def _extract_core_tokens(text: str) -> list[str]:
    return [t for r in _CORE_TOKEN_RE.findall(text.lower()) if len(t := r.strip(".-_")) >= 2]


def is_excerpt_grounded(excerpt: str, corpus_norm: str) -> bool:
    """Verify excerpt (>=15 chars) via normalized substring or >=80% core token overlap."""
    clean_excerpt = excerpt.strip(_QUOTE_STRIP_CHARS)
    if len(clean_excerpt) < MIN_EVIDENCE_EXCERPT_CHARS or not corpus_norm:
        return False
    if normalize_whitespace_lower(clean_excerpt) in corpus_norm:
        return True
    excerpt_tokens = _extract_core_tokens(clean_excerpt)
    if len(excerpt_tokens) < MIN_OVERLAP_TOKENS:
        return False
    corpus_set = set(_extract_core_tokens(corpus_norm))
    return (sum(t in corpus_set for t in excerpt_tokens) / len(excerpt_tokens)) >= (
        CORE_TOKEN_OVERLAP_THRESHOLD
    )


def _clean_keywords(keywords: Sequence[str], unverified_lower: set[str]) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for kw in keywords:
        text = kw.strip()
        if text and text.lower() not in seen and text.lower() not in unverified_lower:
            seen.add(text.lower())
            cleaned.append(text)
    return cleaned


def _str_seq(values: Any) -> list[str]:
    if not isinstance(values, (list, tuple)):
        return []
    return [t for v in values if isinstance(v, str) and (t := normalize_text(v))]


def _matching_jd_skills(text_lower: str, skills: Sequence[str]) -> list[str]:
    return [sk for sk in skills if contains_skill_term(text_lower, sk)]


def _is_jd_target_grounded(target: str, all_jd_skills: Sequence[str], jd_corpus_norm: str) -> bool:
    clean = normalize_text(target)
    if not clean or not jd_corpus_norm:
        return False
    low = clean.lower()
    if any(contains_skill_term(low, sk) for sk in all_jd_skills):
        return True
    if normalize_whitespace_lower(clean) in jd_corpus_norm:
        return True
    q_tokens = extract_keyword_tokens(clean) - _JD_FILLER_TOKENS
    if len(q_tokens) < 2:
        return False
    jd_tokens = extract_keyword_tokens(jd_corpus_norm)
    shared = len(q_tokens & jd_tokens)
    return shared >= 2 and (shared / len(q_tokens)) >= JD_TARGET_OVERLAP_THRESHOLD


def _resolve_jd_target(
    raw_type: JdSourceType,
    raw_target: str,
    keywords: Sequence[str],
    rewritten_text: str,
    job_context: Mapping[str, Any] | None,
) -> tuple[JdSourceType, str]:
    clean_target = normalize_text(raw_target)
    if not job_context:
        if clean_target:
            return raw_type, clean_target
        kw_str = ", ".join(keywords[:3]) or "kỹ năng trọng tâm"
        return raw_type, f"Yêu cầu kỹ thuật ({kw_str}) của vị trí ứng tuyển."

    req = _str_seq(job_context.get("required_skills"))
    nice = _str_seq(job_context.get("nice_to_have_skills"))
    stack = _str_seq(job_context.get("company_tech_stack") or job_context.get("tech_stack"))
    desc = normalize_text(job_context.get("job_description") or job_context.get("description"))
    title = normalize_text(job_context.get("job_title") or job_context.get("title")) or "JD"
    comp = normalize_text(job_context.get("company_name") or job_context.get("name")) or "công ty"
    all_skills = [*req, *nice, *stack]
    jd_norm = normalize_whitespace_lower(" ".join([*all_skills, desc, title]))

    if clean_target and _is_jd_target_grounded(clean_target, all_skills, jd_norm):
        low = clean_target.lower()
        if _matching_jd_skills(low, req):
            return "jd_required", clean_target
        if _matching_jd_skills(low, nice) and raw_type == "jd_required":
            return "jd_nice_to_have", clean_target
        stack_ok = raw_type not in {"company_tech_stack", "jd_description"}
        if _matching_jd_skills(low, stack) and stack_ok:
            return "company_tech_stack", clean_target
        return raw_type, clean_target

    probe = normalize_whitespace_lower(f"{' '.join(keywords)} {rewritten_text}")
    if hit_req := _matching_jd_skills(probe, req):
        return "jd_required", f"JD yêu cầu bắt buộc: {', '.join(hit_req[:3])}."
    if hit_nice := _matching_jd_skills(probe, nice):
        return "jd_nice_to_have", f"JD ưu tiên (nice-to-have): {', '.join(hit_nice[:3])}."
    if hit_stack := _matching_jd_skills(probe, stack):
        return "company_tech_stack", f"Tech Stack {comp}: {', '.join(hit_stack[:3])}."
    if desc:
        return "jd_description", f"Mô tả công việc {title}: {truncate_text(desc, 110)}"
    if req:
        return "jd_required", f"JD yêu cầu bắt buộc: {', '.join(req[:3])}."
    kw_str = ", ".join(keywords[:3]) or title
    return "jd_description", f"Yêu cầu kỹ thuật của vị trí {kw_str}."


def _ensure_improvement_rationale(
    raw_rationale: str,
    keywords: Sequence[str],
    evidence_ref: str,
    jd_target: str,
    known_terms: set[str],
) -> str:
    clean = normalize_text(raw_rationale)
    if clean and audit_claim_specificity(clean, known_terms).is_specific:
        return clean
    kw_label = ", ".join(keywords[:3]) or evidence_ref
    concrete = (
        f"Làm nổi bật kỹ năng thực chiến ({kw_label}) theo cấu trúc Hành động – Kết quả "
        f"để khớp trực tiếp với ({truncate_text(jd_target, 90)})."
    )
    return f"{clean.rstrip(' .')}. {concrete}" if clean else concrete


def verify_grounding(
    raw_bullets: Sequence[LLMBulletRewriteItem],
    *,
    profile: Mapping[str, Any],
    missing_skills: Sequence[str],
    match_id: str = "",
    job_context: Mapping[str, Any] | None = None,
) -> list[GroundedBulletRewrite]:
    """Filter out fabricated candidate excerpts/injected skills and ground 2-way JD citations."""
    _, gh_norm, full_norm = build_candidate_corpora(profile)
    unverified = compute_unverified_missing_skills(missing_skills, full_norm)
    unverified_lower = {s.lower() for s in unverified}
    known_terms = {s.lower() for s in missing_skills}
    if job_context:
        for key in ("required_skills", "nice_to_have_skills", "company_tech_stack", "tech_stack"):
            known_terms.update(s.lower() for s in _str_seq(job_context.get(key)))

    verified_bullets: list[GroundedBulletRewrite] = []
    for item in raw_bullets:
        rewritten_norm = normalize_whitespace_lower(item.rewritten_text)
        kw_norm = normalize_whitespace_lower(" ".join(item.highlighted_keywords))
        injected = next(
            (
                sk
                for sk in unverified
                if contains_skill_term(rewritten_norm, sk) or contains_skill_term(kw_norm, sk)
            ),
            None,
        )
        if injected is not None:
            logger.warning(
                "Dropped hallucinated CV bullet for match_id=%s: injected unverified skill='%s'.",
                match_id,
                injected,
            )
            continue

        clean_excerpt = item.evidence_excerpt.strip(_QUOTE_STRIP_CHARS)
        if not is_excerpt_grounded(clean_excerpt, full_norm):
            logger.warning(
                "Dropped ungrounded CV bullet for match_id=%s: unverifiable evidence_excerpt.",
                match_id,
            )
            continue

        source = (
            "cv"
            if item.evidence_source == "github_repo" and not gh_norm
            else item.evidence_source
        )
        cleaned_kws = _clean_keywords(item.highlighted_keywords, unverified_lower)
        jd_src_type, jd_target = _resolve_jd_target(
            item.jd_source_type,
            item.jd_requirement_target,
            cleaned_kws,
            item.rewritten_text,
            job_context,
        )
        rationale = _ensure_improvement_rationale(
            item.improvement_rationale,
            cleaned_kws,
            item.evidence_ref.strip(),
            jd_target,
            known_terms | {k.lower() for k in cleaned_kws},
        )
        verified_bullets.append(
            GroundedBulletRewrite(
                section=item.section,
                original_text=item.original_text.strip(),
                rewritten_text=item.rewritten_text.strip(),
                highlighted_keywords=cleaned_kws,
                evidence_source=source,
                evidence_ref=item.evidence_ref.strip(),
                evidence_excerpt=clean_excerpt,
                jd_source_type=jd_src_type,
                jd_requirement_target=jd_target,
                improvement_rationale=rationale,
                grounding_verified=True,
            )
        )
        if len(verified_bullets) >= MAX_REWRITTEN_BULLETS:
            break
    return verified_bullets


def verify_project_recommendations(
    raw_recommendations: Sequence[ProjectUpgradeSuggestion],
    *,
    job_context: Mapping[str, Any] | None = None,
    missing_skills: Sequence[str] = (),
) -> list[ProjectUpgradeSuggestion]:
    """Ensure every project recommendation carries a specific, JD-grounded company_gap_rationale."""
    ctx = job_context or {}
    req = _str_seq(ctx.get("required_skills"))
    nice = _str_seq(ctx.get("nice_to_have_skills"))
    stack = _str_seq(ctx.get("company_tech_stack") or ctx.get("tech_stack"))
    desc = normalize_text(ctx.get("job_description") or ctx.get("description"))
    company = normalize_text(ctx.get("company_name") or ctx.get("name")) or "công ty mục tiêu"
    title = normalize_text(ctx.get("job_title") or ctx.get("title")) or "vị trí ứng tuyển"
    all_jd = [*req, *nice, *stack]
    jd_norm = normalize_whitespace_lower(" ".join([*all_jd, desc, title]))
    terms = {s.lower() for s in [*all_jd, *missing_skills]}

    verified_recs: list[ProjectUpgradeSuggestion] = []
    for rec in list(raw_recommendations)[:MAX_PROJECT_RECOMMENDATIONS]:
        targets = [t.strip() for t in rec.target_skills if t.strip()] or list(missing_skills[:2])
        probe = normalize_whitespace_lower(" ".join(targets))
        if hit_r := _matching_jd_skills(probe, req):
            sec = f"yêu cầu bắt buộc ({', '.join(hit_r)})"
        elif hit_n := _matching_jd_skills(probe, nice):
            sec = f"điểm cộng ưu tiên ({', '.join(hit_n)})"
        elif hit_s := _matching_jd_skills(probe, stack):
            sec = f"Tech Stack ({', '.join(hit_s)})"
        else:
            sec = f"lỗ hổng kỹ năng ({', '.join(targets) or title})"

        raw_gap = normalize_text(rec.company_gap_rationale)
        grounded_in_jd = not jd_norm or _is_jd_target_grounded(raw_gap, all_jd, jd_norm)
        target_terms = terms | {t.lower() for t in targets}
        specific = bool(raw_gap and audit_claim_specificity(raw_gap, target_terms).is_specific)
        gap_rationale = (
            raw_gap
            if (raw_gap and specific and grounded_in_jd)
            else f"Bù đắp trực tiếp {sec} của {company} cho vị trí {title}."
        )
        verified_recs.append(rec.model_copy(update={"company_gap_rationale": gap_rationale}))
    return verified_recs
