-- ==============================================================================
-- 005_evidence_explainability.sql
-- Phase 7 (v1.2): evidence-backed explainability column, RLS InitPlan caching,
-- and missing foreign-key indexes. Additive, backward-compatible, idempotent.
-- ==============================================================================
BEGIN;

-- 1. Additive JSONB column (constant default => metadata-only, no table rewrite on PG11+)
ALTER TABLE public.match_results
    ADD COLUMN IF NOT EXISTS explanation_details JSONB NOT NULL DEFAULT '{}'::jsonb;

COMMENT ON COLUMN public.match_results.explanation_details IS
    'Phase 7 v1.2: pillar_explanations, skill_assessments, key_claims with verified source attribution.';

-- 2. B-Tree indexes covering foreign keys flagged by Supabase linter (0001_unindexed_foreign_keys).
-- Tables are small; plain (non-CONCURRENT) creation is safe inside this transaction.
CREATE INDEX IF NOT EXISTS idx_analysis_jobs_profile_id
    ON public.analysis_jobs (profile_id);

CREATE INDEX IF NOT EXISTS idx_match_results_company_id
    ON public.match_results (company_id);

CREATE INDEX IF NOT EXISTS idx_match_results_job_posting_id
    ON public.match_results (job_posting_id);

-- 3. Defensive: RLS stays enabled on every table touched by this migration
ALTER TABLE public.candidate_profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.analysis_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.match_results ENABLE ROW LEVEL SECURITY;

-- 4. Recreate the 6 Phase-1 policies with (SELECT auth.uid()) for InitPlan caching
--    (linter 0003_auth_rls_initplan). Same names, roles and semantics as 001;
--    DROP + CREATE run inside one transaction, so there is no unprotected window.

-- 4.1 candidate_profiles
DROP POLICY IF EXISTS "Users can view own candidate profiles" ON public.candidate_profiles;
CREATE POLICY "Users can view own candidate profiles"
    ON public.candidate_profiles
    FOR SELECT
    TO authenticated
    USING ((SELECT auth.uid()) = user_id);

DROP POLICY IF EXISTS "Users can insert own candidate profiles" ON public.candidate_profiles;
CREATE POLICY "Users can insert own candidate profiles"
    ON public.candidate_profiles
    FOR INSERT
    TO authenticated
    WITH CHECK ((SELECT auth.uid()) = user_id);

DROP POLICY IF EXISTS "Users can update own candidate profiles" ON public.candidate_profiles;
CREATE POLICY "Users can update own candidate profiles"
    ON public.candidate_profiles
    FOR UPDATE
    TO authenticated
    USING ((SELECT auth.uid()) = user_id)
    WITH CHECK ((SELECT auth.uid()) = user_id);

-- 4.2 analysis_jobs
DROP POLICY IF EXISTS "Users can view own analysis jobs" ON public.analysis_jobs;
CREATE POLICY "Users can view own analysis jobs"
    ON public.analysis_jobs
    FOR SELECT
    TO authenticated
    USING ((SELECT auth.uid()) = user_id);

DROP POLICY IF EXISTS "Users can insert own analysis jobs" ON public.analysis_jobs;
CREATE POLICY "Users can insert own analysis jobs"
    ON public.analysis_jobs
    FOR INSERT
    TO authenticated
    WITH CHECK ((SELECT auth.uid()) = user_id);

-- 4.3 match_results
DROP POLICY IF EXISTS "Users can view own match results" ON public.match_results;
CREATE POLICY "Users can view own match results"
    ON public.match_results
    FOR SELECT
    TO authenticated
    USING (
        EXISTS (
            SELECT 1 FROM public.candidate_profiles cp
            WHERE cp.id = match_results.profile_id
              AND cp.user_id = (SELECT auth.uid())
        )
    );

COMMIT;
