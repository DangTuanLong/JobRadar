"""Static validation tests for SQL migration 005 (explanation column, RLS InitPlan, FK indexes)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATION_005_PATH = REPO_ROOT / "scripts" / "migrations" / "005_evidence_explainability.sql"

POLICIES = (
    ("Users can view own candidate profiles", "candidate_profiles"),
    ("Users can insert own candidate profiles", "candidate_profiles"),
    ("Users can update own candidate profiles", "candidate_profiles"),
    ("Users can view own analysis jobs", "analysis_jobs"),
    ("Users can insert own analysis jobs", "analysis_jobs"),
    ("Users can view own match results", "match_results"),
)

FK_INDEXES = (
    ("idx_analysis_jobs_profile_id", "analysis_jobs", "profile_id"),
    ("idx_match_results_company_id", "match_results", "company_id"),
    ("idx_match_results_job_posting_id", "match_results", "job_posting_id"),
)


def _strip_sql_comments(sql_text: str) -> str:
    return "\n".join(line.split("--", maxsplit=1)[0] for line in sql_text.splitlines())


@pytest.fixture(scope="module")
def raw_sql_005() -> str:
    assert MIGRATION_005_PATH.is_file(), f"Missing migration file: {MIGRATION_005_PATH}"
    return MIGRATION_005_PATH.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def executable_sql_005(raw_sql_005: str) -> str:
    return _strip_sql_comments(raw_sql_005)


def test_migration_005_line_budget_and_additive_safety(
    raw_sql_005: str, executable_sql_005: str
) -> None:
    assert 30 <= len(raw_sql_005.splitlines()) <= 300
    assert executable_sql_005.count("(") == executable_sql_005.count(")")

    lowered = executable_sql_005.lower()
    assert "drop table" not in lowered
    assert "drop column" not in lowered
    assert re.search(r"^\s*BEGIN\s*;", executable_sql_005, re.IGNORECASE | re.MULTILINE)
    assert re.search(r"^\s*COMMIT\s*;", executable_sql_005, re.IGNORECASE | re.MULTILINE)


def test_explanation_details_column_is_additive_jsonb(executable_sql_005: str) -> None:
    normalized = " ".join(executable_sql_005.lower().split())
    assert "alter table public.match_results add column if not exists explanation_details" in (
        normalized
    )
    assert "explanation_details jsonb not null default '{}'::jsonb" in normalized


@pytest.mark.parametrize(("index_name", "table", "column"), FK_INDEXES)
def test_missing_foreign_key_indexes(
    executable_sql_005: str, index_name: str, table: str, column: str
) -> None:
    pattern = (
        rf"CREATE\s+INDEX\s+IF\s+NOT\s+EXISTS\s+{index_name}\s+"
        rf"ON\s+public\.{table}\s*\(\s*{column}\s*\)"
    )
    assert re.search(pattern, executable_sql_005, re.IGNORECASE), f"Missing index {index_name}"


@pytest.mark.parametrize(("policy_name", "table"), POLICIES)
def test_each_policy_is_dropped_and_recreated_once(
    executable_sql_005: str, policy_name: str, table: str
) -> None:
    drop_pattern = (
        rf'DROP\s+POLICY\s+IF\s+EXISTS\s+"{re.escape(policy_name)}"\s+ON\s+public\.{table}\s*;'
    )
    create_pattern = rf'CREATE\s+POLICY\s+"{re.escape(policy_name)}"'
    assert len(re.findall(drop_pattern, executable_sql_005, re.IGNORECASE)) == 1
    assert len(re.findall(create_pattern, executable_sql_005, re.IGNORECASE)) == 1


def test_rls_policies_use_cached_initplan_auth_uid(executable_sql_005: str) -> None:
    bare_uid_calls = re.findall(r"(?<!select\s)auth\.uid\(\)", executable_sql_005, re.IGNORECASE)
    assert bare_uid_calls == [], f"Found bare uncached auth.uid() calls: {bare_uid_calls}"

    cached_uid_calls = re.findall(
        r"\(\s*SELECT\s+auth\.uid\(\)\s*\)", executable_sql_005, re.IGNORECASE
    )
    assert len(cached_uid_calls) == 7

    for op, expected in (("FOR SELECT", 3), ("FOR INSERT", 2), ("FOR UPDATE", 1)):
        assert len(re.findall(op, executable_sql_005, re.IGNORECASE)) == expected, op
    assert len(re.findall(r"TO\s+authenticated", executable_sql_005, re.IGNORECASE)) == 6


def test_rls_remains_enabled_on_touched_tables(executable_sql_005: str) -> None:
    for table in ("candidate_profiles", "analysis_jobs", "match_results"):
        assert re.search(
            rf"ALTER\s+TABLE\s+public\.{table}\s+ENABLE\s+ROW\s+LEVEL\s+SECURITY\s*;",
            executable_sql_005,
            re.IGNORECASE,
        )
