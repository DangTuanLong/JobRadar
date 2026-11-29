-- ==============================================================================
-- 004_mock_interview.sql
-- Phase 6.7: AI Mock Interview Sessions & Turns Schema, Indexes, and RLS
-- Additive & 100% backward-compatible with v1 / v1.1 schema (001, 002, 003)
-- ==============================================================================

-- 1. TABLES

-- 1.1 interview_sessions
CREATE TABLE IF NOT EXISTS public.interview_sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    profile_id UUID NOT NULL REFERENCES public.candidate_profiles(id) ON DELETE CASCADE,
    match_id UUID REFERENCES public.match_results(id) ON DELETE SET NULL,
    job_posting_id UUID REFERENCES public.job_postings(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'IN_PROGRESS'
        CHECK (status IN ('IN_PROGRESS', 'COMPLETED', 'ABANDONED')),
    total_turns INT NOT NULL DEFAULT 5
        CHECK (total_turns BETWEEN 3 AND 10),
    current_turn INT NOT NULL DEFAULT 1
        CHECK (current_turn >= 1),
    focus_areas TEXT[] NOT NULL DEFAULT '{}'::text[],
    overall_score INT
        CHECK (overall_score BETWEEN 0 AND 100),
    rubric_breakdown JSONB,
    summary_feedback JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 1.2 interview_turns
CREATE TABLE IF NOT EXISTS public.interview_turns (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id UUID NOT NULL REFERENCES public.interview_sessions(id) ON DELETE CASCADE,
    turn_number INT NOT NULL
        CHECK (turn_number >= 1),
    role TEXT NOT NULL
        CHECK (role IN ('interviewer', 'candidate')),
    content TEXT NOT NULL,
    target_skill TEXT,
    turn_feedback JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_interview_turns_session_turn_role UNIQUE (session_id, turn_number, role)
);

-- 2. TRIGGERS (Auto-update updated_at)
DROP TRIGGER IF EXISTS trg_interview_sessions_updated_at ON public.interview_sessions;
CREATE TRIGGER trg_interview_sessions_updated_at
    BEFORE UPDATE ON public.interview_sessions
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

-- 3. INDEXES (Cover all Foreign Keys & frequent query patterns)
CREATE INDEX IF NOT EXISTS idx_interview_sessions_user_created
    ON public.interview_sessions (user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_interview_sessions_profile_id
    ON public.interview_sessions (profile_id);

CREATE INDEX IF NOT EXISTS idx_interview_sessions_match_id
    ON public.interview_sessions (match_id);

CREATE INDEX IF NOT EXISTS idx_interview_sessions_job_posting_id
    ON public.interview_sessions (job_posting_id);

CREATE INDEX IF NOT EXISTS idx_interview_turns_session_turn
    ON public.interview_turns (session_id, turn_number ASC);

-- 4. ROW LEVEL SECURITY (InitPlan-cached `(SELECT auth.uid())` expressions)
ALTER TABLE public.interview_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.interview_turns ENABLE ROW LEVEL SECURITY;

-- 4.1 interview_sessions Policies
DROP POLICY IF EXISTS "Users can view own interview sessions" ON public.interview_sessions;
CREATE POLICY "Users can view own interview sessions"
    ON public.interview_sessions
    FOR SELECT
    TO authenticated
    USING ((SELECT auth.uid()) = user_id);

DROP POLICY IF EXISTS "Users can insert own interview sessions" ON public.interview_sessions;
CREATE POLICY "Users can insert own interview sessions"
    ON public.interview_sessions
    FOR INSERT
    TO authenticated
    WITH CHECK ((SELECT auth.uid()) = user_id);

DROP POLICY IF EXISTS "Users can update own interview sessions" ON public.interview_sessions;
CREATE POLICY "Users can update own interview sessions"
    ON public.interview_sessions
    FOR UPDATE
    TO authenticated
    USING ((SELECT auth.uid()) = user_id)
    WITH CHECK ((SELECT auth.uid()) = user_id);

-- 4.2 interview_turns Policies (Scoped via parent interview_sessions ownership)
DROP POLICY IF EXISTS "Users can view own interview turns" ON public.interview_turns;
CREATE POLICY "Users can view own interview turns"
    ON public.interview_turns
    FOR SELECT
    TO authenticated
    USING (
        EXISTS (
            SELECT 1 FROM public.interview_sessions s
            WHERE s.id = interview_turns.session_id
              AND s.user_id = (SELECT auth.uid())
        )
    );

DROP POLICY IF EXISTS "Users can insert own interview turns" ON public.interview_turns;
CREATE POLICY "Users can insert own interview turns"
    ON public.interview_turns
    FOR INSERT
    TO authenticated
    WITH CHECK (
        EXISTS (
            SELECT 1 FROM public.interview_sessions s
            WHERE s.id = interview_turns.session_id
              AND s.user_id = (SELECT auth.uid())
        )
    );

DROP POLICY IF EXISTS "Users can update own interview turns" ON public.interview_turns;
CREATE POLICY "Users can update own interview turns"
    ON public.interview_turns
    FOR UPDATE
    TO authenticated
    USING (
        EXISTS (
            SELECT 1 FROM public.interview_sessions s
            WHERE s.id = interview_turns.session_id
              AND s.user_id = (SELECT auth.uid())
        )
    )
    WITH CHECK (
        EXISTS (
            SELECT 1 FROM public.interview_sessions s
            WHERE s.id = interview_turns.session_id
              AND s.user_id = (SELECT auth.uid())
        )
    );
