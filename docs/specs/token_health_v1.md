# PRD: ATS Token Health Monitoring

**Status:** Draft
**Date:** 2026-02-06

---

## Problem

The pipeline stores ATS tokens (Greenhouse slugs, Lever tokens, etc.) for ~267 active companies. Some tokens are wrong — they resolve to a different company entirely (e.g. `motive` → a Denver marketing agency instead of the fleet IoT company). Others go stale over time as companies rebrand, change ATS providers, or shut down boards. There is currently no way to detect these problems. Bad tokens silently waste API calls and miss real jobs.

## Solution

Two complementary detection mechanisms, surfaced through the existing pipeline errors page on the dashboard.

### Mechanism 1: Token Audit Script (manual)

A standalone script that validates every active Greenhouse company's token against the Greenhouse board metadata API.

**How it works:**

1. For each active company where `ats_provider = 'greenhouse'` (~155 companies):
   - Call `GET https://boards-api.greenhouse.io/v1/boards/{token}` — returns `{ "name": "Actual Company Name", ... }`
   - Fuzzy-match the returned `name` against the stored `companies.name`
   - If match score is below threshold → flag as **token_mismatch**
   - If HTTP 404 → flag as **token_dead**
2. Write results to `pipeline_errors` with a new error source `token_audit`

**Scope:** Greenhouse only (90% of companies). Lever, Ashby, and Workday are covered by Mechanism 2.

**Trigger:** Manual — run locally via `py -m scripts.audit_tokens` or from a dashboard button (see Dashboard section).

### Mechanism 2: Zero-Result Detection (automatic)

A lightweight check that runs at the end of each pipeline run, inside the existing pipeline.

**How it works:**

1. After discovery, for each company that was scraped this run:
   - Count how many jobs from that company passed title filtering
   - If zero passed: increment a per-company counter (stored in DB)
   - If any passed: reset the counter to 0
2. When a company hits **3 consecutive runs** with zero relevant jobs, write a `pipeline_errors` row with source `token_health` and type `zero_result_streak`
3. Only flag once per streak (don't re-flag every run after the 3rd)

**Scope:** All ATS providers (Greenhouse, Lever, Ashby, Workday).

**Note:** This catches two problems: wrong-company tokens (like Motive) and dead/stale tokens. It won't distinguish between them — the audit script or manual investigation does that.

## Data Model

### New column on `companies`

```sql
ALTER TABLE companies ADD COLUMN zero_result_streak INTEGER NOT NULL DEFAULT 0;
```

Tracks consecutive runs where a company yielded zero jobs passing title filters. Reset to 0 when any job passes.

### Error rows in `pipeline_errors`

No schema changes. Use existing columns:

| Field | Token Audit | Zero-Result |
|-------|-------------|-------------|
| `source` | `token_audit` | `token_health` |
| `error_type` | `token_mismatch` or `token_dead` | `zero_result_streak` |
| `message` | `Board name "XYZ Agency" does not match company "Motive"` | `3 consecutive runs with 0 relevant jobs` |
| `details` (JSONB) | `{ "company_id": "...", "token": "motive", "board_name": "XYZ Agency", "match_score": 0.12 }` | `{ "company_id": "...", "token": "motive", "streak": 3, "provider": "greenhouse" }` |

## Dashboard: Errors Page Changes

### Token Health Summary Card

Add a summary card at the top of the existing errors page showing aggregate token health:

```
Token Health
─────────────
12 mismatched tokens  ·  5 dead tokens  ·  8 zero-result streaks
[Run Audit]
```

- **Mismatched tokens:** Count of `token_audit` / `token_mismatch` errors (from most recent audit)
- **Dead tokens:** Count of `token_audit` / `token_dead` errors
- **Zero-result streaks:** Count of companies where `zero_result_streak >= 3`
- **[Run Audit] button:** Fires the token audit script via a new API route

### Token Health Detail Table

Below the summary card (or as a tab/filter on the existing errors table), show a table of flagged companies:

| Company | Provider | Token | Issue | Board Name | Streak | Actions |
|---------|----------|-------|-------|------------|--------|---------|
| Motive | greenhouse | `motive` | Mismatch | XYZ Agency | — | [Deactivate] |
| Acme Corp | lever | `acme` | Dead (404) | — | — | [Deactivate] |
| FooCo | greenhouse | `fooco` | Zero-result | — | 5 | [Deactivate] |

- **[Deactivate] button:** Sets `companies.is_active = false` for that company. Stops scraping on next run.
- Sorted by issue severity: mismatch → dead → zero-result

### API Routes

| Route | Method | Purpose |
|-------|--------|---------|
| `/api/token-health` | GET | Returns summary counts + detail rows |
| `/api/token-health/audit` | POST | Triggers the audit script, returns results |
| `/api/token-health/deactivate` | POST | Sets `is_active = false` for a company ID |

## Audit Script

**Location:** `scripts/audit_tokens.py`

**Behavior:**

1. Fetch all active Greenhouse companies from Supabase
2. For each, call `GET boards-api.greenhouse.io/v1/boards/{token}`
3. Fuzzy-match board `name` vs stored `name` (token-based overlap or Levenshtein ratio)
4. Match threshold: **0.4** (deliberately lenient — "GoMotive" vs "Motive" should pass, "XYZ Agency" vs "Motive" should fail)
5. Write mismatch/dead results to `pipeline_errors`
6. Clear previous `token_audit` errors before writing new ones (each audit is a full refresh)
7. Print summary to stdout

**Rate limiting:** 100ms delay between API calls (~15 seconds total for 155 companies).

## Pipeline Changes

**File:** `src/main.py`

After the discovery + filtering phases, before storage:

1. Build a map of `company_token → count_of_filtered_jobs` from the current run
2. For each active company that was scraped:
   - If count > 0: `UPDATE companies SET zero_result_streak = 0 WHERE id = ?`
   - If count = 0: `UPDATE companies SET zero_result_streak = zero_result_streak + 1 WHERE id = ?`
3. For any company where `zero_result_streak` just hit 3: insert a `pipeline_errors` row

**Performance:** One bulk query to update streaks. Negligible overhead.

## Out of Scope

- Auto-correcting tokens (suggesting the right token) — manual investigation for now
- Lever/Ashby/Workday board metadata validation — covered by zero-result detection
- Email/Slack notifications for bad tokens
- Historical trend of token health over time

## File Summary

| File | Action |
|------|--------|
| `scripts/audit_tokens.py` | **Create** — Greenhouse token audit script |
| `src/main.py` | **Edit** — add zero-result streak tracking after filtering |
| `src/storage/supabase_client.py` | **Edit** — add `update_zero_result_streak()`, `reset_zero_result_streak()` methods |
| `scripts/migration_token_health.sql` | **Create** — add `zero_result_streak` column |
| `dashboard/src/app/api/token-health/route.ts` | **Create** — GET summary + detail |
| `dashboard/src/app/api/token-health/audit/route.ts` | **Create** — POST trigger audit |
| `dashboard/src/app/api/token-health/deactivate/route.ts` | **Create** — POST deactivate company |
| `dashboard/src/app/errors/page.tsx` (or equivalent) | **Edit** — add token health card + table |
| `tests/unit/test_audit_tokens.py` | **Create** — unit tests |
