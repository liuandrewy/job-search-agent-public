-- CRM Migration Script for Job Search Bot Dashboard
-- ================================================
--
-- This script creates the CRM pipeline layer tables for tracking job applications,
-- activity logs, and Gmail sync state.
--
-- HOW TO RUN:
-- 1. Open your Supabase project dashboard
-- 2. Go to SQL Editor
-- 3. Paste this entire script
-- 4. Click "Run" to execute
--
-- This script is idempotent where possible (uses IF NOT EXISTS).
-- Safe to run multiple times.
--
-- Tables created:
-- - applications: Track job applications through the pipeline
-- - activity_log: Audit trail of all application events
-- - gmail_sync_state: Singleton state for Gmail sync
-- - gmail_processed_messages: Deduplication for Gmail messages
--
-- Modified tables:
-- - jobs: Adds application_id foreign key

-- ============================================================================
-- APPLICATIONS TABLE
-- ============================================================================
-- Tracks job applications through the CRM pipeline stages

CREATE TABLE IF NOT EXISTS applications (
    id uuid DEFAULT gen_random_uuid() PRIMARY KEY,
    job_id uuid REFERENCES jobs(id),

    company_name text NOT NULL,
    role_title text NOT NULL,
    apply_url text,

    stage text NOT NULL DEFAULT 'saved',

    resume_version text,
    recruiter_name text,
    recruiter_email text,
    hiring_manager_name text,
    salary_offer text,

    created_at timestamp DEFAULT now(),
    updated_at timestamp DEFAULT now(),
    applied_at timestamp,
    rejected_at timestamp,
    offer_at timestamp,
    closed_at timestamp,

    notes_summary text
);

-- ============================================================================
-- ACTIVITY LOG TABLE
-- ============================================================================
-- Audit trail for all application events (stage changes, notes, emails, etc.)

CREATE TABLE IF NOT EXISTS activity_log (
    id uuid DEFAULT gen_random_uuid() PRIMARY KEY,
    application_id uuid NOT NULL REFERENCES applications(id) ON DELETE CASCADE,

    event_type text NOT NULL,
    content text,

    old_value text,
    new_value text,
    metadata jsonb,

    created_at timestamp DEFAULT now()
);

-- ============================================================================
-- GMAIL SYNC STATE TABLE
-- ============================================================================
-- Singleton state tracking for Gmail sync operations

CREATE TABLE IF NOT EXISTS gmail_sync_state (
    id uuid DEFAULT gen_random_uuid() PRIMARY KEY,
    user_id text DEFAULT 'default',
    last_sync_at timestamp,
    last_history_id text,
    refresh_token text,

    messages_processed integer DEFAULT 0,
    applications_created integer DEFAULT 0,
    rejections_detected integer DEFAULT 0,
    errors integer DEFAULT 0
);

-- ============================================================================
-- GMAIL PROCESSED MESSAGES TABLE
-- ============================================================================
-- Deduplication table for Gmail messages

CREATE TABLE IF NOT EXISTS gmail_processed_messages (
    id uuid DEFAULT gen_random_uuid() PRIMARY KEY,
    message_id text NOT NULL UNIQUE,
    thread_id text,
    classification text,
    application_id uuid REFERENCES applications(id),
    processed_at timestamp DEFAULT now()
);

-- ============================================================================
-- MODIFY EXISTING JOBS TABLE
-- ============================================================================
-- Add foreign key from jobs to applications for reverse lookup

ALTER TABLE jobs ADD COLUMN IF NOT EXISTS application_id uuid REFERENCES applications(id);
CREATE INDEX IF NOT EXISTS idx_jobs_app_id ON jobs(application_id);

-- ============================================================================
-- INDEXES
-- ============================================================================
-- Performance indexes for common query patterns

CREATE INDEX IF NOT EXISTS idx_applications_stage ON applications(stage);
CREATE INDEX IF NOT EXISTS idx_applications_job_id ON applications(job_id);
CREATE INDEX IF NOT EXISTS idx_applications_created ON applications(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_activity_log_app ON activity_log(application_id);
CREATE INDEX IF NOT EXISTS idx_activity_log_created ON activity_log(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_gmail_processed_msg ON gmail_processed_messages(message_id);

-- ============================================================================
-- ROW LEVEL SECURITY
-- ============================================================================
-- This is a personal tool, so public read/write is acceptable.
-- Policies allow all operations for authenticated and anonymous users.

ALTER TABLE applications ENABLE ROW LEVEL SECURITY;
ALTER TABLE activity_log ENABLE ROW LEVEL SECURITY;
ALTER TABLE gmail_sync_state ENABLE ROW LEVEL SECURITY;
ALTER TABLE gmail_processed_messages ENABLE ROW LEVEL SECURITY;

-- Drop existing policies if they exist (for idempotency)
DROP POLICY IF EXISTS "Allow all on applications" ON applications;
DROP POLICY IF EXISTS "Allow all on activity_log" ON activity_log;
DROP POLICY IF EXISTS "Allow all on gmail_sync_state" ON gmail_sync_state;
DROP POLICY IF EXISTS "Allow all on gmail_processed_messages" ON gmail_processed_messages;

-- Create permissive policies
CREATE POLICY "Allow all on applications" ON applications FOR ALL USING (true) WITH CHECK (true);
CREATE POLICY "Allow all on activity_log" ON activity_log FOR ALL USING (true) WITH CHECK (true);
CREATE POLICY "Allow all on gmail_sync_state" ON gmail_sync_state FOR ALL USING (true) WITH CHECK (true);
CREATE POLICY "Allow all on gmail_processed_messages" ON gmail_processed_messages FOR ALL USING (true) WITH CHECK (true);

-- ============================================================================
-- MIGRATION COMPLETE
-- ============================================================================
-- Verify tables were created:
-- SELECT table_name FROM information_schema.tables WHERE table_schema = 'public';
