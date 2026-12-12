"""Unit tests for the Phase 7.1 Evidence Inventory and Specificity/Citation Verifier."""

from __future__ import annotations

import unicodedata
from pathlib import Path
from typing import Any

import pytest

from app.services.explainability import (
    audit_claim_specificity,
    build_evidence_inventory,
    enrich_vague_rationale,
    extract_keyword_tokens,
    format_inventory_for_prompt,
    resolve_and_verify_anchor,
)
from app.services.explainability.evidence_inventory import EvidenceInventory

PACKAGE_DIR = Path(__file__).resolve().parents[1] / "app" / "services" / "explainability"
GH_URL = "https://github.com/devuser/FoodieNow"
EXPECTED_IDS = [
    "CV-SUM", "CV-EXP-1", "CV-EXP-2", "GH-REPO-1", "GH-REPO-2", "PF-1", "LI-1",
    "JD-REQ", "JD-NICE", "JD-DESC", "COMP-STACK", "WEB-1", "WEB-2",
]  # fmt: skip


@pytest.fixture
def profile() -> dict[str, Any]:
    return {
        "headline": "Fresher Android Developer",
        "profile_summary": "Sinh viên năm cuối xây dựng ứng dụng Android bằng Kotlin.",
        "skills": [{"name": "Kotlin"}, {"name": "Spring Boot"}],
        "experiences": [
            {
                "title": "Đồ án Quản lý kho",
                "organization": "Đại học X",
                "description": "Xây dựng REST API quản lý tồn kho với phân trang.",
                "technologies": ["Spring Boot", "MySQL"],
            },
            {"title": "Thực tập Android", "description": "Viết màn hình bằng Jetpack Compose."},
            {"title": "", "description": ""},
        ],
        "external_links": {"github": "https://github.com/devuser", "portfolio": "https://me.dev"},
        "enrichment_summary": {
            "github_username": "devuser",
            "github_top_languages": ["Kotlin", "Python"],
            "github_highlights": [
                "FoodieNow (Kotlin, 12★): Food delivery app with MVVM, Room and Hilt",
                "weather-cli (Python, 3★)",
            ],
            "portfolio_summary": "Portfolio cá nhân giới thiệu các dự án mobile.",
            "linkedin_verified": True,
        },
    }


@pytest.fixture
def job() -> dict[str, Any]:
    return {
        "company_name": "Acme",
        "company_website": "https://acme.io",
        "company_tech_stack": ["Kotlin", "PostgreSQL"],
        "job_title": "Android Intern",
        "required_skills": ["Kotlin", "Jetpack Compose"],
        "nice_to_have_skills": ["Hilt"],
        "job_description": "Phát triển ứng dụng Android cho khách hàng.",
        "source_url": "https://acme.io/jobs/1",
    }


@pytest.fixture
def web() -> list[Any]:
    return [
        {"title": "Acme engineering blog", "url": "https://acme.io/blog", "snippet": "Kotlin"},
        {"title": "Acme funding", "url": "https://news.io/acme", "snippet": "Series A"},
        "not-a-dict",
        {},
    ]


@pytest.fixture
def inventory(profile: dict[str, Any], job: dict[str, Any], web: list[Any]) -> EvidenceInventory:
    return build_evidence_inventory(profile, job, web)


def test_anchor_ids_sides_and_fields(inventory: EvidenceInventory) -> None:
    assert [a.anchor_id for a in inventory.anchors] == EXPECTED_IDS
    assert {a.side for a in inventory.by_side("candidate")} == {"candidate"}
    assert len(inventory.by_side("company")) == 6
    gh = inventory.get("GH-REPO-1")
    assert gh is not None
    actual = (gh.source_type, gh.source_label, gh.source_url)
    assert actual == ("github", "GitHub: FoodieNow", GH_URL)
    assert {"kotlin", "room", "hilt"} <= gh.tokens
    types = {a.anchor_id: a.source_type for a in inventory.anchors}
    assert types["JD-REQ"] == "jd_required" and types["JD-NICE"] == "jd_nice_to_have"
    assert types["JD-DESC"] == "jd_description" and types["COMP-STACK"] == "company_tech_stack"
    assert types["WEB-1"] == "web_evidence" and types["LI-1"] == "linkedin_pdf"
    assert inventory.get("CV-EXP-1").source_label == "CV: Đồ án Quản lý kho @ Đại học X"  # type: ignore[union-attr]
    assert inventory.get("COMP-STACK").source_label == "Tech Stack: Acme"  # type: ignore[union-attr]


def test_structured_github_repos_take_precedence(profile: dict[str, Any]) -> None:
    profile["enrichment_summary"]["github_repos"] = [
        {"name": "Cookify", "html_url": "https://github.com/devuser/Cookify", "language": "Kotlin",
         "stars": 5, "topics": ["compose"], "description": "Recipe app"},
    ]  # fmt: skip
    inv = build_evidence_inventory(profile, None)
    repos = [a for a in inv.anchors if a.anchor_id.startswith("GH-REPO-")]
    assert [a.source_label for a in repos] == ["GitHub: Cookify"]
    assert repos[0].source_url == "https://github.com/devuser/Cookify"
    assert "topics: compose" in repos[0].excerpt


@pytest.mark.parametrize(
    ("candidate", "job_ctx"),
    [(None, None), ({}, {}), ({"experiences": "bad", "skills": 5}, {"required_skills": 7})],
)
def test_malformed_inputs_never_raise(candidate: Any, job_ctx: Any) -> None:
    inv = build_evidence_inventory(candidate, job_ctx, "bad")  # type: ignore[arg-type]
    assert isinstance(inv, EvidenceInventory)
    if inv.is_empty:
        assert format_inventory_for_prompt(inv) == "(no evidence available)"


def test_prompt_table_format(inventory: EvidenceInventory, profile: dict[str, Any]) -> None:
    text = format_inventory_for_prompt(inventory)
    assert "[CANDIDATE EVIDENCE]" in text and "[COMPANY/JD EVIDENCE]" in text
    lines = text.splitlines()
    for anchor_id in EXPECTED_IDS:
        assert sum(line.startswith(f"{anchor_id} | ") for line in lines) == 1
    assert text == format_inventory_for_prompt(inventory)

    profile["experiences"][0]["description"] = "Pipe | char " + "x" * 400
    long_inv = build_evidence_inventory(profile, None)
    row = next(r for r in format_inventory_for_prompt(long_inv, max_excerpt_chars=50).splitlines()
               if r.startswith("CV-EXP-1"))  # fmt: skip
    assert len(row.split(" | ")) == 4 and len(row.split(" | ")[3]) <= 51
    assert format_inventory_for_prompt(build_evidence_inventory(None, {"required_skills": ["Go"]}))


def test_lookup_helpers_and_vocabulary(inventory: EvidenceInventory) -> None:
    assert inventory.get("[gh-repo-1]") is inventory.get("GH-REPO-1")
    assert inventory.get("NOPE") is None and inventory.get(None) is None
    assert inventory.find_by_url(GH_URL + "/") is inventory.get("GH-REPO-1")
    assert inventory.find_by_label("  github:  foodienow ") is inventory.get("GH-REPO-1")
    assert {"kotlin", "spring boot", "jetpack compose"} <= inventory.known_tech_terms
    assert "FoodieNow" in inventory.entity_names and len(inventory) == len(EXPECTED_IDS)
    assert extract_keyword_tokens("The C and R with 2024 Kotlin") == {"c", "r", "kotlin"}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Ứng viên rất phù hợp với vị trí này.", False),
        ("Rất tốt", False),
        ("Strong fit for the role overall.", False),
        ("Ứng viên rất tốt khi dùng Kotlin Coroutines xử lý bất đồng bộ", True),
        ("Giảm 40% thời gian truy vấn nhờ thêm index", True),
        ("Dự án FoodieNow rất ấn tượng", True),
        ("Ứng viên đã tham gia nhiều hoạt động ngoại khóa của trường", True),
    ],
)
def test_specificity_audit(text: str, expected: bool) -> None:
    assert audit_claim_specificity(text, set()).is_specific is expected


def test_specificity_audit_details() -> None:
    vague = audit_claim_specificity("Ứng viên rất phù hợp với vị trí này.", set())
    assert "rất phù hợp" in vague.vague_phrases and vague.reason == "VAGUE_FILLER_NO_EVIDENCE"
    short = audit_claim_specificity("Rất tốt", set())
    assert short.is_too_short and not short.is_specific and short.reason == "TOO_SHORT_NO_EVIDENCE"
    assert audit_claim_specificity("  ", set()).reason == "EMPTY"
    nfd = unicodedata.normalize("NFD", "Ứng viên rất phù hợp với vị trí này.")
    assert "rất phù hợp" in audit_claim_specificity(nfd, set()).vague_phrases
    assert audit_claim_specificity("Rất ấn tượng với Zig", {"zig"}).tech_terms_found == ("zig",)
    named = audit_claim_specificity(
        "Nhận xét rất tốt về Warehouse", set(), known_entities=["Warehouse"]
    )
    assert named.has_entity_reference and named.is_specific


def test_resolve_exact_matches(inventory: EvidenceInventory) -> None:
    by_id = resolve_and_verify_anchor(inventory, cited_anchor_id="gh-repo-1")
    assert by_id.verified and by_id.method == "exact_id" and by_id.overlap == 1.0
    by_url = resolve_and_verify_anchor(inventory, cited_url=GH_URL, cited_label="Wrong label")
    assert by_url.method == "exact_url" and by_url.remapped
    assert by_url.source_label == "GitHub: FoodieNow"
    by_label = resolve_and_verify_anchor(inventory, cited_label="GitHub: FoodieNow")
    assert by_label.method == "exact_label" and not by_label.remapped


def test_resolve_keyword_remap_and_rejection(inventory: EvidenceInventory) -> None:
    drifted = resolve_and_verify_anchor(
        inventory,
        cited_label="GitHub - FoodieNow repo",
        cited_excerpt="Kotlin MVVM Room Hilt delivery",
    )
    assert drifted.verified and drifted.method == "keyword_remap" and drifted.remapped
    assert drifted.anchor is inventory.get("GH-REPO-1") and drifted.overlap >= 0.70
    assert (drifted.source_label, drifted.source_url) == ("GitHub: FoodieNow", GH_URL)

    fake = resolve_and_verify_anchor(
        inventory, cited_label="GitHub: SuperBank", cited_url="https://github.com/x/SuperBank",
        cited_excerpt="Rust blockchain ledger",
    )  # fmt: skip
    assert not fake.verified and fake.anchor is None and fake.source_url is None
    assert fake.method == "unverified" and fake.source_label == "GitHub: SuperBank"

    one_token = resolve_and_verify_anchor(inventory, cited_excerpt="Hilt")
    assert not one_token.verified


def test_resolve_respects_expected_side(inventory: EvidenceInventory) -> None:
    wrong = resolve_and_verify_anchor(
        inventory, cited_anchor_id="GH-REPO-1", expected_side="company"
    )
    assert wrong.method != "exact_id" and not wrong.verified
    right = resolve_and_verify_anchor(inventory, cited_anchor_id="JD-REQ", expected_side="company")
    assert right.verified and right.method == "exact_id"


def test_enrich_vague_rationale(inventory: EvidenceInventory) -> None:
    terms = inventory.known_tech_terms
    anchor = resolve_and_verify_anchor(inventory, cited_anchor_id="GH-REPO-1")
    result = enrich_vague_rationale("Ứng viên rất phù hợp.", anchor, known_tech_terms=terms)
    assert result.enriched and not result.original_audit.is_specific
    assert "Dẫn chứng (GitHub: FoodieNow)" in result.text and "Room" in result.text
    assert result.final_audit.is_specific

    english = enrich_vague_rationale(
        "Strong fit overall.", anchor, known_tech_terms=terms, language="en"
    )
    assert "Evidence (GitHub: FoodieNow)" in english.text

    specific = "Dùng Kotlin Coroutines để xử lý bất đồng bộ"
    assert enrich_vague_rationale(specific, anchor, known_tech_terms=terms).text == specific

    fake = resolve_and_verify_anchor(inventory, cited_excerpt="Rust blockchain ledger")
    unchanged = enrich_vague_rationale("Rất tốt.", fake, known_tech_terms=terms)
    assert not unchanged.enriched and unchanged.text == "Rất tốt."
    assert not enrich_vague_rationale("Rất tốt.", None, known_tech_terms=terms).enriched

    again = enrich_vague_rationale(result.text, anchor, known_tech_terms=set())
    assert again.text.count("Dẫn chứng") == 1


def test_package_is_network_free_and_within_line_budget() -> None:
    forbidden = ("import httpx", "genai", "gemini_client", "requests")
    for path in PACKAGE_DIR.glob("*.py"):
        source = path.read_text(encoding="utf-8")
        assert len(source.splitlines()) <= 300, path.name
        assert not any(word in source for word in forbidden), path.name
