"""Deterministic evidence inventory and specificity/citation verification for Phase 7."""

from app.services.explainability.evidence_inventory import (
    EvidenceAnchor,
    EvidenceInventory,
    EvidenceSource,
    build_candidate_anchors,
    build_company_anchors,
    build_evidence_inventory,
    extract_keyword_tokens,
    format_inventory_for_prompt,
)
from app.services.explainability.specificity_verifier import (
    ANCHOR_REMAP_MIN_OVERLAP,
    AnchorResolution,
    RationaleEnrichment,
    SpecificityAuditResult,
    audit_claim_specificity,
    enrich_vague_rationale,
    resolve_and_verify_anchor,
)

__all__ = [
    "ANCHOR_REMAP_MIN_OVERLAP",
    "AnchorResolution",
    "EvidenceAnchor",
    "EvidenceInventory",
    "EvidenceSource",
    "RationaleEnrichment",
    "SpecificityAuditResult",
    "audit_claim_specificity",
    "build_candidate_anchors",
    "build_company_anchors",
    "build_evidence_inventory",
    "enrich_vague_rationale",
    "extract_keyword_tokens",
    "format_inventory_for_prompt",
    "resolve_and_verify_anchor",
]
