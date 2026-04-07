-- Migration 055: Prevent self-referential duplicate_of
ALTER TABLE public.jobs ADD CONSTRAINT chk_no_self_ref_duplicate CHECK (duplicate_of IS NULL OR duplicate_of != id);
