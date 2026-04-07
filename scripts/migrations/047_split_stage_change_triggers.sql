-- Fix: Split application stage change into BEFORE + AFTER triggers.
--
-- The trigger was BEFORE INSERT, but the function tried to INSERT into
-- application_stage_history (which has FK → applications.id). Since the
-- application row doesn't exist yet in a BEFORE trigger, the FK check fails
-- with error 23503. Fix: BEFORE trigger only mutates NEW fields; AFTER
-- trigger writes to application_stage_history.

-- 1. BEFORE trigger: only mutate NEW row fields (rejected_after_stage)
CREATE OR REPLACE FUNCTION set_application_fields()
RETURNS TRIGGER AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        -- If inserted directly as rejected, mark as rejected after application
        IF NEW.stage IN ('rejected_app', 'rejected_interview') THEN
            NEW.rejected_after_stage := 'applied';
        END IF;
        RETURN NEW;
    END IF;

    IF TG_OP = 'UPDATE' AND OLD.stage IS DISTINCT FROM NEW.stage THEN
        -- Auto-set rejected_after_stage when entering a rejection stage
        IF NEW.stage IN ('rejected_app', 'rejected_interview') THEN
            NEW.rejected_after_stage := OLD.stage;
        END IF;

        -- Clear rejected_after_stage if moving OUT of a rejection stage (e.g., undo)
        IF OLD.stage IN ('rejected_app', 'rejected_interview') AND
           NEW.stage NOT IN ('rejected_app', 'rejected_interview') THEN
            NEW.rejected_after_stage := NULL;
        END IF;
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- 2. AFTER trigger: write to application_stage_history (FK is now satisfied)
CREATE OR REPLACE FUNCTION log_application_stage_history()
RETURNS TRIGGER AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        INSERT INTO application_stage_history (application_id, stage, entered_at)
        VALUES (NEW.id, NEW.stage, COALESCE(NEW.applied_at, now()));
        RETURN NEW;
    END IF;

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

-- 3. Drop the old combined trigger
DROP TRIGGER IF EXISTS trg_application_stage_change ON applications;

-- 4. Create the two new triggers
CREATE TRIGGER trg_application_set_fields
    BEFORE INSERT OR UPDATE OF stage ON applications
    FOR EACH ROW
    EXECUTE FUNCTION set_application_fields();

CREATE TRIGGER trg_application_stage_history
    AFTER INSERT OR UPDATE OF stage ON applications
    FOR EACH ROW
    EXECUTE FUNCTION log_application_stage_history();
