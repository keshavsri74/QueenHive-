-- =============================================================================
-- Queen-Hive2 Supabase Database Schema (Decoupled Identity Architecture)
-- Strategy B: Clean Schema Setup for Fresh Supabase Projects
-- =============================================================================

-- Enable required extensions
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- =============================================================================
-- 0. Safe Development Reset (Application Objects Only)
-- Drops existing Queen-Hive application objects in strict reverse-dependency order.
-- NOTE: Strictly isolates public schema tables. auth.users and Supabase Auth schemas
-- are completely untouched and preserved.
-- =============================================================================
DROP TRIGGER IF EXISTS trg_watchlist_create_agent_job ON public.competitor_watchlist;
DROP FUNCTION IF EXISTS public.fn_watchlist_create_agent_job();

DROP TABLE IF EXISTS public.agent_jobs CASCADE;
DROP TABLE IF EXISTS public.competitor_watchlist CASCADE;
DROP TABLE IF EXISTS public.competitor_list CASCADE;
DROP TABLE IF EXISTS public.user_dashboard CASCADE;
DROP TABLE IF EXISTS public.competitor_profile CASCADE;
DROP TABLE IF EXISTS public.users CASCADE;

-- =============================================================================
-- 1. Table: public.users
-- Purpose: Platform users linked directly to Supabase Auth (auth.users).
-- Stores company information, email, and metadata.
-- =============================================================================
CREATE TABLE public.users (
    user_id UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    company_name TEXT NOT NULL,
    email TEXT NOT NULL,
    description TEXT,
    phone_number TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

COMMENT ON TABLE public.users IS 'Platform users extending Supabase auth.users with business profile details';

-- =============================================================================
-- 2. Table: public.competitor_profile
-- Purpose: Competitor entity profiles.
-- Identity is defined by competitor_id UUID.
-- competitor_gst is optional (tax attribute, never 'Unlisted').
-- canonical_domain, normalized_name, and location are indexed for multi-tier deduplication.
-- =============================================================================
CREATE TABLE public.competitor_profile (
    competitor_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    competitor_name TEXT NOT NULL,
    normalized_name TEXT NOT NULL,
    location TEXT,
    canonical_domain TEXT,
    competitor_gst TEXT,
    competitor_description TEXT,
    competitor_data JSONB DEFAULT '{}'::jsonb,
    last_updated TIMESTAMPTZ DEFAULT NOW()
);

-- Partial Unique Index on GSTIN (only enforces uniqueness when GST is present and non-null)
CREATE UNIQUE INDEX IF NOT EXISTS idx_competitor_profile_gst_unique 
    ON public.competitor_profile(competitor_gst) 
    WHERE competitor_gst IS NOT NULL;

-- Fast index for Tier-2 canonical domain resolution
CREATE INDEX IF NOT EXISTS idx_competitor_profile_domain 
    ON public.competitor_profile(canonical_domain) 
    WHERE canonical_domain IS NOT NULL;

-- Composite index for Tier-3 normalized name + location resolution
CREATE INDEX IF NOT EXISTS idx_competitor_profile_name_loc 
    ON public.competitor_profile(normalized_name, location);

COMMENT ON TABLE public.competitor_profile IS 'Competitor profiles and scraped intelligence keyed by competitor_id UUID';

-- =============================================================================
-- 3. Table: public.competitor_list
-- Purpose: Tracks which competitors a specific user is monitoring.
-- References competitor_id (allowing monitoring with or without GST).
-- Enforces UNIQUE(user_id, competitor_id) for clean upsert compatibility.
-- =============================================================================
CREATE TABLE public.competitor_list (
    id BIGSERIAL PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    competitor_id UUID NOT NULL REFERENCES public.competitor_profile(competitor_id) ON DELETE CASCADE,
    competitor_name TEXT NOT NULL,
    competitor_gst TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    CONSTRAINT uq_competitor_list_user_competitor UNIQUE (user_id, competitor_id)
);

CREATE INDEX IF NOT EXISTS idx_competitor_list_user_id ON public.competitor_list(user_id);
CREATE INDEX IF NOT EXISTS idx_competitor_list_comp_id ON public.competitor_list(competitor_id);
CREATE INDEX IF NOT EXISTS idx_competitor_list_created_at ON public.competitor_list(created_at DESC);

COMMENT ON TABLE public.competitor_list IS 'Mapping of users to competitor entities they monitor';

-- =============================================================================
-- 4. Table: public.user_dashboard
-- Purpose: Stores point-in-time analysis run metrics (market share, activity,
-- sentiment score, agent intelligence, market positioning) for a user.
-- =============================================================================
CREATE TABLE public.user_dashboard (
    id BIGSERIAL PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    market_share NUMERIC,
    competitor_activity VARCHAR(10) CHECK (competitor_activity IN ('high', 'medium', 'low')),
    sentiment_score NUMERIC CHECK (sentiment_score >= 0 AND sentiment_score <= 100),
    new_entrants INT,
    context TEXT,
    agent_intel JSONB,
    market_positioning JSONB,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_user_dashboard_user_id_created ON public.user_dashboard(user_id, created_at DESC);

COMMENT ON TABLE public.user_dashboard IS 'Dashboard analysis snapshots and metrics per user run';

-- =============================================================================
-- 5. Table: public.competitor_watchlist
-- Purpose: Competitors placed on automated scheduled monitoring.
-- References competitor_id (monitoring unlisted MSMEs without GSTIN).
-- Enforces UNIQUE(user_id, competitor_id) for upsert compatibility.
-- =============================================================================
CREATE TABLE public.competitor_watchlist (
    id BIGSERIAL PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    competitor_id UUID NOT NULL REFERENCES public.competitor_profile(competitor_id) ON DELETE CASCADE,
    competitor_gst TEXT,
    status VARCHAR(20) DEFAULT 'active' CHECK (status IN ('active', 'analyzing', 'alert', 'paused')),
    priority INT DEFAULT 3 CHECK (priority BETWEEN 1 AND 5),
    trigger_type VARCHAR(20) DEFAULT 'interval' CHECK (trigger_type IN ('interval', 'cron', 'manual')),
    trigger_config JSONB,
    last_analyzed_at TIMESTAMPTZ,
    next_run_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    CONSTRAINT uq_competitor_watchlist_user_competitor UNIQUE (user_id, competitor_id)
);

CREATE INDEX IF NOT EXISTS idx_competitor_watchlist_user_id ON public.competitor_watchlist(user_id);
CREATE INDEX IF NOT EXISTS idx_competitor_watchlist_comp_id ON public.competitor_watchlist(competitor_id);
CREATE INDEX IF NOT EXISTS idx_competitor_watchlist_next_run ON public.competitor_watchlist(next_run_at) WHERE status = 'active';

COMMENT ON TABLE public.competitor_watchlist IS 'Scheduled watchlist for recurring automated competitor monitoring';

-- =============================================================================
-- 6. Table: public.agent_jobs
-- Purpose: Job queue for agent tasks (e.g. competitor_watch_agent, full_analysis).
-- =============================================================================
CREATE TABLE public.agent_jobs (
    id BIGSERIAL PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    job_type TEXT NOT NULL,
    payload JSONB NOT NULL,
    priority INT DEFAULT 3 CHECK (priority BETWEEN 1 AND 5),
    status VARCHAR(20) DEFAULT 'pending' CHECK (status IN ('pending', 'running', 'completed', 'failed')),
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_agent_jobs_pending ON public.agent_jobs(priority ASC, created_at ASC) WHERE status = 'pending';
CREATE INDEX IF NOT EXISTS idx_agent_jobs_user_id ON public.agent_jobs(user_id);

COMMENT ON TABLE public.agent_jobs IS 'Job queue for background agent tasks and competitor watch agent execution';

-- =============================================================================
-- 7. Automated Trigger Function: Watchlist -> Agent Job
-- Purpose: Automatically enqueues a competitor_watch_agent job in agent_jobs
-- when a competitor is added to competitor_watchlist, passing competitor_id.
-- =============================================================================
CREATE OR REPLACE FUNCTION public.fn_watchlist_create_agent_job()
RETURNS TRIGGER AS $$
BEGIN
    INSERT INTO public.agent_jobs (user_id, job_type, payload, priority, status, created_at)
    VALUES (
        NEW.user_id,
        'competitor_watch_agent',
        jsonb_build_object(
            'watchlist_id', NEW.id,
            'competitor_id', NEW.competitor_id,
            'competitor_gst', NEW.competitor_gst,
            'trigger_type', NEW.trigger_type
        ),
        NEW.priority,
        'pending',
        NOW()
    );
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_watchlist_create_agent_job ON public.competitor_watchlist;

CREATE TRIGGER trg_watchlist_create_agent_job
AFTER INSERT ON public.competitor_watchlist
FOR EACH ROW
EXECUTE FUNCTION public.fn_watchlist_create_agent_job();

-- =============================================================================
-- 8. Row Level Security (RLS) Configuration
-- =============================================================================

ALTER TABLE public.users ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.competitor_profile ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.competitor_list ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.user_dashboard ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.competitor_watchlist ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.agent_jobs ENABLE ROW LEVEL SECURITY;

-- users policies
DROP POLICY IF EXISTS "Users can view own profile" ON public.users;
CREATE POLICY "Users can view own profile" ON public.users
    FOR SELECT USING (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users can insert own profile" ON public.users;
CREATE POLICY "Users can insert own profile" ON public.users
    FOR INSERT WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users can update own profile" ON public.users;
CREATE POLICY "Users can update own profile" ON public.users
    FOR UPDATE USING (auth.uid() = user_id);

-- competitor_profile policies (shared for authenticated users)
DROP POLICY IF EXISTS "Authenticated users can view competitor profiles" ON public.competitor_profile;
CREATE POLICY "Authenticated users can view competitor profiles" ON public.competitor_profile
    FOR SELECT TO authenticated USING (true);

DROP POLICY IF EXISTS "Authenticated users can insert competitor profiles" ON public.competitor_profile;
CREATE POLICY "Authenticated users can insert competitor profiles" ON public.competitor_profile
    FOR INSERT TO authenticated WITH CHECK (true);

DROP POLICY IF EXISTS "Authenticated users can update competitor profiles" ON public.competitor_profile;
CREATE POLICY "Authenticated users can update competitor profiles" ON public.competitor_profile
    FOR UPDATE TO authenticated USING (true);

-- competitor_list policies
DROP POLICY IF EXISTS "Users can view own competitor list" ON public.competitor_list;
CREATE POLICY "Users can view own competitor list" ON public.competitor_list
    FOR SELECT USING (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users can insert into own competitor list" ON public.competitor_list;
CREATE POLICY "Users can insert into own competitor list" ON public.competitor_list
    FOR INSERT WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users can update own competitor list" ON public.competitor_list;
CREATE POLICY "Users can update own competitor list" ON public.competitor_list
    FOR UPDATE USING (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users can delete from own competitor list" ON public.competitor_list;
CREATE POLICY "Users can delete from own competitor list" ON public.competitor_list
    FOR DELETE USING (auth.uid() = user_id);

-- user_dashboard policies
DROP POLICY IF EXISTS "Users can view own dashboard entries" ON public.user_dashboard;
CREATE POLICY "Users can view own dashboard entries" ON public.user_dashboard
    FOR SELECT USING (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users can insert own dashboard entries" ON public.user_dashboard;
CREATE POLICY "Users can insert own dashboard entries" ON public.user_dashboard
    FOR INSERT WITH CHECK (auth.uid() = user_id);

-- competitor_watchlist policies
DROP POLICY IF EXISTS "Users can view own watchlist" ON public.competitor_watchlist;
CREATE POLICY "Users can view own watchlist" ON public.competitor_watchlist
    FOR SELECT USING (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users can insert into own watchlist" ON public.competitor_watchlist;
CREATE POLICY "Users can insert into own watchlist" ON public.competitor_watchlist
    FOR INSERT WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users can update own watchlist" ON public.competitor_watchlist;
CREATE POLICY "Users can update own watchlist" ON public.competitor_watchlist
    FOR UPDATE USING (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users can delete from own watchlist" ON public.competitor_watchlist;
CREATE POLICY "Users can delete from own watchlist" ON public.competitor_watchlist
    FOR DELETE USING (auth.uid() = user_id);

-- agent_jobs policies
DROP POLICY IF EXISTS "Users can view own agent jobs" ON public.agent_jobs;
CREATE POLICY "Users can view own agent jobs" ON public.agent_jobs
    FOR SELECT USING (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users can insert own agent jobs" ON public.agent_jobs;
CREATE POLICY "Users can insert own agent jobs" ON public.agent_jobs
    FOR INSERT WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users can update own agent jobs" ON public.agent_jobs;
CREATE POLICY "Users can update own agent jobs" ON public.agent_jobs
    FOR UPDATE USING (auth.uid() = user_id);
