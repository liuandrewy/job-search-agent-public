-- Application Stage History: tracks every stage transition for conversion/hit-rate analysis
-- Records when each application entered and exited each stage.

-- 1. Create the history table
CREATE TABLE IF NOT EXISTS application_stage_history (
    id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
    application_id UUID NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
    stage TEXT NOT NULL,
    entered_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    exited_at TIMESTAMPTZ,
    duration_hours NUMERIC GENERATED ALWAYS AS (
        CASE WHEN exited_at IS NOT NULL
             THEN EXTRACT(EPOCH FROM (exited_at - entered_at)) / 3600.0
             ELSE NULL
        END
    ) STORED,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 2. Indexes for common queries
CREATE INDEX idx_stage_history_app_id ON application_stage_history(application_id);
CREATE INDEX idx_stage_history_stage ON application_stage_history(stage);
CREATE INDEX idx_stage_history_entered ON application_stage_history(entered_at);

-- 3. Trigger function: on INSERT or UPDATE of applications.stage, log the transition
CREATE OR REPLACE FUNCTION log_application_stage_change()
RETURNS TRIGGER AS $$
BEGIN
    -- On INSERT: record initial stage entry
    IF TG_OP = 'INSERT' THEN
        INSERT INTO application_stage_history (application_id, stage, entered_at)
        VALUES (NEW.id, NEW.stage, COALESCE(NEW.applied_at, now()));
        RETURN NEW;
    END IF;

    -- On UPDATE: only fire if stage actually changed
    IF TG_OP = 'UPDATE' AND OLD.stage IS DISTINCT FROM NEW.stage THEN
        -- Close the previous stage row
        UPDATE application_stage_history
        SET exited_at = now()
        WHERE application_id = NEW.id
          AND stage = OLD.stage
          AND exited_at IS NULL;

        -- Open a new stage row
        INSERT INTO application_stage_history (application_id, stage, entered_at)
        VALUES (NEW.id, NEW.stage, now());
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- 4. Attach trigger to applications table
DROP TRIGGER IF EXISTS trg_application_stage_change ON applications;
CREATE TRIGGER trg_application_stage_change
    AFTER INSERT OR UPDATE OF stage ON applications
    FOR EACH ROW
    EXECUTE FUNCTION log_application_stage_change();

-- 5. Backfill: seed history rows for all existing applications (current stage only)
-- We don't know historical transitions, so we record one row per application
-- using applied_at as the entry time (or created_at as fallback).
INSERT INTO application_stage_history (application_id, stage, entered_at)
SELECT id, stage, COALESCE(applied_at, created_at)
FROM applications
WHERE stage IS NOT NULL
ON CONFLICT DO NOTHING;
