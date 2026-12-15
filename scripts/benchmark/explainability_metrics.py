"""Quantitative Explainability & Faithfulness metrics for Phase 7.7 benchmark audit.

Measures three deterministic quality signals across Top-K recommendations:
1. citation_coverage_rate: 2-way source attribution coverage over 3 pillars + skills.
2. evidence_faithfulness_rate: deterministic verification against EvidenceInventory.
3. specificity_pass_rate: anti-vagueness pass rate via audit_claim_specificity.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.services.explainability import (
    EvidenceInventory,
    audit_claim_specificity,
    build_evidence_inventory,
    resolve_and_verify_anchor,
)

PILLAR_NAMES: tuple[str, ...] = ("skills", "experience", "projects")
EXPLAINABILITY_BRANCHES: tuple[str, ...] = ("dense", "hybrid", "full")
EXPLAINABILITY_METRIC_KEYS: tuple[str, ...] = (
    "citation_coverage_rate",
    "evidence_faithfulness_rate",
    "specificity_pass_rate",
)
_FAITHFULNESS_MIN_OVERLAP = 0.50


def _to_dict(obj: Any) -> dict[str, Any]:
    if isinstance(obj, Mapping):
        return dict(obj)
    if hasattr(obj, "model_dump"):
        dumped = obj.model_dump()
        return dumped if isinstance(dumped, dict) else {}
    return {}


def _clean(value: Any) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def _str_list(value: Any) -> list[str]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        return []
    return [c for raw in value if (c := _clean(raw))]


def _dedup_skills(
    match: Mapping[str, Any], assessments: list[dict[str, Any]]
) -> list[tuple[str, str]]:
    seen: set[str] = set()
    slots: list[tuple[str, str]] = []
    for key, status in (("matched_skills", "matched"), ("missing_skills", "missing")):
        for skill in _str_list(match.get(key)):
            if (norm := skill.lower()) not in seen:
                seen.add(norm)
                slots.append((skill, status))
    if not slots:
        for item in assessments:
            name = _clean(item.get("skill_name"))
            if name and (norm := name.lower()) not in seen:
                seen.add(norm)
                slots.append((name, "missing" if item.get("status") == "missing" else "matched"))
    return slots


def _skill_covered(item: dict[str, Any] | None, status: str) -> bool:
    if not item or not (
        _clean(item.get("company_source_label")) and _clean(item.get("company_requirement_proof"))
    ):
        return False
    if status == "matched":
        return bool(
            item.get("candidate_source_type", "none") != "none"
            and _clean(item.get("candidate_source_label"))
            and _clean(item.get("candidate_proof"))
        )
    return bool(_clean(item.get("candidate_proof")) or _clean(item.get("candidate_source_label")))


def _verified(
    inv: EvidenceInventory, label: str = "", url: str = "", excerpt: str = "", side: Any = None
) -> bool:
    return resolve_and_verify_anchor(
        inv, cited_label=label or None, cited_url=url or None,
        cited_excerpt=excerpt, expected_side=side, min_overlap=_FAITHFULNESS_MIN_OVERLAP,
    ).verified


def citation_coverage_rate(matches: Sequence[Any], k: int = 5) -> float:
    """Compute fraction of 3 pillars + matched/missing skills with valid 2-way citations."""
    top_k = [_to_dict(m) for m in matches[:k]]
    if not top_k:
        return 0.0
    covered = total = 0
    for match in top_k:
        details = _to_dict(match.get("explanation_details"))
        pillars = _to_dict(details.get("pillar_explanations"))
        for name in PILLAR_NAMES:
            total += 1
            p = _to_dict(pillars.get(name))
            if _clean(p.get("positive_factors")) and _str_list(p.get("source_tags")):
                covered += 1
        assessments = [_to_dict(a) for a in (details.get("skill_assessments") or [])]
        by_name = {n.lower(): a for a in assessments if (n := _clean(a.get("skill_name")))}
        for skill, status in _dedup_skills(match, assessments):
            total += 1
            if _skill_covered(by_name.get(skill.lower()), status):
                covered += 1
    return round(covered / total, 4) if total > 0 else 0.0


def evidence_faithfulness_rate(
    matches: Sequence[Any],
    candidate_profile: Mapping[str, Any] | None = None,
    k: int = 5,
) -> float:
    """Compute fraction of emitted source citations verified against EvidenceInventory."""
    top_k = [_to_dict(m) for m in matches[:k]]
    if not top_k:
        return 0.0
    verified = total = 0
    for match in top_k:
        inv = build_evidence_inventory(candidate_profile, match, match.get("web_evidence"))
        details = _to_dict(match.get("explanation_details"))
        pillars = _to_dict(details.get("pillar_explanations"))
        for name in PILLAR_NAMES:
            p = _to_dict(pillars.get(name))
            excerpt = _clean(p.get("positive_factors"))
            for tag in _str_list(p.get("source_tags")):
                total += 1
                verified += int(_verified(inv, label=tag, excerpt=excerpt))

        for raw in details.get("skill_assessments") or []:
            item = _to_dict(raw)
            c_lbl, c_url = _clean(item.get("company_source_label")), _clean(
                item.get("company_source_url")
            )
            if c_lbl or c_url:
                total += 1
                c_proof = _clean(item.get("company_requirement_proof"))
                verified += int(_verified(inv, c_lbl, c_url, c_proof, "company"))
            u_lbl = _clean(item.get("candidate_source_label"))
            u_type = _clean(item.get("candidate_source_type")) or "none"
            if item.get("status") == "matched" or (u_type != "none" and u_lbl):
                total += 1
                u_url, u_proof = _clean(item.get("candidate_source_url")), _clean(
                    item.get("candidate_proof")
                )
                verified += int(_verified(inv, u_lbl, u_url, u_proof, "candidate"))

        for raw in details.get("key_claims") or []:
            claim = _to_dict(raw)
            text = _clean(claim.get("claim"))
            for key, side in (("candidate_cite", "candidate"), ("company_cite", "company")):
                if cite := _clean(claim.get(key)):
                    total += 1
                    verified += int(_verified(inv, label=cite, excerpt=text, side=side))
    return round(verified / total, 4) if total > 0 else 0.0


def specificity_pass_rate(
    matches: Sequence[Any],
    candidate_profile: Mapping[str, Any] | None = None,
    k: int = 5,
) -> float:
    """Compute fraction of explanatory claims passing audit_claim_specificity."""
    top_k = [_to_dict(m) for m in matches[:k]]
    if not top_k:
        return 0.0
    passed = total = 0
    for match in top_k:
        inv = build_evidence_inventory(candidate_profile, match, match.get("web_evidence"))
        known_terms = set(inv.known_tech_terms) | {
            s.lower()
            for key in ("matched_skills", "missing_skills")
            for s in _str_list(match.get(key))
        }
        details = _to_dict(match.get("explanation_details"))
        pillars = _to_dict(details.get("pillar_explanations"))
        claims = [
            t
            for p_name in PILLAR_NAMES
            for field in ("positive_factors", "limiting_factors")
            if (t := _clean(_to_dict(pillars.get(p_name)).get(field)))
        ]
        claims += [
            t for r in details.get("skill_assessments") or []
            if (t := _clean(_to_dict(r).get("fit_rationale")))
        ]
        claims += [
            t for r in details.get("key_claims") or [] if (t := _clean(_to_dict(r).get("claim")))
        ]
        if not claims and (reasoning := _clean(match.get("reasoning"))):
            claims.append(reasoning)
        for claim in claims:
            total += 1
            if audit_claim_specificity(
                claim, known_terms, known_entities=inv.entity_names
            ).is_specific:
                passed += 1
    return round(passed / total, 4) if total > 0 else 0.0


def evaluate_explainability_at_k(
    matches: Sequence[Any],
    candidate_profile: Mapping[str, Any] | None = None,
    k: int = 5,
) -> dict[str, float]:
    """Compute all three Phase 7.7 Explainability Audit metrics over Top-K matches."""
    return {
        "citation_coverage_rate": citation_coverage_rate(matches, k=k),
        "evidence_faithfulness_rate": evidence_faithfulness_rate(
            matches, candidate_profile=candidate_profile, k=k
        ),
        "specificity_pass_rate": specificity_pass_rate(
            matches, candidate_profile=candidate_profile, k=k
        ),
    }


def aggregate_explainability_metrics(completed: Sequence[Mapping[str, Any]]) -> dict[str, float]:
    """Compute branch averages and Full-vs-Dense deltas for Explainability Audit metrics."""
    def _mean(key: str) -> float:
        vals = [float(r.get(key, 0.0)) for r in completed]
        return round(sum(vals) / len(vals), 4) if vals else 0.0

    result: dict[str, float] = {
        f"{b}_{m}": _mean(f"{b}_{m}")
        for b in EXPLAINABILITY_BRANCHES
        for m in EXPLAINABILITY_METRIC_KEYS
    }
    for m, d_key in (
        ("citation_coverage_rate", "citation_coverage_delta"),
        ("evidence_faithfulness_rate", "evidence_faithfulness_delta"),
        ("specificity_pass_rate", "specificity_pass_delta"),
    ):
        result[d_key] = round(result[f"full_{m}"] - result[f"dense_{m}"], 4)
    return result


def build_explainability_audit_markdown(
    summary: Mapping[str, Any], records: Sequence[Mapping[str, Any]]
) -> list[str]:
    """Render Markdown section for Explainability & Faithfulness Audit."""
    def _pct(val: Any) -> str:
        return f"{float(val or 0.0) * 100:.1f}%"

    def _delta(val: Any) -> str:
        return f"{float(val or 0.0) * 100:+.1f}pp"

    rows = (
        ("Citation Coverage %", "citation_coverage_rate", "citation_coverage_delta"),
        ("Evidence Faithfulness %", "evidence_faithfulness_rate", "evidence_faithfulness_delta"),
        ("Specificity / Zero-Vague %", "specificity_pass_rate", "specificity_pass_delta"),
    )
    lines = [
        "## 4. Kiểm định Chất lượng Giải thích & Truy vết Nguồn (Explainability Audit)",
        "",
        "| Chỉ số (Top-5) | Dense Baseline | Hybrid Baseline | JobRadar Full | Delta |",
        "| :--- | :---: | :---: | :---: | :---: |",
    ]
    for label, key, d_key in rows:
        lines.append(
            f"| **{label}** | {_pct(summary.get(f'dense_{key}'))} "
            f"| {_pct(summary.get(f'hybrid_{key}'))} "
            f"| **{_pct(summary.get(f'full_{key}'))}** | {_delta(summary.get(d_key))} |"
        )
    lines += [
        "",
        "### Chi tiết Explainability từng hồ sơ CV (JobRadar Full vs Dense)",
        "",
        "| CV ID | Ngành | Full Citation | Full Faithfulness | Full Specificity | Dense Spec. |",
        "| :--- | :--- | :---: | :---: | :---: | :---: |",
    ]
    for r in records:
        if r.get("status") != "completed":
            lines.append(f"| {r['cv_id']} | {r['domain']} | — | — | — | — |")
            continue
        lines.append(
            f"| {r['cv_id']} | {r['domain']} | {_pct(r.get('full_citation_coverage_rate'))} "
            f"| {_pct(r.get('full_evidence_faithfulness_rate'))} "
            f"| {_pct(r.get('full_specificity_pass_rate'))} "
            f"| {_pct(r.get('dense_specificity_pass_rate'))} |"
        )
    lines.append("")
    return lines
