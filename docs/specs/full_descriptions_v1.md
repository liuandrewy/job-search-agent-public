# PRD: Full Job Descriptions

**Status:** Draft
**Date:** 2026-02-06

---

## Problem

The pipeline currently stores only a 500-character plaintext snippet of each job description. This causes two problems:

1. **Poor scoring accuracy.** The LLM sees title + company + location + one paragraph of text. It can't evaluate seniority requirements, responsibilities, or team scope — the signals that distinguish HIGH from MEDIUM fit.
2. **No description in the dashboard.** When you click a job in the detail modal, you see a truncated snippet and have to click "View Job Posting" to read the actual JD on the ATS site. This breaks the review flow.

## Solution

Store the full HTML job description alongside the snippet. Use it for both LLM scoring and dashboard display.

---

## Schema Changes

### `jobs` table

Add two columns:

| Column | Type | Default | Description |
|--------|------|---------|-------------|
| `description_full` | `TEXT` | `NULL` | Full job description (HTML for Greenhouse/Lever/Ashby/BuiltIn, plaintext for Workday) |
| `enriched_at` | `TIMESTAMPTZ` | `NULL` | When the full description was populated (NULL = not yet enriched) |

> Note: The TypeScript types (`Job.description_full`, `Job.enriched_at`) and the detail modal (`job.description_full || job.description_snippet`) already reference these fields — they just need the DB column to exist.

---

## Pipeline Changes

### 1. Store full descriptions on ingest (all sources)

During dedup/upsert, pass through `description_html` from the scrapers as `description_full`:

| Source | Field available | Action |
|--------|----------------|--------|
| Greenhouse | `content` (full HTML via `?content=true`) | Store as `description_full` |
| Lever | `description` (full HTML) | Store as `description_full` |
| Ashby | `description` (HTML) or `descriptionPlain` | Store HTML as `description_full` |
| BuiltIn | `description` (HTML, when available) | Store as `description_full` |
| Workday | Not in list API | See "Workday detail fetch" below |

**Where to change:** `upsert_job()` in `supabase_client.py` — add `description_full` to the data dict, sourced from `job_data.get('description_html', '')`.

### 2. Workday per-job detail fetch

Workday's list API (`/wday/cxs/{tenant}/{site}/jobs`) returns titles and metadata but no descriptions. Add a second pass after the list fetch:

- For each Workday job that survives title filtering, fetch the individual job detail endpoint
- URL pattern: `https://{tenant}.wd{N}.myworkdayjobs.com/wday/cxs/{tenant}/{site}{jobPath}` (the `externalPath` field from the list response)
- Extract the `jobPostingInfo.jobDescription` field (HTML string)
- Store as `description_full` on the canonical job

**Rate limiting:** 0.2s between requests (matching existing Workday pagination delay).

**Scope:** Only fetch details for jobs that pass title filtering to minimize API calls. This means the detail fetch happens after Phase 4 (filtering), not during Phase 1 (discovery).

### 3. LLM scoring uses full description

In `score_jobs_batch()` (`src/llm/client.py`):

- Change the snippet source from `job.get('description_snippet', '')[:800]` to `job.get('description_full') or job.get('description_snippet', '')`
- Remove the `[:800]` truncation — Gemini Flash 2.0 has a 1M token context window
- Consider a reasonable cap (e.g., 5,000 chars) to keep batch prompts manageable and avoid including boilerplate legal/EEO text at the end of long JDs

---

## Backfill Strategy

### Phase A: Extract from `raw_jobs.raw_data` (fast, free)

Many raw_jobs already have the full description cached in the `raw_data` JSONB column:

- Greenhouse: `raw_data->'content'`
- Lever: `raw_data->'description'` or `raw_data->'descriptionPlain'`
- Ashby: `raw_data->'description'`

Write a backfill script that:
1. Queries `jobs` where `description_full IS NULL`
2. Joins to `raw_jobs` via URL matching or `job_sources`
3. Extracts the HTML description from `raw_data`
4. Updates `jobs.description_full` and `jobs.enriched_at`

### Phase B: Re-fetch from ATS APIs (for gaps)

For jobs not covered by Phase A (raw_data missing or empty):
1. Group remaining un-enriched jobs by source + company_token
2. For Greenhouse: `GET /v1/boards/{token}/jobs/{id}?content=true`
3. For Lever: `GET /v0/postings/{token}/{id}`
4. For Ashby: Already have full descriptions in initial fetch
5. Update `description_full` and `enriched_at`

**Backfill is a one-time script**, not part of the recurring pipeline. Run manually or via a dashboard button.

---

## Dashboard Changes

### Job detail modal (`job-detail-modal.tsx`)

The modal already has the wiring (line 175: `job.description_full || job.description_snippet`), but currently strips all HTML via `cleanHtml()`.

**Change:** Render `description_full` as sanitized HTML instead of stripped plaintext.

- Use `dangerouslySetInnerHTML` with a sanitization step (DOMPurify or a simple allowlist)
- Allowed tags: `h1-h6`, `p`, `ul`, `ol`, `li`, `strong`, `em`, `br`, `a`, `div`, `span`
- Strip: `script`, `style`, `iframe`, `img`, `form`, `input`
- Apply Tailwind prose styling (`prose prose-sm`) for readable formatting
- Increase `max-h-48` to `max-h-96` (or remove cap) since full descriptions are worth reading
- Fall back to `cleanHtml(description_snippet)` when `description_full` is null

### Jobs list API

No change needed — the existing `GET /api/jobs` already returns `select('*')`, so `description_full` will be included automatically once the column exists.

**Optimization note:** `description_full` can be large (5-20KB per job). If the jobs list page becomes slow, we can exclude it from the list query and only fetch it when opening the modal via a separate `GET /api/jobs/[id]` endpoint. Defer this until it's actually a problem.

---

## Migration

```sql
-- Add full description and enrichment tracking columns
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS description_full TEXT;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS enriched_at TIMESTAMPTZ;

-- Index for finding un-enriched jobs (backfill queries)
CREATE INDEX IF NOT EXISTS idx_jobs_unenriched
  ON jobs(id) WHERE description_full IS NULL AND fit_category IS NOT NULL;
```

---

## Re-scoring

After backfill, existing jobs will have full descriptions but were scored on 500-char snippets. To improve existing scores:

- Clear `fit_category`, `fit_reasoning`, and `scored_at` for jobs where `description_full IS NOT NULL AND scored_at < enriched_at`
- The next pipeline run's scoring phase will automatically re-score them with the full description

This is optional and can be triggered manually after backfill completes.

---

## Implementation Order

1. **Migration** — Add columns
2. **Pipeline ingest** — Pass `description_html` through `upsert_job()` as `description_full`
3. **Workday detail fetch** — Add per-job fetch for Workday after filtering
4. **LLM scoring** — Use `description_full` in batch scorer
5. **Dashboard** — Render HTML descriptions in modal
6. **Backfill script** — Phase A (raw_data), then Phase B (API re-fetch)
7. **Re-score** — Optional: clear scores on backfilled jobs to trigger re-scoring

---

## Out of Scope

- Full-text search across descriptions (future feature)
- Description diffing between runs (detecting JD changes)
- Storing descriptions in a separate table for normalization
