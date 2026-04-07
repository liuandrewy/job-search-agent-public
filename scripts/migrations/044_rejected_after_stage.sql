-- Add rejected_after_stage to track WHERE in the funnel rejection happened
-- Values: 'resume', 'screening', 'phone_screen', 'interview', 'final_round', 'offer', etc.

-- 1. Add column
ALTER TABLE applications ADD COLUMN IF NOT EXISTS rejected_after_stage TEXT;

-- 2. Update the stage change trigger to auto-set rejected_after_stage
CREATE OR REPLACE FUNCTION log_application_stage_change()
RETURNS TRIGGER AS $$
BEGIN
    -- On INSERT: record initial stage entry
    IF TG_OP = 'INSERT' THEN
        INSERT INTO application_stage_history (application_id, stage, entered_at)
        VALUES (NEW.id, NEW.stage, COALESCE(NEW.applied_at, now()));

        -- If inserted directly as rejected, mark as rejected after application
        IF NEW.stage = 'rejected' THEN
            NEW.rejected_after_stage := 'applied';
        END IF;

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

        -- Auto-set rejected_after_stage when entering rejected
        IF NEW.stage = 'rejected' THEN
            NEW.rejected_after_stage := OLD.stage;
        END IF;

        -- Clear rejected_after_stage if moving OUT of rejected (e.g., undo)
        IF OLD.stage = 'rejected' AND NEW.stage != 'rejected' THEN
            NEW.rejected_after_stage := NULL;
        END IF;
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- 3. Recreate trigger as BEFORE (need BEFORE to modify NEW)
DROP TRIGGER IF EXISTS trg_application_stage_change ON applications;
CREATE TRIGGER trg_application_stage_change
    BEFORE INSERT OR UPDATE OF stage ON applications
    FOR EACH ROW
    EXECUTE FUNCTION log_application_stage_change();

-- 4. Backfill: for existing rejected applications, infer from stage history
-- If they have a history row for screening/interview before rejected, use that
-- Otherwise assume resume rejection
UPDATE applications a
SET rejected_after_stage = COALESCE(
    (
        SELECT h.stage
        FROM application_stage_history h
        WHERE h.application_id = a.id
          AND h.stage NOT IN ('rejected', 'saved')
        ORDER BY h.entered_at DESC
        LIMIT 1
    ),
    'applied'
)
WHERE a.stage = 'rejected'
  AND a.rejected_after_stage IS NULL;
