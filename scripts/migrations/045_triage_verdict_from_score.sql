-- Compute triage_verdict from resume_fit_score: >= 6 is PASS, < 6 is FAIL
-- This makes triage_verdict the canonical pass/fail field for display.

-- 1. Backfill triage_verdict for all scored jobs
UPDATE jobs
SET triage_verdict = CASE
    WHEN resume_fit_score >= 6 THEN 'PASS'
    ELSE 'FAIL'
END
WHERE resume_fit_score IS NOT NULL
  AND (triage_verdict IS NULL OR triage_verdict != CASE WHEN resume_fit_score >= 6 THEN 'PASS' ELSE 'FAIL' END);

-- 2. Trigger: auto-set triage_verdict whenever resume_fit_score changes
CREATE OR REPLACE FUNCTION set_triage_verdict_from_score()
RETURNS TRIGGER AS $$
BEGIN
    IF NEW.resume_fit_score IS NOT NULL THEN
        NEW.triage_verdict := CASE
            WHEN NEW.resume_fit_score >= 6 THEN 'PASS'
            ELSE 'FAIL'
        END;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_set_triage_verdict ON jobs;
CREATE TRIGGER trg_set_triage_verdict
    BEFORE INSERT OR UPDATE OF resume_fit_score ON jobs
    FOR EACH ROW
    EXECUTE FUNCTION set_triage_verdict_from_score();
