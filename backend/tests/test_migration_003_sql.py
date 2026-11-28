"""Static validation tests for SQL migration 003 (Hybrid Search RRF & JD Lifecycle)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = REPO_ROOT / "scripts" / "migrations"
MIGRATION_002_PATH = MIGRATIONS_DIR / "002_rpc_match_jobs.sql"
MIGRATION_003_PATH = MIGRATIONS_DIR / "003_hybrid_search_and_jd_lifecycle.sql"


def _strip_sql_line_comments(sql_text: str) -> str:
    """Remove single-line SQL comments (--) while preserving executable statements."""
    return "\n".join(
        line.split("--", maxsplit=1)[0] for line in sql_text.splitlines()
    )


def _extract_returns_table_columns(sql_text: str, fn_name: str) -> list[tuple[str, str]]:
    """Extract (column_name, column_type) pairs from a RETURNS TABLE (...) declaration."""
    pattern = re.compile(
        rf"CREATE\s+OR\s+REPLACE\s+FUNCTION\s+public\.{re.escape(fn_name)}\s*\(.*?\)"
        r"\s*RETURNS\s+TABLE\s*\((.*?)\)",
        re.IGNORECASE | re.DOTALL,
    )
    match = pattern.search(sql_text)
    assert match is not None, f"Could not find RETURNS TABLE definition for {fn_name}"
    cols: list[tuple[str, str]] = []
    for raw_item in match.group(1).split(","):
        cleaned = " ".join(raw_item.strip().split())
        if not cleaned:
            continue
        col_name, col_type = cleaned.split(" ", maxsplit=1)
        cols.append((col_name.lower(), col_type.lower()))
    return cols


@pytest.fixture(scope="module")
def raw_sql_003() -> str:
    assert MIGRATION_003_PATH.exists(), f"Missing migration file: {MIGRATION_003_PATH}"
    return MIGRATION_003_PATH.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def executable_sql_003(raw_sql_003: str) -> str:
    return _strip_sql_line_comments(raw_sql_003)


def test_migration_003_line_budget_and_structural_syntax(
    raw_sql_003: str, executable_sql_003: str
) -> None:
    lines = raw_sql_003.splitlines()
    assert 50 <= len(lines) <= 300, f"Expected <= 300 lines, found {len(lines)}"

    # Dollar-quoted blocks ($$) must be balanced in pairs
    dollar_quotes = executable_sql_003.count("$$")
    assert dollar_quotes >= 8 and dollar_quotes % 2 == 0

    # Parentheses must be balanced across executable SQL
    assert executable_sql_003.count("(") == executable_sql_003.count(")")

    # Must not use 'english' FTS dictionary anywhere in executable SQL
    assert "'english'" not in executable_sql_003.lower()

    # Additive-only migration: never drop tables/columns or overwrite v1 RPC
    lowered = executable_sql_003.lower()
    assert "drop table" not in lowered
    assert "drop column" not in lowered
    assert "function public.match_job_postings(" not in lowered


def test_extensions_and_immutable_fts_wrappers(executable_sql_003: str) -> None:
    assert re.search(
        r"CREATE\s+EXTENSION\s+IF\s+NOT\s+EXISTS\s+unaccent\s*;",
        executable_sql_003,
        re.IGNORECASE,
    )
    assert re.search(
        r"CREATE\s+EXTENSION\s+IF\s+NOT\s+EXISTS\s+pg_trgm\s*;",
        executable_sql_003,
        re.IGNORECASE,
    )

    unaccent_fn = re.search(
        r"CREATE\s+OR\s+REPLACE\s+FUNCTION\s+public\.immutable_unaccent\s*"
        r"\(\s*input_text\s+text\s*\)\s*RETURNS\s+text\b(.*?)\$\$.*?\$\$\s*;",
        executable_sql_003,
        re.IGNORECASE | re.DOTALL,
    )
    assert unaccent_fn is not None
    unaccent_header = unaccent_fn.group(1).lower()
    assert "language sql" in unaccent_header
    assert "immutable" in unaccent_header
    assert "parallel safe" in unaccent_header
    assert "set search_path = public, extensions" in unaccent_header

    fts_fn = re.search(
        r"CREATE\s+OR\s+REPLACE\s+FUNCTION\s+public\.build_job_fts_document\s*\("
        r"\s*p_title\s+text\s*,\s*p_required_skills\s+text\[\]\s*,"
        r"\s*p_nice_skills\s+text\[\]\s*,\s*p_description\s+text\s*\)"
        r"\s*RETURNS\s+tsvector\b(.*?)\$\$(.*?)\$\$\s*;",
        executable_sql_003,
        re.IGNORECASE | re.DOTALL,
    )
    assert fts_fn is not None
    fts_header, fts_body = fts_fn.group(1).lower(), fts_fn.group(2)
    assert "language sql" in fts_header
    assert "immutable" in fts_header
    assert "parallel safe" in fts_header
    assert "set search_path = public, extensions" in fts_header
    assert "'simple'" in fts_body.lower()
    assert "immutable_unaccent" in fts_body.lower()
    for weight_label in ("'A'", "'B'", "'C'"):
        assert weight_label in fts_body


def test_idempotent_columns_triggers_and_indexes(executable_sql_003: str) -> None:
    # Companies column + Round-Robin index
    assert re.search(
        r"ADD\s+COLUMN\s+IF\s+NOT\s+EXISTS\s+last_crawled_at\s+TIMESTAMPTZ",
        executable_sql_003,
        re.IGNORECASE,
    )
    assert re.search(
        r"CREATE\s+INDEX\s+IF\s+NOT\s+EXISTS\s+idx_companies_last_crawled\s+"
        r"ON\s+public\.companies\s*\(\s*last_crawled_at\s+ASC\s+NULLS\s+FIRST\s*\)",
        executable_sql_003,
        re.IGNORECASE,
    )

    # Job postings lifecycle columns + generated stored FTS column
    for col_name in ("content_hash", "last_seen_at", "expires_at", "updated_at", "fts_document"):
        assert re.search(
            rf"ADD\s+COLUMN\s+IF\s+NOT\s+EXISTS\s+{col_name}\b",
            executable_sql_003,
            re.IGNORECASE,
        ), f"Missing idempotent ADD COLUMN IF NOT EXISTS for {col_name}"

    assert re.search(
        r"fts_document\s+TSVECTOR\s+GENERATED\s+ALWAYS\s+AS\s*\(\s*"
        r"public\.build_job_fts_document\s*\(\s*title\s*,\s*required_skills\s*,"
        r"\s*nice_to_have_skills\s*,\s*description\s*\)\s*\)\s+STORED",
        executable_sql_003,
        re.IGNORECASE | re.DOTALL,
    )

    # Idempotent updated_at trigger on job_postings
    assert re.search(
        r"DROP\s+TRIGGER\s+IF\s+EXISTS\s+trg_job_postings_updated_at"
        r"\s+ON\s+public\.job_postings\s*;",
        executable_sql_003,
        re.IGNORECASE,
    )
    assert re.search(
        r"CREATE\s+TRIGGER\s+trg_job_postings_updated_at\b.*?"
        r"EXECUTE\s+FUNCTION\s+public\.set_updated_at\(\)",
        executable_sql_003,
        re.IGNORECASE | re.DOTALL,
    )

    # Required GIN + Trigram + Lifecycle B-Tree indexes
    for index_expr in (
        r"USING\s+gin\s*\(\s*fts_document\s*\)",
        r"USING\s+gin\s*\(\s*title\s+gin_trgm_ops\s*\)",
        r"\(\s*is_active\s*,\s*expires_at\s*\)",
    ):
        assert re.search(
            rf"CREATE\s+INDEX\s+IF\s+NOT\s+EXISTS\s+\w+\s+ON\s+public\.job_postings\s*{index_expr}",
            executable_sql_003,
            re.IGNORECASE,
        )


def test_match_job_postings_hybrid_contract_rrf_and_grants(executable_sql_003: str) -> None:
    sql_002 = _strip_sql_line_comments(MIGRATION_002_PATH.read_text(encoding="utf-8"))
    v1_cols = _extract_returns_table_columns(sql_002, "match_job_postings")
    hybrid_cols = _extract_returns_table_columns(executable_sql_003, "match_job_postings_hybrid")

    # First 15 metadata columns + similarity must match v1 match_job_postings identically
    assert hybrid_cols[:16] == v1_cols
    assert hybrid_cols[16:] == [("fts_rank", "float"), ("rrf_score", "float")]

    fn_match = re.search(
        r"CREATE\s+OR\s+REPLACE\s+FUNCTION\s+public\.match_job_postings_hybrid\s*\((.*?)\)"
        r"\s*RETURNS\s+TABLE\s*\(.*?\)(.*?)\$\$(.*?)\$\$\s*;",
        executable_sql_003,
        re.IGNORECASE | re.DOTALL,
    )
    assert fn_match is not None
    params_block, header_block, body_block = (
        " ".join(fn_match.group(1).lower().split()),
        fn_match.group(2).lower(),
        fn_match.group(3).lower(),
    )

    for expected_param in (
        "query_embedding vector(768)",
        "query_text text default ''",
        "match_threshold float default 0.35",
        "match_count int default 15",
        "filter_level text default null",
        "rrf_k int default 60",
        "weight_vector float default 0.6",
        "weight_fts float default 0.4",
    ):
        assert expected_param in params_block

    assert "security invoker" in header_block
    assert "set search_path = public, extensions" in header_block

    # Empty query_text safety, OR tsquery, trigram similarity, RRF CTEs & formula
    assert "btrim(coalesce(query_text, ''))" in body_block
    assert "' | '" in body_block
    assert "to_tsquery" in body_block
    assert "similarity(" in body_block
    assert "dense_ranked" in body_block
    assert "sparse_ranked" in body_block
    assert "ts_rank_cd(" in body_block
    assert "greatest(match_count * 3, 40)" in body_block
    assert "full outer join" in body_block
    assert "coalesce(weight_vector / (rrf_k + d.rank_vec), 0.0)" in body_block
    assert "coalesce(weight_fts / (rrf_k + s.rank_fts), 0.0)" in body_block

    # Privileges on match_job_postings_hybrid
    assert re.search(
        r"REVOKE\s+ALL\s+ON\s+FUNCTION\s+public\.match_job_postings_hybrid"
        r"\s*\(.*?\)\s+FROM\s+PUBLIC\s*,\s*anon\s*;",
        executable_sql_003,
        re.IGNORECASE | re.DOTALL,
    )
    assert re.search(
        r"GRANT\s+EXECUTE\s+ON\s+FUNCTION\s+public\.match_job_postings_hybrid"
        r"\s*\(.*?\)\s+TO\s+authenticated\s*,\s*service_role\s*;",
        executable_sql_003,
        re.IGNORECASE | re.DOTALL,
    )


def test_find_duplicate_job_posting_contract_and_service_role_only(
    executable_sql_003: str,
) -> None:
    dup_cols = _extract_returns_table_columns(executable_sql_003, "find_duplicate_job_posting")
    assert dup_cols == [("id", "uuid"), ("title", "text"), ("similarity", "float")]

    fn_match = re.search(
        r"CREATE\s+OR\s+REPLACE\s+FUNCTION\s+public\.find_duplicate_job_posting\s*\((.*?)\)"
        r"\s*RETURNS\s+TABLE\s*\(.*?\)(.*?)\$\$(.*?)\$\$\s*;",
        executable_sql_003,
        re.IGNORECASE | re.DOTALL,
    )
    assert fn_match is not None
    params_block, header_block, body_block = (
        " ".join(fn_match.group(1).lower().split()),
        fn_match.group(2).lower(),
        fn_match.group(3).lower(),
    )

    for expected_param in (
        "p_company_id uuid",
        "p_level text",
        "p_embedding vector(768)",
        "p_similarity_threshold float default 0.92",
    ):
        assert expected_param in params_block

    assert "security invoker" in header_block
    assert "set search_path = public, extensions" in header_block
    assert "jp.is_active = true" in body_block
    assert "jp.company_id = p_company_id" in body_block
    assert "jp.level = p_level" in body_block
    assert "jp.embedding is not null" in body_block
    assert ">= p_similarity_threshold" in body_block
    assert "limit 1" in body_block

    assert re.search(
        r"REVOKE\s+ALL\s+ON\s+FUNCTION\s+public\.find_duplicate_job_posting\s*\(.*?\)\s+"
        r"FROM\s+PUBLIC\s*,\s*anon\s*,\s*authenticated\s*;",
        executable_sql_003,
        re.IGNORECASE | re.DOTALL,
    )
    grant_match = re.search(
        r"GRANT\s+EXECUTE\s+ON\s+FUNCTION\s+public\.find_duplicate_job_posting"
        r"\s*\(.*?\)\s+TO\s+([^;]+);",
        executable_sql_003,
        re.IGNORECASE | re.DOTALL,
    )
    assert grant_match is not None
    assert grant_match.group(1).strip().lower() == "service_role"
