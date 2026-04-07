# Title Dedup Phase Optimization Plan

## Context

Phase 5d (`mark_title_duplicates`) takes ~15 minutes due to ~7,000 sequential RPC calls (Pass 1) and ~1,681 sequential per-company queries (Pass 2), plus unbatched individual UPDATE calls. This causes the pipeline to timeout at 20 minutes, skipping Phase 5e (enrichment) every run. Goal: reduce Phase 5d from ~15 minutes to under 1 minute.

## Critical Files

- `src/storage/supabase_client.py` — `mark_title_duplicates()` (line 1169), `_flush_dedup_updates()` (line 1394), `_carry_forward_fields()` (line 1499)
- `scripts/migrations/054_bulk_title_dedup_rpc.sql` — new migration (3 RPCs)
- `src/processing/fuzzy_dedup_utils.py` — reference for normalization parity
- `tests/unit/test_title_dedup.py` — update mocks for new RPC patterns

## Codex Review Findings (addressed below)

1. **CRITICAL: Abbreviation-expansion gap** — bulk SQL groups by raw `lower(btrim(title))`, so "Sr. Ops Mgr" (count=1) and "Senior Operations Manager" (count=1) would each be excluded by `HAVING count(*) > 1`. Fix: two-tier approach in Pass 1.
2. **CRITICAL: `is_hidden` merge semantics** — must use OR (not AND) in carry-forward RPC. User hide intent must never be lost.
3. **Important: Index claim** — the bulk RPC does a sequential scan (filtered by `duplicate_of IS NULL`), not an index lookup. Still fast (~50-200ms) but not index-driven.
4. **Important: Fallback double-counting** — chunk-level fallback must not re-append to `marked` counter or `carry_forward_pairs`.

## Step 1: Migration — 3 New RPCs

File: `scripts/migrations/054_bulk_title_dedup_rpc.sql`

### RPC 1: `find_all_exact_title_duplicates()`

Returns all non-duplicate jobs that share raw `(lower(btrim(title)), lower(btrim(company_name)))` with at least one other job. This is a full-table scan filtered by `duplicate_of IS NULL` — not index-driven, but fast (~50-200ms for the table size). Returns typically a few hundred to low-thousands rows.

```sql
CREATE OR REPLACE FUNCTION public.find_all_exact_title_duplicates()
RETURNS TABLE (
  id uuid, title text, company_name text, resume_fit_score integer,
  location_bucket text, is_hidden boolean, is_applied boolean,
  application_id uuid, first_seen_at timestamptz, duplicate_of uuid,
  description_full text, title_lower text, company_lower text
) LANGUAGE sql STABLE AS $$
  WITH dup_groups AS (
    SELECT lower(btrim(j.title)) AS t, lower(btrim(j.company_name)) AS c
    FROM public.jobs j WHERE j.duplicate_of IS NULL
    GROUP BY 1, 2 HAVING count(*) > 1
  )
  SELECT j.id, j.title, j.company_name, j.resume_fit_score, j.location_bucket,
         j.is_hidden, j.is_applied, j.application_id, j.first_seen_at,
         j.duplicate_of, j.description_full,
         lower(btrim(j.title)) AS title_lower, lower(btrim(j.company_name)) AS company_lower
  FROM public.jobs j
  INNER JOIN dup_groups dg ON lower(btrim(j.title)) = dg.t AND lower(btrim(j.company_name)) = dg.c
  WHERE j.duplicate_of IS NULL
  ORDER BY dg.c, dg.t, j.first_seen_at;
$$;
```

### RPC 2: `batch_set_duplicate_of(p_updates jsonb)`

Accepts array of `{id, duplicate_of, is_hidden}`. Loops UPDATE per record. No ordering dependencies needed — each UPDATE is independent.

```sql
CREATE OR REPLACE FUNCTION public.batch_set_duplicate_of(p_updates jsonb)
RETURNS integer LANGUAGE plpgsql AS $$
DECLARE
  updated_count integer := 0;
  rec jsonb;
BEGIN
  FOR rec IN SELECT * FROM jsonb_array_elements(p_updates) LOOP
    UPDATE public.jobs SET
      duplicate_of = CASE WHEN rec->>'duplicate_of' = '' THEN NULL ELSE (rec->>'duplicate_of')::uuid END,
      is_hidden = COALESCE((rec->>'is_hidden')::boolean, is_hidden),
      updated_at = now()
    WHERE id = (rec->>'id')::uuid;
    updated_count := updated_count + 1;
  END LOOP;
  RETURN updated_count;
END; $$;
```

### RPC 3: `bulk_carry_forward_fields(p_pairs jsonb)`

Accepts array of `{primary_id, donor_id}`. Merges fields from donor into primary using: COALESCE for nullable fields, GREATEST for scores (with conditional reasoning carry), OR for booleans, LEAST for timestamps.

**`is_hidden` uses OR semantics** — if either primary or donor was hidden, the result is hidden. User hide intent is never lost.

```sql
CREATE OR REPLACE FUNCTION public.bulk_carry_forward_fields(p_pairs jsonb)
RETURNS integer LANGUAGE plpgsql AS $$
DECLARE
  updated_count integer := 0;
  pair jsonb;
  p_id uuid;
  d_id uuid;
BEGIN
  FOR pair IN SELECT * FROM jsonb_array_elements(p_pairs) LOOP
    p_id := (pair->>'primary_id')::uuid;
    d_id := (pair->>'donor_id')::uuid;

    UPDATE public.jobs p SET
      description_full     = COALESCE(p.description_full, d.description_full),
      enriched_at          = COALESCE(p.enriched_at, d.enriched_at),
      salary_min           = COALESCE(p.salary_min, d.salary_min),
      salary_max           = COALESCE(p.salary_max, d.salary_max),
      salary_text          = COALESCE(p.salary_text, d.salary_text),
      location_normalized  = COALESCE(p.location_normalized, d.location_normalized),
      location_bucket      = COALESCE(p.location_bucket, d.location_bucket),
      triage_verdict       = COALESCE(p.triage_verdict, d.triage_verdict),
      triage_fail_reason   = COALESCE(p.triage_fail_reason, d.triage_fail_reason),
      triage_run_at        = COALESCE(p.triage_run_at, d.triage_run_at),
      jd_requirements      = COALESCE(p.jd_requirements, d.jd_requirements),
      -- Score + reasoning carried atomically: take donor's if higher
      resume_fit_score     = GREATEST(COALESCE(p.resume_fit_score, 0), COALESCE(d.resume_fit_score, 0)),
      resume_fit_reasoning = CASE
        WHEN COALESCE(d.resume_fit_score, 0) > COALESCE(p.resume_fit_score, 0) THEN d.resume_fit_reasoning
        ELSE COALESCE(p.resume_fit_reasoning, d.resume_fit_reasoning)
      END,
      resume_scored_at     = CASE
        WHEN COALESCE(d.resume_fit_score, 0) > COALESCE(p.resume_fit_score, 0) THEN d.resume_scored_at
        ELSE COALESCE(p.resume_scored_at, d.resume_scored_at)
      END,
      -- Boolean OR: preserve user intent
      is_applied           = COALESCE(p.is_applied, false) OR COALESCE(d.is_applied, false),
      application_id       = COALESCE(p.application_id, d.application_id),
      flagged_for_rescore  = COALESCE(p.flagged_for_rescore, false) OR COALESCE(d.flagged_for_rescore, false),
      is_hidden            = COALESCE(p.is_hidden, false) OR COALESCE(d.is_hidden, false),
      -- Timestamps
      first_seen_at        = LEAST(p.first_seen_at, d.first_seen_at),
      updated_at           = now()
    FROM public.jobs d
    WHERE p.id = p_id AND d.id = d_id;

    updated_count := updated_count + 1;
  END LOOP;
  RETURN updated_count;
END; $$;
```

## Step 2: Rewrite Pass 1 (Exact Dedup) — Two-Tier Approach

The key insight from Codex review: the bulk RPC only catches groups where the **raw** `lower(btrim(title))` has count > 1. Abbreviation variants (e.g., "Sr." vs "Senior") have count=1 each at the raw level and would be missed.

**Fix: two-tier approach.**

### Tier 1: Bulk RPC for raw-title duplicates (handles ~95% of groups)
1. Call `find_all_exact_title_duplicates()` — 1 RPC, returns all raw-title dup groups
2. Group in Python by `(title_lower, company_lower)` from SQL result (raw grouping)
3. Filter to groups overlapping this run's input pairs
4. Run `_elect_dedup_primary()` + build updates

### Tier 2: Per-group RPC for abbreviation-variant groups only (~5% of groups)
1. Build the `fuzzy_groups` dict as before: key = `(_normalize_title_for_dedup(title), company_lower)`, value = set of raw title variants
2. Identify groups where `len(raw_titles) > 1` — these have abbreviation variants that Tier 1 can't catch
3. Also identify groups where the normalized key appeared in Tier 1 results (already handled) — skip those
4. Only for the remaining unhandled multi-variant groups, run the old per-group RPC loop

This preserves full abbreviation-expansion dedup while eliminating ~95% of RPC calls.

## Step 3: Rewrite `_flush_dedup_updates()`

Replace individual `.update().eq('id').execute()` calls with `batch_set_duplicate_of` RPC:
- Chunk at 200 records per RPC call
- Fallback: **per-chunk** (not per-batch) — if chunk N fails, fall back to individual updates for that chunk only
- Track `marked` count before flush — don't re-count on fallback

## Step 4: Parallelize Pass 2 (Fuzzy Dedup)

Replace sequential `for company in companies` loop with `ThreadPoolExecutor(max_workers=8)`:
- Each worker fetches one company's candidates from DB
- Collect all results into a dict
- Then run fuzzy matching single-threaded (unchanged logic)
- Pattern: matches existing `_fetch_provider_parallel` in `main.py`

## Step 5: Batch Carry-Forward

Replace per-pair `_carry_forward_fields()` loop with `bulk_carry_forward_fields` RPC:
- Chunk at 100 pairs per RPC call
- Fallback: per-chunk to old `_carry_forward_fields()` method
- Keep old method as private fallback (don't delete)

## Expected Performance

| Component | Before | After |
|-----------|--------|-------|
| Pass 1 Tier 1: bulk fetch | ~6,500 RPCs = 550s | 1 RPC ~0.2s |
| Pass 1 Tier 2: abbrev variants | ~500 RPCs = 50s | ~500 RPCs = 50s (unchanged) |
| Pass 1: flush updates | ~1000 UPDATEs = 100s | 5 batch RPCs ~2s |
| Pass 2: fetch per-company | 1681 sequential = 180s | 8 workers ~12s |
| Pass 2: fuzzy match (CPU) | ~5s | ~5s (unchanged) |
| Pass 2: flush + carry-forward | ~50s | ~2s |
| **Total Phase 5d** | **~935s (15.5 min)** | **~71s (~1.2 min)** |

Note: Tier 2 abbreviation groups still use sequential RPCs (~50s). This could be parallelized later but is not worth the complexity now — it's already within the 1-minute target delta.

## Execution Order

1. Create + deploy migration 054 (non-destructive, additive only)
2. Rewrite `_flush_dedup_updates()` to use batch RPC (with per-chunk fallback)
3. Rewrite Pass 1 with two-tier approach
4. Parallelize Pass 2 queries with ThreadPoolExecutor
5. Batch carry-forward with `bulk_carry_forward_fields` RPC
6. Update unit tests — mock new RPCs, test fallback paths

All steps include fallback to old behavior if RPCs aren't deployed yet.

## Verification

1. Run `py -m pytest tests/unit/test_title_dedup.py -v` after each step
2. Run full pipeline `py -m src.main` — verify Phase 5d completes in <90s
3. Verify pipeline finishes all phases including 5e (enrichment) within 20-min budget
4. Spot-check `duplicate_of` values in Supabase match expected election logic
5. Verify `is_hidden=true` jobs are never un-hidden by dedup (OR semantics check)
