-- Update the stage change trigger to handle rejected_app/rejected_interview instead of legacy 'rejected'
-- The application code now uses rejected_app and rejected_interview stages.

CREATE OR REPLACE FUNCTION log_application_stage_change()
RETURNS TRIGGER AS $$
BEGIN
    -- On INSERT: record initial stage entry
    IF TG_OP = 'INSERT' THEN
        INSERT INTO application_stage_history (application_id, stage, entered_at)
        VALUES (NEW.id, NEW.stage, COALESCE(NEW.applied_at, now()));

        -- If inserted directly as rejected, mark as rejected after application
        IF NEW.stage IN ('rejected_app', 'rejected_interview') THEN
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
