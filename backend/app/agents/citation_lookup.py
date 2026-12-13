"""Candidate and company citation lookup helpers for Two-Way Matching Explainability."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any, Literal, cast

from app.schemas.match_explainability import CandidateSourceType, CompanySourceType
from app.services.enrichment.skill_provenance import canonicalize_skill_key
from app.services.explainability import (
    EvidenceAnchor,
    EvidenceInventory,
    resolve_and_verify_anchor,
)
from app.services.explainability.evidence_inventory import normalize_text

MISSING_CANDIDATE_LABEL = "Chưa có bằng chứng trong Hồ sơ/GitHub"
_CAND_TYPES = frozenset({"cv", "github", "portfolio", "linkedin_pdf", "none"})
_COMP_TYPES = frozenset(
    {"jd_required", "jd_nice_to_have", "jd_description", "company_tech_stack", "web_evidence"}
)
ResolvedSide = tuple[str, str, str | None, str, EvidenceAnchor | None, bool]


def as_cand_type(raw: str | None) -> CandidateSourceType:
    return cast(CandidateSourceType, raw if raw in _CAND_TYPES else "cv")


def as_comp_type(raw: str | None) -> CompanySourceType:
    return cast(CompanySourceType, raw if raw in _COMP_TYPES else "jd_description")


def from_anchor(anc: EvidenceAnchor, proof: str = "") -> ResolvedSide:
    return anc.source_type, anc.source_label, anc.source_url, (proof or anc.excerpt), anc, True


def build_profile_skill_map(profile: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    mapping: dict[str, Mapping[str, Any]] = {}
    for raw in profile.get("skills") or []:
        if isinstance(raw, Mapping) and (name := normalize_text(raw.get("name"))):
            mapping.setdefault(name.lower(), raw)
            mapping.setdefault(canonicalize_skill_key(name), raw)
    return mapping


def find_anchor_mentioning(
    anchors: Sequence[EvidenceAnchor], skill_name: str
) -> EvidenceAnchor | None:
    if not (needle := skill_name.strip().lower()):
        return None
    return next(
        (
            a
            for a in anchors
            if needle in a.tokens or needle in f"{a.source_label} {a.excerpt}".lower()
        ),
        None,
    )


def lookup_candidate_evidence(
    skill_name: str, profile_map: Mapping[str, Mapping[str, Any]], inv: EvidenceInventory
) -> ResolvedSide:
    sk = profile_map.get(canonicalize_skill_key(skill_name)) or profile_map.get(skill_name.lower())
    cand_anchors = inv.by_side("candidate")
    if sk is not None:
        ev_list = sk.get("evidence_items")
        if isinstance(ev_list, list) and ev_list and isinstance(ev_list[0], Mapping):
            ev = ev_list[0]
            res = resolve_and_verify_anchor(
                inv,
                cited_label=str(ev.get("source_label") or ""),
                cited_url=str(ev.get("source_url") or "") or None,
                cited_excerpt=str(ev.get("proof_excerpt") or ""),
                expected_side="candidate",
            )
            proof = normalize_text(ev.get("proof_excerpt"))
            if res.verified and res.anchor is not None:
                return from_anchor(res.anchor, proof)
            lbl = normalize_text(ev.get("source_label")) or "CV: Hồ sơ ứng viên"
            fb_p = proof or f"Ứng viên sử dụng {skill_name} trong hồ sơ."
            return as_cand_type(str(ev.get("source_type"))), lbl, None, fb_p, None, True
        hit = find_anchor_mentioning(cand_anchors, skill_name) or inv.get("CV-SUM")
        if hit is not None:
            return from_anchor(hit)
        lvl = normalize_text(sk.get("level")) or "intermediate"
        return "cv", "CV: Hồ sơ ứng viên", None, f"Khai báo {skill_name} (mức {lvl}).", None, True
    if (hit := find_anchor_mentioning(cand_anchors, skill_name)) is not None:
        return from_anchor(hit)
    msg = f"Chưa ghi nhận bằng chứng triển khai {skill_name} trong CV hoặc GitHub công khai."
    return "none", MISSING_CANDIDATE_LABEL, None, msg, None, False


def _skill_in_list(skill_name: str, values: Any) -> bool:
    if not isinstance(values, (list, tuple)):
        return False
    target, low = canonicalize_skill_key(skill_name), skill_name.strip().lower()
    return any(
        isinstance(v, str) and (v.strip().lower() == low or canonicalize_skill_key(v) == target)
        for v in values
    )


def lookup_company_evidence(
    skill_name: str, job: Mapping[str, Any], inv: EvidenceInventory
) -> ResolvedSide:
    title = normalize_text(job.get("job_title") or job.get("title")) or "vị trí tuyển dụng"
    company = normalize_text(job.get("company_name") or job.get("name")) or "công ty"
    checks = (
        (
            "required_skills",
            "JD-REQ",
            "jd_required",
            f"JD yêu cầu bắt buộc {skill_name} cho {title}.",
        ),
        (
            "nice_to_have_skills",
            "JD-NICE",
            "jd_nice_to_have",
            f"JD ưu tiên có thêm {skill_name}.",
        ),
        (
            "company_tech_stack",
            "COMP-STACK",
            "company_tech_stack",
            f"{skill_name} thuộc Tech Stack của {company}.",
        ),
    )
    for key, aid, stype, proof in checks:
        if _skill_in_list(skill_name, job.get(key)):
            anc = inv.get(aid)
            return from_anchor(anc, proof) if anc else (stype, aid, None, proof, None, False)
    comp_anchors = inv.by_side("company")
    hit = find_anchor_mentioning(comp_anchors, skill_name) or next(iter(comp_anchors), None)
    if hit is not None:
        return from_anchor(hit)
    fallback_msg = f"Yêu cầu kỹ thuật của {title}."
    return "jd_description", "JD: Mô tả công việc", None, fallback_msg, None, False


def resolve_cited_side(
    inv: EvidenceInventory,
    side: Literal["candidate", "company"],
    raw_id: str,
    raw_label: str,
    raw_type: str,
    raw_proof: str,
    fallback_fn: Callable[[], ResolvedSide],
) -> ResolvedSide:
    clean_id = "" if raw_id.upper() == "NONE" else raw_id
    if not clean_id and not raw_label:
        return fallback_fn()
    res = resolve_and_verify_anchor(
        inv,
        cited_anchor_id=clean_id or None,
        cited_label=raw_label or None,
        cited_excerpt=raw_proof,
        expected_side=side,
    )
    if res.verified and res.anchor is not None:
        return from_anchor(res.anchor, normalize_text(raw_proof))
    proof = normalize_text(raw_proof) or "Nguồn trích dẫn chưa được xác thực."
    return raw_type, (raw_label or clean_id), None, proof, None, False


def normalize_tag(tag: str, inv: EvidenceInventory) -> str | None:
    if not (clean := normalize_text(tag).strip("[]()")):
        return None
    if (by_id := inv.get(clean)) is not None:
        return by_id.source_label
    res = resolve_and_verify_anchor(inv, cited_label=clean)
    return res.anchor.source_label if res.verified and res.anchor is not None else None


def normalize_cite(
    raw_cite: str, side: Literal["candidate", "company"], inv: EvidenceInventory
) -> str:
    if (tag := normalize_tag(raw_cite, inv)) is not None:
        return tag
    res = resolve_and_verify_anchor(
        inv, cited_label=raw_cite, cited_excerpt=raw_cite, expected_side=side
    )
    if res.verified and res.anchor is not None:
        return res.anchor.source_label
    if (first := next(iter(inv.by_side(side)), None)) is not None:
        return first.source_label
    return MISSING_CANDIDATE_LABEL if side == "candidate" else "JD: Yêu cầu tuyển dụng"
