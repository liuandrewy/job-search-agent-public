-- Migration 014: Discovery candidates table
-- Tracks companies found on unsupported ATS during discovery sprints
-- so they can be monitored for ATS migrations and manually reviewed

CREATE TABLE IF NOT EXISTS discovery_candidates (
    id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
    name TEXT NOT NULL,
    ats_platform TEXT,                -- e.g. 'Workday', 'Rippling', 'Breezy HR', 'Custom', 'Unknown'
    careers_url TEXT,
    roles_found TEXT[],               -- array of role titles spotted
    location TEXT,                    -- e.g. 'Austin', 'Remote', 'Austin/Remote'
    source_round TEXT,                -- e.g. 'round_1', 'round_3_vc', 'round_4_niche'
    notes TEXT,
    times_seen INT DEFAULT 1,
    first_seen_at TIMESTAMPTZ DEFAULT now(),
    last_seen_at TIMESTAMPTZ DEFAULT now(),
    promoted_at TIMESTAMPTZ,          -- set when company is added to companies table
    dismissed_at TIMESTAMPTZ,         -- set when manually dismissed
    UNIQUE(name)
);

-- Index for dashboard queries (active candidates sorted by recency)
CREATE INDEX IF NOT EXISTS idx_discovery_candidates_active
    ON discovery_candidates (last_seen_at DESC)
    WHERE promoted_at IS NULL AND dismissed_at IS NULL;
