-- Dashboard authentication: DB-backed users and sessions
-- Replaces env-var-based HMAC auth with Supabase-stored credentials

CREATE TABLE IF NOT EXISTS public.dashboard_users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,     -- hex SHA-256(salt + password)
    password_salt TEXT NOT NULL,     -- hex 16-byte random salt
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.dashboard_sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES dashboard_users(id) ON DELETE CASCADE,
    token TEXT NOT NULL UNIQUE,
    expires_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_dashboard_sessions_token ON dashboard_sessions(token);

-- RLS: permissive single-user (matches project convention)
ALTER TABLE dashboard_users ENABLE ROW LEVEL SECURITY;
CREATE POLICY "allow_all" ON dashboard_users FOR ALL USING (true) WITH CHECK (true);

ALTER TABLE dashboard_sessions ENABLE ROW LEVEL SECURITY;
CREATE POLICY "allow_all" ON dashboard_sessions FOR ALL USING (true) WITH CHECK (true);
