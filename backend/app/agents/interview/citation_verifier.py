"""Deterministic turn-citation & anti-vagueness verifier for AI Mock Interviews (0 LLM calls)."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.schemas import interview as dto
from app.services import explainability as exp
from app.services.explainability.evidence_inventory import normalize_text, truncate_text

_TURN_NUM_RE = re.compile(r"(?:lượt|turn)\s*#?\s*(\d+)", re.IGNORECASE)
_INLINE_TURN_TAG_RE = re.compile(
    r"\[?\s*(?:lượt|turn)\s*#?\s*(\d+)(?:\s*,\s*#?\s*\d+)*\s*\]?", re.IGNORECASE
)
_CAMEL_IDENT_RE = re.compile(r"(?:@\w+|\b[a-z]+[A-Z]\w*\b|\b[A-Z][a-z0-9]+[A-Z]\w*\b)")
_EXTRA_INTERVIEW_VAGUE_RE = re.compile(
    r"\b(?:nắm kiến thức ổn|kiến thức ổn|kiến thức cơ bản ổn|giao tiếp khá|trình bày khá"
    r"|trình bày ổn|trả lời khá|trả lời ổn|trả lời tốt|đúng trọng tâm|hoàn chỉnh"
    r"|cần cố gắng hơn|cần cải thiện thêm|cần tìm hiểu thêm|có tiềm năng)\b",
    re.IGNORECASE,
)
_PILLAR_LABELS_VI = {
    "fundamentals": "Kiến thức nền tảng",
    "project_depth": "Chiều sâu thực chiến dự án",
    "communication": "Tư duy trình bày & giao tiếp kỹ thuật",
}


@dataclass(frozen=True, slots=True)
class CandidateTurnRecord:
    """Indexed candidate turn within 1..total_turns for deterministic citation lookup."""

    turn_number: int
    target_skill: str
    question: str
    answer: str
    tokens: frozenset[str]


def _safe_turn_int(raw: Any, max_turn: int) -> int | None:
    if not isinstance(raw, bool) and isinstance(raw, (int, str)):
        try:
            val = int(raw)
            return val if 1 <= val <= max_turn else None
        except ValueError:
            return None
    return None


def build_candidate_turns_map(
    turns_history: Sequence[Mapping[str, Any]], *, current_turn: int, total_turns: int,
    current_skill: str = "", answer_text: str = "",
) -> dict[int, CandidateTurnRecord]:
    """Index real candidate turns within 1..total_turns, including the in-flight turn."""
    max_turn = max(1, int(total_turns or 1))
    questions, answers, skills = {}, {}, {}
    for item in turns_history:
        if (t_no := _safe_turn_int(item.get("turn_number"), max_turn)) is None:
            continue
        sk, content = normalize_text(item.get("target_skill")), normalize_text(item.get("content"))
        if item.get("role") == "interviewer":
            questions[t_no] = content
            if sk:
                skills[t_no] = sk
        elif item.get("role") == "candidate" and content:
            answers[t_no] = content
            if sk and t_no not in skills:
                skills[t_no] = sk
    if 1 <= current_turn <= max_turn and (cur_ans := normalize_text(answer_text)):
        answers[current_turn] = cur_ans
        if cur_sk := normalize_text(current_skill):
            skills[current_turn] = cur_sk
    turn_nums = sorted(answers) or sorted(questions) or [min(max(1, current_turn), max_turn)]
    default_sk = normalize_text(current_skill) or "Kỹ thuật phần mềm"
    return {
        t: CandidateTurnRecord(
            t, sk := (skills.get(t) or default_sk), q := questions.get(t, ""),
            a := answers.get(t, ""), exp.extract_keyword_tokens(f"{sk} {q} {a}"),
        )
        for t in turn_nums
    }


def sanitize_cited_turns(
    raw_turns: Sequence[Any] | None, query_text: str, turns_map: Mapping[int, CandidateTurnRecord],
    *, fallback_hint: str = "",
) -> list[int]:
    """Filter out hallucinated turn numbers; remap empty results to the best matching real turn."""
    max_bound = max(turns_map) if turns_map else 1
    valid = {t for raw in (raw_turns or ()) if (t := _safe_turn_int(raw, max_bound)) in turns_map}
    if valid:
        return sorted(valid)
    in_text = {int(m.group(1)) for m in _TURN_NUM_RE.finditer(query_text or "")} & set(turns_map)
    if in_text:
        return sorted(in_text)
    clean_q = normalize_text(f"{query_text} {fallback_hint}").casefold()
    q_tok = exp.extract_keyword_tokens(clean_q)
    best = max(turns_map.values(), key=lambda r: (
        (3.0 if r.target_skill.casefold() in clean_q else 0.0)
        + len(q_tok & exp.extract_keyword_tokens(r.target_skill)) * 2.0
        + float(len(q_tok & r.tokens)), len(r.answer), -r.turn_number,
    ))
    return [best.turn_number]


def _tag(cited_turns: Sequence[int]) -> str:
    return f"[Lượt {', '.join(f'#{t}' for t in cited_turns)}]"


def _scrub_refs(text: str, valid_turns: Mapping[int, Any], fallback_turn: int) -> str:
    def _repl(m: re.Match[str]) -> str:
        return m.group(0) if int(m.group(1)) in valid_turns else f"Lượt #{fallback_turn}"

    return normalize_text(re.sub(r"(?:Lượt|lượt|Turn|turn)\s*#?\s*(\d+)", _repl, text))


def _is_specific(text: str, inv: exp.EvidenceInventory) -> bool:
    if not (stripped := normalize_text(_INLINE_TURN_TAG_RE.sub(" ", text))):
        return False
    aud = exp.audit_claim_specificity(
        stripped, inv.known_tech_terms, known_entities=inv.entity_names
    )
    concrete = bool(
        aud.tech_terms_found or aud.has_entity_reference or _CAMEL_IDENT_RE.search(stripped)
    )
    if (aud.vague_phrases or _EXTRA_INTERVIEW_VAGUE_RE.search(stripped)) and not concrete:
        return False
    return aud.is_specific or concrete


def _resolve_anchor(
    inv: exp.EvidenceInventory, skill: str, job_ctx: Mapping[str, Any], raw: str | None = None
) -> str:
    if (clean_raw := normalize_text(raw)) and not inv.is_empty:
        res = exp.resolve_and_verify_anchor(
            inv, cited_label=clean_raw, cited_excerpt=f"{skill} {clean_raw}", min_overlap=0.5
        )
        if res.verified and res.anchor is not None:
            if res.anchor.source_label.casefold() in clean_raw.casefold():
                return truncate_text(clean_raw, 280)
            return truncate_text(f"{res.anchor.source_label} — {clean_raw}", 280)
    sk_cf, sk_tok = normalize_text(skill).casefold(), exp.extract_keyword_tokens(skill)
    cand_anchors = sorted(inv.by_side("candidate"), key=lambda a: a.source_type != "github")
    for anc in cand_anchors:
        if anc.anchor_id != "CV-SUM" and (
            (sk_cf and sk_cf in anc.excerpt.casefold()) or (sk_tok & anc.tokens)
        ):
            return truncate_text(f"{anc.source_label} ({skill}): {anc.excerpt}", 260)
    comp = normalize_text(job_ctx.get("company_name")) or "Công ty mục tiêu"
    title = normalize_text(job_ctx.get("job_title")) or "Software Engineer"
    missing_cf = {normalize_text(s).casefold() for s in (job_ctx.get("missing_skills") or [])}
    if sk_cf and sk_cf in missing_cf:
        return truncate_text(f"JD: Kỹ năng bổ sung vị trí {title} tại {comp} ({skill})", 260)
    if (jd_req := inv.get("JD-REQ")) is not None:
        return truncate_text(f"{jd_req.source_label} tại {comp} ({skill})", 260)
    return truncate_text(f"JD: Yêu cầu kỹ thuật vị trí {title} ({skill})", 260)


def _quote(rec: CandidateTurnRecord) -> str:
    return f'Lượt #{rec.turn_number} ({rec.target_skill}): "{truncate_text(rec.answer, 150)}"'


def verify_and_enrich_turn_feedback(
    turn_feedback: dto.TurnFeedback, *, answer_text: str, current_skill: str,
    profile: Mapping[str, Any], job_context: Mapping[str, Any],
) -> dto.TurnFeedback:
    """Verify reference_anchor and enrich TurnFeedback when flash-lite omits details or is vague."""
    inv = exp.build_evidence_inventory(profile, job_context)
    skill = normalize_text(current_skill) or "Kỹ thuật phần mềm"
    clean_ans = normalize_text(answer_text)
    anchor = _resolve_anchor(inv, skill, job_context, turn_feedback.reference_anchor)
    proof = normalize_text(turn_feedback.demonstrated_proof)
    if not proof or not _is_specific(proof, inv):
        idents = list(dict.fromkeys(_CAMEL_IDENT_RE.findall(clean_ans)))[:3]
        terms = exp.audit_claim_specificity(clean_ans, inv.known_tech_terms).tech_terms_found
        found, snip = list(dict.fromkeys([*idents, *terms]))[:4], truncate_text(clean_ans, 140)
        if turn_feedback.score_hint == "weak" and not found:
            proof = f'Câu trả lời về {skill} ("{snip}") chưa nêu rõ cơ chế kỹ thuật cốt lõi.'
        elif found:
            proof = f'Ứng viên nêu trực tiếp ({", ".join(found)}) cho {skill}: "{snip}".'
        else:
            proof = f'Ứng viên trình bày hướng xử lý cho {skill}: "{snip}".'
    missing = normalize_text(turn_feedback.missing_mechanics)
    if not missing and turn_feedback.score_hint in {"partial", "weak"}:
        missing = f"Cần phân tích sâu hơn cơ chế nội tại và xử lý edge cases khi áp dụng {skill}."
    elif missing and not _is_specific(missing, inv):
        missing = f"{missing.rstrip('.')} (xoáy sâu cơ chế và edge cases của {skill})."
    takeaway = normalize_text(turn_feedback.key_takeaway)
    if not _is_specific(takeaway, inv):
        takeaway = truncate_text(f"{takeaway.rstrip('.')} — Chủ đề {skill}: {proof}", 480)
    return dto.TurnFeedback(
        score_hint=turn_feedback.score_hint, key_takeaway=takeaway,
        demonstrated_proof=proof, missing_mechanics=missing or None, reference_anchor=anchor,
    )


def verify_and_enrich_summary_feedback(
    summary: dto.SummaryFeedback, *, rubric: dto.RubricBreakdown,
    turns_history: Sequence[Mapping[str, Any]], current_turn: int, total_turns: int,
    current_skill: str, answer_text: str,
    profile: Mapping[str, Any], job_context: Mapping[str, Any],
) -> dto.SummaryFeedback:
    """Verify turn citations (1..total_turns) and enrich 3-pillar Rubric explanations."""
    inv = exp.build_evidence_inventory(profile, job_context)
    t_map = build_candidate_turns_map(
        turns_history, current_turn=current_turn, total_turns=total_turns,
        current_skill=current_skill, answer_text=answer_text,
    )
    raw_p = summary.pillar_rationales or dto.RubricPillarRationales()

    def _pillar(
        key: str, raw: dto.PillarEvaluationDetail, score: int
    ) -> dto.PillarEvaluationDetail:
        q_txt = f"{raw.rationale} {' '.join(raw.turn_quotes)}"
        cited = sanitize_cited_turns(raw.cited_turns, q_txt, t_map, fallback_hint=key)
        quotes = [
            (qr if _TURN_NUM_RE.search(qr) else f"Lượt #{t}: {qr}")
            if (qr := _scrub_refs(raw.turn_quotes[i], t_map, t) if i < len(raw.turn_quotes) else "")
            and (exp.extract_keyword_tokens(qr) & t_map[t].tokens)
            else _quote(t_map[t])
            for i, t in enumerate(cited)
        ]
        rat, tag, rec0 = _scrub_refs(raw.rationale, t_map, cited[0]), _tag(cited), t_map[cited[0]]
        if not rat or not _is_specific(rat, inv):
            base = f"{rat.rstrip('.')}. " if rat else ""
            lbl, snip = _PILLAR_LABELS_VI[key], truncate_text(rec0.answer, 105)
            rat = f'{tag} {base}{lbl} ({score}/100) ở {rec0.target_skill}: "{snip}".'
        elif not _TURN_NUM_RE.search(rat):
            rat = f"{tag} {rat}"
        return dto.PillarEvaluationDetail(
            score=score, rationale=truncate_text(rat, 680), cited_turns=cited, turn_quotes=quotes
        )

    def _items(
        raw_cited: Sequence[dto.CitedFeedbackItem], legacy: Sequence[str], *, is_strength: bool
    ) -> tuple[list[dto.CitedFeedbackItem], list[str]]:
        seeds = list(raw_cited) or [
            dto.CitedFeedbackItem(claim=s) for s in legacy if normalize_text(s)
        ]
        items_out, strs_out = [], []
        for it in seeds[:4]:
            cited = sanitize_cited_turns(
                it.cited_turns, f"{it.claim} {it.evidence} {it.target_context}", t_map
            )
            rec, claim = t_map[cited[0]], _scrub_refs(it.claim, t_map, cited[0])
            if not _is_specific(claim, inv):
                act = "Thể hiện kỹ thuật" if is_strength else "Cần đào sâu cơ chế"
                snip = truncate_text(rec.answer, 90)
                claim = f'{claim.rstrip(".")} — {act} về {rec.target_skill} ("{snip}").'
            ev = _scrub_refs(it.evidence, t_map, cited[0])
            ev = ev if (ev and _is_specific(ev, inv)) else _quote(rec)
            ctx = _resolve_anchor(inv, rec.target_skill, job_context, it.target_context)
            items_out.append(dto.CitedFeedbackItem(
                claim=truncate_text(claim, 480), cited_turns=cited,
                evidence=truncate_text(ev, 480), target_context=ctx,
            ))
            plain = claim if f"[Lượt #{cited[0]}" in claim else f"{_tag(cited)} {claim}"
            strs_out.append(truncate_text(plain, 490))
        return items_out, strs_out

    c_str, s_str = _items(summary.cited_strengths, summary.strengths, is_strength=True)
    c_imp, i_str = _items(summary.cited_improvements, summary.improvements, is_strength=False)
    return dto.SummaryFeedback(
        strengths=s_str, improvements=i_str, cited_strengths=c_str, cited_improvements=c_imp,
        recommended_topics=[t for r in summary.recommended_topics if (t := normalize_text(r))],
        pillar_rationales=dto.RubricPillarRationales(
            fundamentals=_pillar("fundamentals", raw_p.fundamentals, rubric.fundamentals),
            project_depth=_pillar("project_depth", raw_p.project_depth, rubric.project_depth),
            communication=_pillar("communication", raw_p.communication, rubric.communication),
        ),
    )


def verify_turn_for_state(
    turn_feedback: dto.TurnFeedback, state: Mapping[str, Any], current_skill: str
) -> dict[str, Any]:
    """Verify TurnFeedback against InterviewGraphState and dump JSON-safe dict."""
    return verify_and_enrich_turn_feedback(
        turn_feedback, answer_text=str(state.get("answer_text") or ""), current_skill=current_skill,
        profile=state.get("candidate_profile") or {}, job_context=state.get("job_context") or {},
    ).model_dump(mode="json")


def verify_final_for_state(
    out: dto.LLMFinalEvaluationOutput, state: Mapping[str, Any], *,
    current_skill: str, total_turns: int,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Verify final TurnFeedback and SummaryFeedback against InterviewGraphState."""
    sf = verify_and_enrich_summary_feedback(
        out.summary_feedback, rubric=out.rubric_breakdown,
        turns_history=state.get("turns_history") or [], total_turns=total_turns,
        current_turn=int(state.get("current_turn") or total_turns), current_skill=current_skill,
        answer_text=str(state.get("answer_text") or ""),
        profile=state.get("candidate_profile") or {}, job_context=state.get("job_context") or {},
    ).model_dump(mode="json")
    return verify_turn_for_state(out.turn_feedback, state, current_skill), sf
