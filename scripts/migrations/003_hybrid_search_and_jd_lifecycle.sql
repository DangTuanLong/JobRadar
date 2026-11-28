-- ==============================================================================
-- 003_hybrid_search_and_jd_lifecycle.sql
-- Phase 6.1: Hybrid Search (Dense HNSW + Weighted FTS/Trigram + RRF)
--            & Job Posting Lifecycle / Semantic Deduplication RPCs
-- Additive & 100% backward-compatible with v1 schema (001 & 002)
-- ==============================================================================

-- 1. EXTENSIONS
CREATE EXTENSION IF NOT EXISTS unaccent;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- 2. IMMUTABLE FTS HELPER FUNCTIONS ('simple' dictionary + unaccent; never 'english')
CREATE OR REPLACE FUNCTION public.immutable_unaccent(input_text text)
RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = public, extensions
AS $$ SELECT unaccent(coalesce(input_text, '')); $$;

CREATE OR REPLACE FUNCTION public.build_job_fts_document(
    p_title text, p_required_skills text[], p_nice_skills text[], p_description text
)
RETURNS tsvector LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = public, extensions
AS $$
    SELECT
        setweight(to_tsvector('simple'::regconfig, public.immutable_unaccent(
            coalesce(p_title, '') || ' ' || array_to_string(coalesce(p_required_skills, '{}'::text[]), ' ')
        )), 'A')
        || setweight(to_tsvector('simple'::regconfig, public.immutable_unaccent(
            array_to_string(coalesce(p_nice_skills, '{}'::text[]), ' ')
        )), 'B')
        || setweight(to_tsvector('simple'::regconfig, public.immutable_unaccent(
            coalesce(p_description, '')
        )), 'C');
$$;

-- 3. ADDITIVE LIFECYCLE & FTS COLUMNS + INDEXES

-- 3.1 Companies Round-Robin crawl tracking
ALTER TABLE public.companies
    ADD COLUMN IF NOT EXISTS last_crawled_at TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS idx_companies_last_crawled
    ON public.companies (last_crawled_at ASC NULLS FIRST);

-- 3.2 Job postings lifecycle metadata & stored weighted FTS vector
ALTER TABLE public.job_postings
    ADD COLUMN IF NOT EXISTS content_hash TEXT,
    ADD COLUMN IF NOT EXISTS last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ NOT NULL DEFAULT (NOW() + INTERVAL '30 days'),
    ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ADD COLUMN IF NOT EXISTS fts_document TSVECTOR GENERATED ALWAYS AS (
        public.build_job_fts_document(title, required_skills, nice_to_have_skills, description)
    ) STORED;

DROP TRIGGER IF EXISTS trg_job_postings_updated_at ON public.job_postings;
CREATE TRIGGER trg_job_postings_updated_at
    BEFORE UPDATE ON public.job_postings
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

CREATE INDEX IF NOT EXISTS idx_job_postings_fts_document
    ON public.job_postings USING gin (fts_document);

CREATE INDEX IF NOT EXISTS idx_job_postings_title_trgm
    ON public.job_postings USING gin (title gin_trgm_ops);

CREATE INDEX IF NOT EXISTS idx_job_postings_active_expires
    ON public.job_postings (is_active, expires_at);

-- 4. RPC: match_job_postings_hybrid (Dense HNSW + Sparse FTS/Trigram + RRF)
CREATE OR REPLACE FUNCTION public.match_job_postings_hybrid(
    query_embedding vector(768),
    query_text text DEFAULT '',
    match_threshold float DEFAULT 0.35,
    match_count int DEFAULT 15,
    filter_level text DEFAULT NULL,
    rrf_k int DEFAULT 60,
    weight_vector float DEFAULT 0.6,
    weight_fts float DEFAULT 0.4
)
RETURNS TABLE (
    job_posting_id uuid,
    company_id uuid,
    company_name text,
    company_website text,
    company_industry text,
    company_location text,
    company_size_range text,
    company_tech_stack text[],
    company_description text,
    job_title text,
    job_level text,
    required_skills text[],
    nice_to_have_skills text[],
    job_description text,
    source_url text,
    similarity float,
    fts_rank float,
    rrf_score float
)
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, extensions
AS $$
DECLARE
    v_raw_trimmed text := btrim(coalesce(query_text, ''));
    v_clean_text text := '';
    v_or_expr text := '';
    v_tsquery tsquery := NULL;
BEGIN
    IF v_raw_trimmed <> '' THEN
        v_clean_text := btrim(public.immutable_unaccent(v_raw_trimmed));
        IF v_clean_text <> '' THEN
            -- plainto_tsquery('simple', ...) safely strips all tsquery operator characters
            -- and quotes valid lexemes; replacing ' & ' with ' | ' builds a safe OR tsquery.
            v_or_expr := replace(
                plainto_tsquery('simple'::regconfig, v_clean_text)::text,
                ' & ',
                ' | '
            );
            IF v_or_expr <> '' THEN
                v_tsquery := to_tsquery('simple'::regconfig, v_or_expr);
            END IF;
        END IF;
    END IF;

    RETURN QUERY
    WITH dense_candidates AS (
        SELECT
            jp.id AS job_posting_id,
            (1 - (jp.embedding <=> query_embedding))::float AS vec_similarity,
            (jp.embedding <=> query_embedding) AS vec_distance
        FROM public.job_postings jp
        WHERE jp.is_active = TRUE
          AND jp.embedding IS NOT NULL
          AND (filter_level IS NULL OR jp.level = filter_level)
          AND (1 - (jp.embedding <=> query_embedding)) >= match_threshold
        ORDER BY jp.embedding <=> query_embedding ASC
        LIMIT GREATEST(match_count * 3, 40)
    ),
    dense_ranked AS (
        SELECT
            dc.job_posting_id,
            dc.vec_similarity,
            ROW_NUMBER() OVER (ORDER BY dc.vec_distance ASC, dc.job_posting_id ASC) AS rank_vec
        FROM dense_candidates dc
    ),
    sparse_candidates AS (
        SELECT
            jp.id AS job_posting_id,
            (
                CASE
                    WHEN v_tsquery IS NOT NULL AND jp.fts_document @@ v_tsquery
                        THEN ts_rank_cd(jp.fts_document, v_tsquery)
                    ELSE 0.0
                END
                + 0.25 * similarity(
                    public.immutable_unaccent(jp.title),
                    public.immutable_unaccent(query_text)
                )
            )::float AS fts_score
        FROM public.job_postings jp
        WHERE v_clean_text <> ''
          AND jp.is_active = TRUE
          AND (filter_level IS NULL OR jp.level = filter_level)
          AND (
              (v_tsquery IS NOT NULL AND jp.fts_document @@ v_tsquery)
              OR jp.title % query_text
          )
    ),
    sparse_ranked AS (
        SELECT
            sc.job_posting_id,
            sc.fts_score,
            ROW_NUMBER() OVER (ORDER BY sc.fts_score DESC, sc.job_posting_id ASC) AS rank_fts
        FROM sparse_candidates sc
        WHERE sc.fts_score > 0.0
        ORDER BY sc.fts_score DESC, sc.job_posting_id ASC
        LIMIT GREATEST(match_count * 3, 40)
    ),
    fused AS (
        SELECT
            COALESCE(d.job_posting_id, s.job_posting_id) AS job_posting_id,
            d.vec_similarity,
            COALESCE(s.fts_score, 0.0)::float AS fts_score,
            (
                COALESCE(weight_vector / (rrf_k + d.rank_vec), 0.0)
                + COALESCE(weight_fts / (rrf_k + s.rank_fts), 0.0)
            )::float AS rrf_score
        FROM dense_ranked d
        FULL OUTER JOIN sparse_ranked s ON d.job_posting_id = s.job_posting_id
    ),
    scored AS (
        SELECT
            f.job_posting_id,
            COALESCE(
                f.vec_similarity,
                CASE
                    WHEN jp.embedding IS NOT NULL
                        THEN (1 - (jp.embedding <=> query_embedding))::float
                    ELSE 0.0::float
                END
            )::float AS vec_similarity,
            f.fts_score,
            f.rrf_score
        FROM fused f
        JOIN public.job_postings jp ON jp.id = f.job_posting_id
    )
    SELECT
        jp.id AS job_posting_id,
        c.id AS company_id,
        c.name AS company_name,
        c.website AS company_website,
        c.industry AS company_industry,
        c.location AS company_location,
        c.size_range AS company_size_range,
        c.tech_stack AS company_tech_stack,
        c.description AS company_description,
        jp.title AS job_title,
        jp.level AS job_level,
        jp.required_skills AS required_skills,
        jp.nice_to_have_skills AS nice_to_have_skills,
        jp.description AS job_description,
        jp.source_url AS source_url,
        sc.vec_similarity AS similarity,
        sc.fts_score AS fts_rank,
        sc.rrf_score AS rrf_score
    FROM scored sc
    JOIN public.job_postings jp ON jp.id = sc.job_posting_id
    JOIN public.companies c ON c.id = jp.company_id
    ORDER BY sc.rrf_score DESC, sc.vec_similarity DESC
    LIMIT match_count;
END;
$$;

REVOKE ALL ON FUNCTION public.match_job_postings_hybrid(
    vector(768), text, float, int, text, int, float, float
) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.match_job_postings_hybrid(
    vector(768), text, float, int, text, int, float, float
) TO authenticated, service_role;

-- 5. RPC: find_duplicate_job_posting (Semantic Deduplication for JD Sync)
CREATE OR REPLACE FUNCTION public.find_duplicate_job_posting(
    p_company_id uuid,
    p_level text,
    p_embedding vector(768),
    p_similarity_threshold float DEFAULT 0.92
)
RETURNS TABLE (
    id uuid,
    title text,
    similarity float
)
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, extensions
AS $$
BEGIN
    RETURN QUERY
    SELECT
        jp.id,
        jp.title,
        (1 - (jp.embedding <=> p_embedding))::float AS similarity
    FROM public.job_postings jp
    WHERE jp.is_active = TRUE
      AND jp.company_id = p_company_id
      AND jp.level = p_level
      AND jp.embedding IS NOT NULL
      AND p_embedding IS NOT NULL
      AND (1 - (jp.embedding <=> p_embedding)) >= p_similarity_threshold
    ORDER BY jp.embedding <=> p_embedding ASC
    LIMIT 1;
END;
$$;

REVOKE ALL ON FUNCTION public.find_duplicate_job_posting(
    uuid, text, vector(768), float
) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.find_duplicate_job_posting(
    uuid, text, vector(768), float
) TO service_role;
