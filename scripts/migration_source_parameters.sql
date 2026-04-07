-- Migration: Create source_parameters table
-- This table stores configuration parameters for each job source,
-- enabling dashboard-based management without code changes.

CREATE TABLE IF NOT EXISTS source_parameters (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    source TEXT NOT NULL,
    parameter_key TEXT NOT NULL,
    parameter_value JSONB NOT NULL,
    description TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_by TEXT NOT NULL DEFAULT 'migration',
    CONSTRAINT unique_source_param UNIQUE (source, parameter_key)
);

CREATE INDEX IF NOT EXISTS idx_source_parameters_source ON source_parameters(source);
