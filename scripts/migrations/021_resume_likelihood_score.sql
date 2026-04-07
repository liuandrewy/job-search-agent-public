-- Add resume_likelihood_score to jobs table
-- Measures "how likely am I to get this?" (1-10) vs resume_fit_score which measures "how much do I want this?"
-- Existing scored jobs get NULL until rescored with the updated prompt.

ALTER TABLE jobs ADD COLUMN IF NOT EXISTS resume_likelihood_score INTEGER;

-- Notify PostgREST to pick up schema changes
NOTIFY pgrst, 'reload schema';
