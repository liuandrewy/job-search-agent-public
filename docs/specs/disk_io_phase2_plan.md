# Disk IO Optimization Plan — Phase 2

## Current State (after Phase 1 fixes)

Phase 1 addressed: batched data_cleanup, targeted link_run_raw_to_canonical, batched mark_title_duplicates, batched update_zero_result_streaks, explicit SELECT columns, cached analytics routes, batched enrich UPDATEs.

This plan covers the remaining hotspots in three flows: **main pipeline**, **deepseek grade (resume scoring)**, and **kimi judge**.

---

## Flow 1: Main Pipeline (runs 18×/day across 3 Railway services)

### Hotspot A: `_carry_forward_fields` — 3 DB calls per fuzzy dedup pair
**File:** `src/storage/supabase_client.py:1378-1462`
**Pattern:** For each fuzzy-dedup donor→primary pair: 2 SELECT (fetch primary + donor) + 1 UPDATE.
**Frequency:** Variable — 0-50 pairs per run, so 0-150 DB calls.
**Fix:** Pre-fetch all primary + donor rows in a single batched `IN()` query before the loop, then merge in-memory and batch-write the updates.
**Impact:** 🟡 Medium — Reduces ~150 calls to ~3 calls on worst-case runs. Average runs see 0-10 pairs so savings are moderate.

### Hotspot B: `_fetch_eligible_jobs` full table scans in kimi (shared concern)
Covered under Flow 3 below.

### Hotspot C: Per-company `upsert_company` in discovery phases
**Files:** `src/discovery/builtin.py`, `src/discovery/yc_companies.py`, `src/utils/token_extractor.py`
**Pattern:** Individual `upsert_company()` calls for each newly discovered company token.
**Frequency:** 0-20 individual upserts per run.
**Fix:** Collect all new company records, then batch-upsert at end of discovery.
**Impact:** 🟢 Low — Only 0-20 calls, already idempotent upserts. Low priority.

### Hotspot D: `get_active_companies` called 3-4× per pipeline
**Files:** `supabase_client.py:183`, `builtin.py:549`, `yc_companies.py:358`, `token_extractor.py:141`
**Pattern:** Full `companies` table read done separately by main pipeline, BuiltIn discovery, YC discovery, and token extraction.
**Fix:** Pass the already-fetched companies list into discovery functions instead of re-querying.
**Impact:** 🟢 Low — 3 extra reads of a small table (~500 rows). Cheap but wasteful.

---

## Flow 2: Deepseek Grade / Resume Scoring (manual, ~1-5× per day)

### Hotspot E: Per-job UPDATE after LLM scoring — 50 individual writes per run
**File:** `dashboard/src/app/api/resume-match/run/route.ts:230-245`
**Pattern:** Each of 50 jobs gets an individual `UPDATE jobs SET resume_fit_score=... WHERE id=?` immediately after LLM returns.
**Frequency:** 50 writes per scoring run (PER_RUN_LIMIT=50), up to 5 runs/day = 250 writes/day.
**Fix:** Buffer scored results in memory. After each concurrency batch of 5 LLM calls completes, flush the 5 results as a single batch upsert. Keeps streaming progress updates while reducing writes from 50→10.
**Impact:** 🔴 High — 50→10 writes per run. This is the single biggest write hotspot in scoring. With auto-continue runs, could be 250→50 writes/day.

### Hotspot F: Two redundant COUNT queries at start
**File:** `dashboard/src/app/api/resume-match/run/route.ts:322-338`
**Pattern:** Two separate COUNT queries on `jobs` table (unscored count + no-description count) before fetching.
**Fix:** Combine into the job fetch query itself — fetch with limit 50, and use a single `head: true` count for remaining.
**Impact:** 🟢 Low — 2 reads saved per run (counts are cheap with `head: true`).

---

## Flow 3: Kimi Blind Judge (manual, ~1-3× per week)

### Hotspot G: Full table scan of `requirement_matches` to find eligible jobs
**File:** `scripts/kimi_judge.py:332-342`
**Pattern:** Paginates through ENTIRE `requirement_matches` table (1000 rows/page) just to collect job_ids and compute coverage scores.
**Frequency:** 1-5 paginated reads per judge run (grows with table size).
**Fix:** Create a DB view or RPC `eligible_judge_candidates` that does the coverage computation and filtering server-side, returning only qualifying job_ids. Alternatively, add a `coverage_score` column to `requirement_matches` (computed on write) so we can filter with `WHERE coverage_score >= min_coverage`.
**Impact:** 🟡 Medium — Eliminates full table scan of requirement_matches (~2000+ rows). But only runs 1-3×/week.

### Hotspot H: Full table scan of `judge_reviews` to find already-judged jobs
**File:** `scripts/kimi_judge.py:362-373`
**Pattern:** Paginates through ENTIRE `judge_reviews` table just to collect job_ids for exclusion.
**Fix:** Use a single `SELECT DISTINCT job_id FROM judge_reviews` (no pagination needed if using an RPC). Or combine with Hotspot G into one server-side query that returns eligible-and-not-yet-judged job_ids.
**Impact:** 🟢 Low — Table is small now (~500 rows), but grows over time.

### Hotspot I: Per-job UPSERT to `judge_reviews` — no batching
**File:** `scripts/kimi_judge.py:256`
**Pattern:** After each Kimi LLM call returns, immediately upserts 1 row to `judge_reviews`.
**Frequency:** 100-500 writes per judge run.
**Fix:** Buffer results and flush every 10-25 reviews as a batch upsert. Since Kimi calls take 5-15s each, there's natural latency to accumulate a buffer.
**Impact:** 🟡 Medium — 100-500→10-50 writes per run. But runs infrequently (1-3×/week).

### Hotspot J: `_fetch_unscored_eligible_jobs` triple full-table scan
**File:** `scripts/kimi_judge.py:260-322`
**Pattern:** In `--unscored` mode, paginates through ALL of: `requirement_matches` (all job_ids), `judge_reviews` (all job_ids), AND `jobs` (all passing rows). Three full table scans to compute set differences.
**Fix:** Single RPC that does `SELECT j.id FROM jobs j WHERE ... AND j.id NOT IN (SELECT job_id FROM requirement_matches) AND j.id NOT IN (SELECT job_id FROM judge_reviews)`.
**Impact:** 🟡 Medium — Eliminates 3 full scans, but `--unscored` mode is rarely used.

---

## Flow 4: Dashboard Page Loads (continuous, per user session)

### Hotspot K: JD Match page `SELECT *` on `requirement_matches` and `judge_reviews`
**File:** `dashboard/src/app/jd-match/page.tsx:134-135`
**Pattern:** `select('*')` on both tables for chunked job_id batches. `judge_reviews` has large text fields (`thinking_trace`, `narrative_fit`, `hiring_manager_reaction`) and `requirement_matches` has large JSON (`grades` array).
**Fix:** Replace `select('*')` with explicit column lists excluding large text fields that aren't needed for the list view. Load full details on-demand when modal opens.
**Impact:** 🟡 Medium — Reduces bandwidth significantly per page load (large JSONB fields skipped). Affects every JD-match page load.

### Hotspot L: `resume-match/page.tsx` — 11 count queries on every filter change
**File:** `dashboard/src/app/resume-match/page.tsx:50-82`
**Pattern:** 11 separate COUNT queries in parallel on page load.
**Fix:** Combine into a single RPC that returns all counts in one call. Or cache client-side for 60 seconds.
**Impact:** 🟡 Medium — 11→1 reads per page load/filter change. Affects active dashboard usage.

---

## Priority-Ranked Implementation Plan

| Priority | Hotspot | Fix | Writes Saved/Run | Reads Saved/Run | Effort |
|----------|---------|-----|-------------------|-----------------|--------|
| **P0** | E — Resume scoring per-job writes | Batch upsert every 5 scores | 40/run (×5/day = 200/day) | — | Small |
| **P1** | A — carry_forward_fields | Pre-fetch + batch write | 0-150/run (×18/day) | 0-100/run | Medium |
| **P1** | K — JD-match SELECT * | Explicit columns | — | Bandwidth reduction every load | Small |
| **P2** | G+H+J — Kimi eligibility scans | Server-side RPC | — | 3-10 full scans/run | Medium |
| **P2** | I — Kimi per-job writes | Batch upsert every 25 | 75-475/run (×1-3/week) | — | Small |
| **P2** | L — resume-match 11 counts | Single RPC or client cache | — | 10/page load | Medium |
| **P3** | D — companies re-queried 3-4× | Pass-through argument | — | 3/run (×18/day = 54/day) | Small |
| **P3** | C — per-company upserts | Batch discovery upserts | 0-20/run | — | Small |
| **P3** | F — redundant count queries | Combine with fetch | — | 2/run | Trivial |

---

## Estimated Total Impact

**Writes reduced:**
- Resume scoring: ~200/day → ~50/day
- Pipeline carry-forward: ~0-2700/day → ~0-54/day (worst case)
- Kimi judge: ~100-500/week → ~10-50/week

**Reads reduced:**
- Kimi eligibility: 3-10 full scans → 1 RPC per run
- JD-match page: ~50% bandwidth reduction per load
- Resume-match page: 11→1 count queries per load
- Pipeline companies: 54 redundant reads/day eliminated
