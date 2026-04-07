ALTER TABLE apply_queue
  ADD COLUMN IF NOT EXISTS submit_method TEXT DEFAULT 'api'
    CHECK (submit_method IN ('api', 'browser'));
