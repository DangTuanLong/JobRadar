"""Deterministic 2-way evidence verification and fallback synthesis for Matching Agent."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.agents.citation_lookup import (
    MISSING_CANDIDATE_LABEL,
    as_cand_type,
    as_comp_type,
    build_profile_skill_map,
    find_anchor_mentioning,
    lookup_candidate_evidence,
    lookup_company_evidence,
    normalize_cite,
    normalize_tag,
    resolve_cited_side,
)
from app.core.constants import MATCH_EXPLAIN_MAX_KEY_CLAIMS, MATCH_EXPLAIN_MIN_KEY_CLAIMS
from app.schemas.match import LLMMatchEvaluationItem, ScoreBreakdown
from app.schemas.match_explainability import (
    CandidateSourceType,
    KeyClaimItem,
    LLMSkillAssessmentItem,
    MatchExplanationDetails,
    PillarExplanation,
    PillarExplanations,
    SkillAssessmentItem,
    SkillMatchStatus,
)
from app.services.enrichment.skill_provenance import canonicalize_skill_key
from app.services.explainability import (
    EvidenceInventory,
    audit_claim_specificity,
    build_evidence_inventory,
    enrich_vague_rationale,
)
from app.services.explainability.evidence_inventory import normalize_text, truncate_text


def _verify_single_skill(
    skill_name: str,
    status: SkillMatchStatus,
    raw: LLMSkillAssessmentItem | None,
    profile_map: Mapping[str, Mapping[str, Any]],
    job: Mapping[str, Any],
    inv: EvidenceInventory,
) -> SkillAssessmentItem:
    company = normalize_text(job.get("company_name") or job.get("name")) or "Công ty"
    terms = set(inv.known_tech_terms) | {skill_name.lower()}
    j_t, j_lbl, j_url, j_proof, j_anc, j_ok = resolve_cited_side(
        inv,
        "company",
        normalize_text(raw.company_anchor_id) if raw else "",
        normalize_text(raw.company_source_label) if raw else "",
        raw.company_source_type if raw else "jd_required",
        raw.company_requirement_proof if raw else "",
        lambda: lookup_company_evidence(skill_name, job, inv),
    )
    effective_status: SkillMatchStatus = status
    if status == "missing":
        c_type: CandidateSourceType = "none"
        c_lbl, c_url, c_anc, c_ok = MISSING_CANDIDATE_LABEL, None, None, True
        c_proof = (normalize_text(raw.candidate_proof) if raw else "") or (
            f"Chưa ghi nhận bằng chứng triển khai {skill_name} trong CV hoặc GitHub công khai."
        )
    else:
        c_raw, c_lbl, c_url, c_proof, c_anc, c_ok = resolve_cited_side(
            inv,
            "candidate",
            normalize_text(raw.candidate_anchor_id) if raw else "",
            normalize_text(raw.candidate_source_label) if raw else "",
            (raw.candidate_source_type if raw and raw.candidate_source_type != "none" else "cv"),
            raw.candidate_proof if raw else "",
            lambda: lookup_candidate_evidence(skill_name, profile_map, inv),
        )
        c_type = "none" if c_raw == "none" else as_cand_type(c_raw)
        has_profile_proof = (
            canonicalize_skill_key(skill_name) in profile_map
            or skill_name.strip().lower() in profile_map
            or find_anchor_mentioning(inv.by_side("candidate"), skill_name) is not None
        )
        if (
            c_type == "none"
            or c_lbl == MISSING_CANDIDATE_LABEL
            or (not c_ok and not has_profile_proof)
        ):
            effective_status = "missing"
            c_type, c_lbl, c_url, c_anc, c_ok = "none", MISSING_CANDIDATE_LABEL, None, None, True
            c_proof = (
                f"Chưa ghi nhận bằng chứng triển khai {skill_name} trong CV hoặc GitHub công khai."
            )

    raw_fit = (
        "" if effective_status != status else (normalize_text(raw.fit_rationale) if raw else "")
    )
    if not raw_fit:
        short_p = truncate_text(c_proof, 85)
        raw_fit = (
            f"Ứng viên đã thực hành {skill_name} tại {c_lbl} ({short_p}), đáp ứng {j_lbl}."
            if effective_status == "matched"
            else f"{company} cần {skill_name} ({j_lbl}) nhưng hồ sơ chưa có dự án kiểm chứng."
        )
    anc = c_anc if (effective_status == "matched" and c_anc is not None) else j_anc
    fit = enrich_vague_rationale(raw_fit, anc, known_tech_terms=terms).text
    return SkillAssessmentItem(
        skill_name=skill_name,
        status=effective_status,
        candidate_source_type=c_type,
        candidate_source_label=c_lbl,
        candidate_source_url=c_url,
        candidate_proof=c_proof,
        company_source_type=as_comp_type(j_t),
        company_source_label=j_lbl,
        company_source_url=j_url,
        company_requirement_proof=j_proof,
        fit_rationale=fit,
        grounding_verified=bool(c_ok and j_ok),
    )


def reconcile_verified_skill_lists(
    assessments: Sequence[SkillAssessmentItem],
    matched_skills: Sequence[str],
    missing_skills: Sequence[str],
) -> tuple[list[str], list[str]]:
    """Move any unverified matched skill downgraded to missing out of matched_skills."""
    missing_keys = {
        canonicalize_skill_key(a.skill_name)
        for a in assessments
        if a.status == "missing" or a.candidate_source_type == "none"
    }
    if not missing_keys:
        return list(matched_skills), list(missing_skills)
    verified_matched: list[str] = []
    verified_missing: list[str] = list(missing_skills)
    seen_missing = {canonicalize_skill_key(s) for s in verified_missing}
    for skill in matched_skills:
        key = canonicalize_skill_key(skill)
        if key in missing_keys:
            if key not in seen_missing:
                seen_missing.add(key)
                verified_missing.append(skill)
        else:
            verified_matched.append(skill)
    return verified_matched, verified_missing


def _build_pillars(
    item: LLMMatchEvaluationItem,
    bd: ScoreBreakdown,
    profile: Mapping[str, Any],
    job: Mapping[str, Any],
    matched: Sequence[str],
    missing: Sequence[str],
    inv: EvidenceInventory,
) -> PillarExplanations:
    terms, years = set(inv.known_tech_terms), float(profile.get("years_of_experience") or 0.0)
    level = normalize_text(job.get("job_level") or job.get("level")) or "mục tiêu"
    comp = normalize_text(job.get("company_name") or job.get("name")) or "công ty"
    c0, j0 = next(iter(inv.by_side("candidate")), None), next(iter(inv.by_side("company")), None)
    gh = next((a for a in inv.anchors if a.anchor_id.startswith("GH-REPO-")), c0)
    exp1 = inv.get("CV-EXP-1") or c0
    m_str, gap_str = (", ".join(matched[:4]) or "nền tảng"), ", ".join(missing[:3])
    specs = {
        "skills": (
            bd.skills,
            f"Khớp {len(matched)} kỹ năng ({m_str}) đối chiếu trực tiếp với JD.",
            f"Cần bổ sung {gap_str} theo yêu cầu của {comp}." if gap_str else None,
            gh or j0,
            [a.source_label for a in (gh, inv.get("JD-REQ") or j0) if a],
        ),
        "experience": (
            bd.experience,
            f"Ghi nhận {years:.1f} năm kinh nghiệm thực tế so với cấp độ {level}.",
            f"Cần tích lũy thêm độ sâu vận hành ở cấp độ {level}." if bd.experience < 85 else None,
            exp1,
            [a.source_label for a in (exp1, inv.get("JD-DESC") or j0) if a],
        ),
        "projects": (
            bd.projects,
            f"Dự án thực hành liên quan trực tiếp tới bài toán kỹ thuật tại {comp}.",
            f"Nên mở rộng thêm dự án sát Tech Stack của {comp}." if bd.projects < 85 else None,
            gh or exp1,
            [a.source_label for a in (gh or c0, inv.get("COMP-STACK") or j0) if a],
        ),
    }
    built: dict[str, PillarExplanation] = {}
    for name, (sc, def_pos, def_lim, anc, fb_tags) in specs.items():
        rp: PillarExplanation = getattr(item.pillar_explanations, name)
        raw_pos = normalize_text(rp.positive_factors) or def_pos
        pos = enrich_vague_rationale(raw_pos, anc, known_tech_terms=terms).text
        lim_r = normalize_text(rp.limiting_factors) or def_lim
        lim = enrich_vague_rationale(lim_r, j0, known_tech_terms=terms).text if lim_r else None
        tags = [t for r in rp.source_tags if (t := normalize_tag(r, inv))]
        built[name] = PillarExplanation(
            score=sc,
            positive_factors=pos,
            limiting_factors=lim,
            source_tags=list(dict.fromkeys(tags or fb_tags))[:4],
        )
    return PillarExplanations(**built)


def build_verified_explanation_details(
    item: LLMMatchEvaluationItem,
    *,
    profile: Mapping[str, Any],
    job: Mapping[str, Any],
    web_snippets: Sequence[Mapping[str, Any]],
    matched_skills: Sequence[str],
    missing_skills: Sequence[str],
) -> tuple[MatchExplanationDetails, str]:
    """Verify citations, eliminate vague claims, and backfill 100% 2-way skill assessments."""
    inv = build_evidence_inventory(profile, job, web_snippets)
    p_map = build_profile_skill_map(profile)
    raw_map: dict[str, LLMSkillAssessmentItem] = {}
    for rsa in item.skill_assessments:
        raw_map.setdefault(rsa.skill_name.strip().lower(), rsa)
        raw_map.setdefault(canonicalize_skill_key(rsa.skill_name), rsa)

    targets: list[tuple[str, SkillMatchStatus]] = [
        *((s, "matched") for s in matched_skills),
        *((s, "missing") for s in missing_skills),
    ] or [(r.skill_name, r.status) for r in item.skill_assessments[:10]]
    assessments: list[SkillAssessmentItem] = []
    seen: set[str] = set()
    for sk, st in targets:
        if sk.strip() and (nk := canonicalize_skill_key(sk)) not in seen:
            seen.add(nk)
            raw_m = raw_map.get(sk.strip().lower()) or raw_map.get(nk)
            assessments.append(_verify_single_skill(sk, st, raw_m, p_map, job, inv))

    verified_matched, verified_missing = reconcile_verified_skill_lists(
        assessments, matched_skills, missing_skills
    )
    pillars = _build_pillars(
        item, item.score_breakdown, profile, job, verified_matched, verified_missing, inv
    )
    terms = set(inv.known_tech_terms)
    prim = next(iter(inv.by_side("candidate")), None) or next(iter(inv.by_side("company")), None)

    claims: list[KeyClaimItem] = []
    for rc in item.key_claims[:MATCH_EXPLAIN_MAX_KEY_CLAIMS]:
        cc = normalize_cite(rc.candidate_cite, "candidate", inv)
        jc = normalize_cite(rc.company_cite, "company", inv)
        anc = inv.find_by_label(cc) or inv.find_by_label(jc) or prim
        clean_claim = enrich_vague_rationale(rc.claim, anc, known_tech_terms=terms).text
        claims.append(KeyClaimItem(claim=clean_claim, candidate_cite=cc, company_cite=jc))
    for sa in assessments:
        if len(claims) >= MATCH_EXPLAIN_MIN_KEY_CLAIMS:
            break
        claims.append(
            KeyClaimItem(
                claim=sa.fit_rationale,
                candidate_cite=sa.candidate_source_label,
                company_cite=sa.company_source_label,
            )
        )
    while len(claims) < MATCH_EXPLAIN_MIN_KEY_CLAIMS:
        txt = pillars.skills.positive_factors if not claims else pillars.experience.positive_factors
        claims.append(
            KeyClaimItem(
                claim=txt,
                candidate_cite=normalize_cite("", "candidate", inv),
                company_cite=normalize_cite("", "company", inv),
            )
        )

    reasoning = item.reasoning.strip()
    if not audit_claim_specificity(reasoning, terms, known_entities=inv.entity_names).is_specific:
        reasoning = enrich_vague_rationale(reasoning, prim, known_tech_terms=terms).text
    return (
        MatchExplanationDetails(
            pillar_explanations=pillars,
            skill_assessments=assessments,
            key_claims=claims[:MATCH_EXPLAIN_MAX_KEY_CLAIMS],
        ),
        reasoning,
    )
