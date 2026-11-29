"""Static validation tests for SQL migration 004 (Mock Interview Schema, Indexes & RLS)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATION_004_PATH = REPO_ROOT / "scripts" / "migrations" / "004_mock_interview.sql"


def _strip_sql_comments(sql_text: str) -> str:
    return "\n".join(line.split("--", maxsplit=1)[0] for line in sql_text.splitlines())


@pytest.fixture(scope="module")
def raw_sql_004() -> str:
    assert MIGRATION_004_PATH.is_file(), f"Missing migration file: {MIGRATION_004_PATH}"
    return MIGRATION_004_PATH.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def executable_sql_004(raw_sql_004: str) -> str:
    return _strip_sql_comments(raw_sql_004)


def test_migration_004_line_budget_and_additive_safety(
    raw_sql_004: str, executable_sql_004: str
) -> None:
    lines = raw_sql_004.splitlines()
    assert 40 <= len(lines) <= 300
    assert executable_sql_004.count("(") == executable_sql_004.count(")")

    lowered = executable_sql_004.lower()
    assert "drop table" not in lowered
    assert "drop column" not in lowered


def test_tables_columns_and_check_constraints(executable_sql_004: str) -> None:
    assert re.search(
        r"CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+public\.interview_sessions\b",
        executable_sql_004,
        re.IGNORECASE,
    )
    assert re.search(
        r"CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+public\.interview_turns\b",
        executable_sql_004,
        re.IGNORECASE,
    )

    lowered = " ".join(executable_sql_004.lower().split())
    for fragment in (
        "user_id uuid not null references auth.users(id) on delete cascade",
        "profile_id uuid not null references public.candidate_profiles(id) on delete cascade",
        "match_id uuid references public.match_results(id) on delete set null",
        "job_posting_id uuid references public.job_postings(id) on delete set null",
        "check (status in ('in_progress', 'completed', 'abandoned'))",
        "check (total_turns between 3 and 10)",
        "check (overall_score between 0 and 100)",
        "session_id uuid not null references public.interview_sessions(id) on delete cascade",
        "check (role in ('interviewer', 'candidate'))",
        "execute function public.set_updated_at()",
    ):
        assert fragment in lowered, f"Missing expected SQL fragment: {fragment}"


def test_foreign_key_indexes_and_initplan_rls_policies(executable_sql_004: str) -> None:
    for idx_pattern in (
        r"\(\s*user_id\s*,\s*created_at\s+DESC\s*\)",
        r"\(\s*profile_id\s*\)",
        r"\(\s*match_id\s*\)",
        r"\(\s*job_posting_id\s*\)",
        r"\(\s*session_id\s*,\s*turn_number\s+ASC\s*\)",
    ):
        assert re.search(
            rf"CREATE\s+INDEX\s+IF\s+NOT\s+EXISTS\s+\w+\s+ON\s+public\.\w+\s*{idx_pattern}",
            executable_sql_004,
            re.IGNORECASE,
        ), f"Missing index matching {idx_pattern}"

    assert re.search(
        r"ALTER\s+TABLE\s+public\.interview_sessions\s+ENABLE\s+ROW\s+LEVEL\s+SECURITY\s*;",
        executable_sql_004,
        re.IGNORECASE,
    )
    assert re.search(
        r"ALTER\s+TABLE\s+public\.interview_turns\s+ENABLE\s+ROW\s+LEVEL\s+SECURITY\s*;",
        executable_sql_004,
        re.IGNORECASE,
    )

    # Every auth.uid() reference MUST be wrapped in (SELECT auth.uid()) for InitPlan caching.
    bare_uid_calls = re.findall(r"(?<!select\s)auth\.uid\(\)", executable_sql_004, re.IGNORECASE)
    assert bare_uid_calls == [], f"Found bare uncached auth.uid() calls: {bare_uid_calls}"

    cached_uid_calls = re.findall(
        r"\(\s*SELECT\s+auth\.uid\(\)\s*\)", executable_sql_004, re.IGNORECASE
    )
    assert len(cached_uid_calls) >= 6

    for op in ("FOR SELECT", "FOR INSERT", "FOR UPDATE"):
        assert len(re.findall(op, executable_sql_004, re.IGNORECASE)) == 2
