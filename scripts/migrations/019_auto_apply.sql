-- Migration 019: Auto-Apply Agent Tables
-- Creates applicant_profile, apply_sessions, and apply_queue tables

-- ============================================================================
-- APPLICANT PROFILE (single row, PII for form filling)
-- ============================================================================
CREATE TABLE IF NOT EXISTS applicant_profile (
    id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'default' UNIQUE,
    first_name TEXT,
    last_name TEXT,
    email TEXT,
    phone TEXT,
    linkedin_url TEXT,
    current_company TEXT,
    resume_path TEXT,
    additional_info TEXT,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

-- ============================================================================
-- APPLY SESSIONS (one per auto-apply run)
-- ============================================================================
CREATE TABLE IF NOT EXISTS apply_sessions (
    id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'running', 'paused', 'completed', 'cancelled')),
    total_jobs INTEGER NOT NULL DEFAULT 0,
    applied_count INTEGER NOT NULL DEFAULT 0,
    skipped_count INTEGER NOT NULL DEFAULT 0,
    errored_count INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ
);

-- ============================================================================
-- APPLY QUEUE (one row per job in session)
-- ============================================================================
CREATE TABLE IF NOT EXISTS apply_queue (
    id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
    session_id UUID NOT NULL REFERENCES apply_sessions(id) ON DELETE CASCADE,
    job_id UUID NOT NULL REFERENCES jobs(id),
    queue_order INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN (
            'pending', 'preparing', 'ready_for_review',
            'confirmed', 'submitting', 'applied',
            'skipped', 'errored'
        )),
    user_command TEXT CHECK (user_command IN ('confirm', 'skip')),
    cover_letter TEXT,
    error_message TEXT,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_apply_queue_session_id ON apply_queue(session_id);
CREATE INDEX IF NOT EXISTS idx_apply_queue_session_order ON apply_queue(session_id, queue_order);
CREATE INDEX IF NOT EXISTS idx_apply_queue_status ON apply_queue(status);

-- ============================================================================
-- ENABLE REALTIME (for live dashboard updates)
-- ============================================================================
-- Run these in Supabase SQL editor:
-- ALTER PUBLICATION supabase_realtime ADD TABLE apply_sessions;
-- ALTER PUBLICATION supabase_realtime ADD TABLE apply_queue;
