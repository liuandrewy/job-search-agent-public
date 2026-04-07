# Auto-Apply v2 Test Plan

**Created:** 2026-03-24
**Covers:** All code changes described in `docs/specs/auto_apply_v2_plan.md`
**Framework:** pytest + unittest.mock (matches existing project patterns)

---

## Overview

This test plan covers the four source files being modified for auto-apply v2:

1. `src/apply/form_prober.py` -- cover letter = always complex
2. `src/apply/job_selector.py` -- strict cross-run company dedup, judge score filter, location filter
3. `src/apply/browser_submitter.py` -- screenshot capture, new result fields
4. `scripts/auto_apply.py` -- new CLI flags, greenhouse-only filtering

Plus integration scenarios that verify correct end-to-end behavior across modules.

---

## 1. form_prober.py Changes

**File under test:** `src/apply/form_prober.py`
**Test file:** `tests/unit/test_form_prober.py`

### 1.1 Existing Test That Must Be Updated

**Test:** `TestGreenhouseProbe.test_optional_cover_letter_is_simple`
- **Current behavior:** Asserts `result.complexity == 'simple'` when cover letter is optional
- **Required change:** After v2, this test must assert `result.complexity == 'complex'` and `result.has_cover_letter is True`
- **Why:** The v2 plan changes the cover letter gate from "only complex if required" to "any cover letter field = complex"

### 1.2 New Tests

#### `test_optional_cover_letter_is_complex`
- **What it tests:** An optional cover letter field now triggers complex classification
- **Setup/mocks:** Patch `requests.get` to return Greenhouse JSON with an optional `Cover Letter` field (`required: False`)
- **Expected behavior:** `result.complexity == 'complex'`, `result.has_cover_letter is True`
- **Note:** This effectively replaces the semantics of `test_optional_cover_letter_is_simple`

#### `test_optional_cover_letter_early_return`
- **What it tests:** The prober returns immediately upon encountering a cover letter field (does not continue processing other questions)
- **Setup/mocks:** Patch `requests.get` to return JSON with an optional cover letter followed by a required custom long_text question
- **Expected behavior:** `result.complexity == 'complex'`, `result.has_cover_letter is True`, `result.has_free_response is False` (never reached the long_text question)

#### `test_cover_letter_case_insensitive`
- **What it tests:** Label matching for "cover letter" is case-insensitive (e.g., "COVER LETTER", "Cover letter Upload")
- **Setup/mocks:** Patch `requests.get` with label `"COVER LETTER"`, `required: False`
- **Expected behavior:** `result.complexity == 'complex'`, `result.has_cover_letter is True`

#### `test_lever_optional_cover_letter_is_complex`
- **What it tests:** Lever prober also treats optional cover letter as complex (if Lever changes are in scope)
- **Setup/mocks:** Patch `requests.get` to return Lever HTML with an optional cover letter file input (no `required` attribute)
- **Expected behavior:** `result.complexity == 'complex'`, `result.has_cover_letter is True`
- **Note:** The v2 plan only shows the Greenhouse code change. Check if Lever prober needs the same change. If Lever is deferred (plan says "Greenhouse only for now"), mark this test as pending/xfail.

---

## 2. job_selector.py Changes

**File under test:** `src/apply/job_selector.py`
**Test file:** `tests/unit/test_auto_apply.py`

All tests in this section mock the Supabase client (`db`) with `MagicMock` and mock internal helper functions to isolate the unit under test.

### 2.1 Strict Cross-Run Company Dedup

#### `test_company_in_applications_table_skipped`
- **What it tests:** A job whose company already has any row in `applications` (any stage) is excluded, even if not in `apply_queue`
- **Setup/mocks:**
  - Mock `db.client.table('jobs').select(...)` to return 2 jobs: Acme (id=j1) and Beta (id=j2)
  - Mock `_fetch_previously_queued_job_ids` to return `set()` (empty -- no prior queue entries)
  - Mock `_fetch_requirement_matches` to return passing coverage for both
  - NEW mock: a query against `applications` table returns one row for company_name="Acme"
  - Mock `_derive_ats_routing` to return valid routing for both
- **Expected behavior:** Only Beta appears in results; Acme is excluded because it exists in `applications`

#### `test_company_in_apply_queue_skipped`
- **What it tests:** A job whose company already has any row in `apply_queue` (even errored/skipped) is excluded
- **Setup/mocks:**
  - Mock `db.client.table('jobs').select(...)` to return 2 jobs at different companies
  - Mock `_fetch_previously_queued_job_ids` to return the job_id set that includes both -- but critically, also add a *new* helper that checks company names across apply_queue, not just job IDs
  - OR: mock `apply_queue` query to return rows with company names matching one of the jobs
- **Expected behavior:** The job at the already-attempted company is excluded
- **Note:** The current `_fetch_previously_queued_job_ids` only checks job IDs. The v2 plan says dedup is by *company name*. A new helper `_fetch_previously_applied_companies` may be needed, and this test verifies it.

#### `test_company_dedup_case_insensitive`
- **What it tests:** Company name matching is case-insensitive ("DoorDash" matches "doordash" in applications)
- **Setup/mocks:** Mock `applications` to contain "DoorDash", eligible job has company_name="doordash"
- **Expected behavior:** Job is excluded

#### `test_company_dedup_trims_whitespace`
- **What it tests:** Leading/trailing whitespace in company names does not break dedup
- **Setup/mocks:** Mock `applications` to contain " Acme ", eligible job has company_name="Acme"
- **Expected behavior:** Job is excluded

### 2.2 Judge Score Filtering

#### `test_job_without_judge_review_skipped`
- **What it tests:** A job with no entry in `judge_reviews` is excluded, even if it has high coverage
- **Setup/mocks:**
  - Mock `db.client.table('jobs').select(...)` to return 2 jobs
  - Mock `_fetch_requirement_matches` to return high coverage for both
  - Mock a new `_fetch_judge_reviews` helper to return a review for job j1 but not j2
- **Expected behavior:** Only j1 (with judge review) appears in results

#### `test_judge_verdict_strong_fit_passes`
- **What it tests:** Job with `verdict='strong_fit'` passes the judge filter when min_judge_score='good_fit'
- **Setup/mocks:** Mock `judge_reviews` to return `verdict='strong_fit'` for the job
- **Expected behavior:** Job is included

#### `test_judge_verdict_marginal_filtered_at_good_fit`
- **What it tests:** Job with `verdict='marginal'` is excluded when min_judge_score='good_fit'
- **Setup/mocks:** Mock `judge_reviews` to return `verdict='marginal'`
- **Expected behavior:** Job is excluded
- **Note:** Requires a verdict ordering/comparison function. Expected ordering: `strong_fit > good_fit > marginal > poor_fit`

#### `test_judge_verdict_poor_fit_always_filtered`
- **What it tests:** Job with `verdict='poor_fit'` is excluded at any reasonable threshold
- **Setup/mocks:** Mock `judge_reviews` to return `verdict='poor_fit'`
- **Expected behavior:** Job is excluded

#### `test_judge_verdict_ordering`
- **What it tests:** The verdict comparison logic correctly ranks all four verdicts
- **Setup/mocks:** Pure unit test on the ordering function/mapping
- **Expected behavior:** `strong_fit > good_fit > marginal > poor_fit` (can be tested as integer mapping or comparison function)

### 2.3 Location Bucket Filtering

#### `test_location_filter_sf_only`
- **What it tests:** When `location_buckets=['sf']` is passed, only SF-bucketed jobs are returned
- **Setup/mocks:**
  - Mock jobs to return 3 jobs with `location_bucket` values: 'sf', 'ny', 'remote'
  - Pass `location_buckets=['sf']` to `fetch_eligible_jobs`
- **Expected behavior:** Only the SF job is returned

#### `test_location_filter_multiple_buckets`
- **What it tests:** Multiple location buckets (e.g., `['sf', 'remote']`) are OR-combined
- **Setup/mocks:** Same as above, pass `location_buckets=['sf', 'remote']`
- **Expected behavior:** Both SF and remote jobs returned, NY excluded

#### `test_location_filter_none_returns_all`
- **What it tests:** When no location filter is passed, all jobs are returned (backward compatibility)
- **Setup/mocks:** Do not pass `location_buckets` argument
- **Expected behavior:** All jobs returned (no filtering)

#### `test_location_filter_unknown_bucket_returns_empty`
- **What it tests:** Filtering by a bucket with no matching jobs returns empty list
- **Setup/mocks:** Pass `location_buckets=['seattle']` when no jobs have that bucket
- **Expected behavior:** Empty list returned

---

## 3. browser_submitter.py Changes

**File under test:** `src/apply/browser_submitter.py`
**Test file:** `tests/unit/test_browser_submitter.py`

### 3.1 Screenshot Capture

#### `test_pre_submit_screenshot_taken`
- **What it tests:** Before clicking submit, a screenshot is captured and saved to a file
- **Setup/mocks:**
  - Use `_make_page()` helper (existing pattern)
  - Patch `_submit_single` or test within `_submit_single` by mocking page methods
  - Mock `page.screenshot` as `AsyncMock`
- **Expected behavior:** `page.screenshot` is called at least once before `_click_submit` is invoked. The path argument should include the job identifier.

#### `test_post_submit_screenshot_taken`
- **What it tests:** After clicking submit (and waiting for response), a second screenshot is captured
- **Setup/mocks:** Same as above, but verify screenshot is called after the submit click and success detection
- **Expected behavior:** `page.screenshot` is called at least twice total (pre + post). The post-submit screenshot captures the confirmation or error page.

#### `test_screenshot_failure_does_not_block_submission`
- **What it tests:** If `page.screenshot` raises an exception, the submission flow continues without crashing
- **Setup/mocks:** Mock `page.screenshot` to raise `Exception("screenshot failed")`
- **Expected behavior:** `_submit_single` completes (returns a result), no exception propagated. The error is logged but does not affect `success` field.

#### `test_screenshot_path_includes_job_identifier`
- **What it tests:** Screenshot filenames include the queue_item_id or company/job info for traceability
- **Setup/mocks:** Mock page and check the `path` argument passed to `page.screenshot`
- **Expected behavior:** Path contains something identifiable (e.g., `q1_pre_submit.png` or `acme_analyst_pre.png`)

### 3.2 New BrowserSubmitResult Fields

#### `test_browser_submit_result_screenshot_paths`
- **What it tests:** `BrowserSubmitResult` dataclass has new fields for screenshot paths
- **Setup/mocks:** Direct construction of the dataclass
- **Expected behavior:** Fields like `pre_screenshot_path` and `post_screenshot_path` can be set and read. Default to `None`.

#### `test_browser_submit_result_backward_compatible`
- **What it tests:** Existing code that constructs `BrowserSubmitResult` with only the original fields still works (no required new fields)
- **Setup/mocks:** Construct with `BrowserSubmitResult(success=True, queue_item_id='q1')`
- **Expected behavior:** No error; new fields default to None

### 3.3 Existing Tests to Verify

The following existing tests should continue to pass without modification (no behavioral changes to these paths):

- `TestFillStandardFields` -- unchanged
- `TestUploadResume` -- unchanged
- `TestFillSelectField` -- unchanged
- `TestDetectSuccess` -- unchanged
- `TestDetectGreenhouseCaptcha` -- unchanged
- `TestClickSubmit` -- unchanged
- `TestGetValidationErrors` -- unchanged
- `TestDefaultExtractAutoAnswers` -- unchanged
- `TestFillLinkedin` -- unchanged
- `TestFillAutoAnswers` -- unchanged

Batch tests that may need updating:
- `TestBrowserSubmitBatch.test_batch_captcha_stops_remaining` -- verify new screenshot fields in results do not break assertions
- `TestBrowserSubmitBatch.test_fresh_page_per_job` -- may need to account for additional `page.screenshot` calls

---

## 4. scripts/auto_apply.py Changes

**File under test:** `scripts/auto_apply.py`
**Test file:** `tests/unit/test_auto_apply.py` (add new class or extend)

### 4.1 CLI Flag Parsing

#### `test_parse_min_judge_score_flag`
- **What it tests:** `--min-judge-score good_fit` is parsed correctly
- **Setup/mocks:** Use `argparse.ArgumentParser.parse_args` with `['--min-judge-score', 'good_fit']`
- **Expected behavior:** `args.min_judge_score == 'good_fit'`

#### `test_parse_min_judge_score_default`
- **What it tests:** Default value for `--min-judge-score` when not provided
- **Setup/mocks:** Parse with no judge score flag
- **Expected behavior:** `args.min_judge_score` is None or a sensible default (depends on implementation choice)

#### `test_parse_location_flag_single`
- **What it tests:** `--location sf` is parsed as a list `['sf']`
- **Setup/mocks:** Parse with `['--location', 'sf']`
- **Expected behavior:** `args.location == ['sf']` or `args.location == 'sf'` (comma-split at usage site)

#### `test_parse_location_flag_multiple`
- **What it tests:** `--location sf,ny,remote` is parsed and split into `['sf', 'ny', 'remote']`
- **Setup/mocks:** Parse with `['--location', 'sf,ny,remote']`
- **Expected behavior:** After splitting, the list contains all three buckets

#### `test_invalid_judge_score_rejected`
- **What it tests:** Invalid verdict value (e.g., `--min-judge-score excellent`) is rejected
- **Setup/mocks:** Parse with invalid value
- **Expected behavior:** `argparse` raises `SystemExit` (using `choices` parameter) or the script validates and exits with an error message

### 4.2 Greenhouse-Only Filtering

#### `test_greenhouse_only_decision`
- **What it tests:** The v2 plan says "Greenhouse only for now" -- verify that Lever jobs are excluded from submission even if they pass all filters
- **Setup/mocks:**
  - Mock `fetch_eligible_jobs` to return both Greenhouse and Lever jobs
  - Mock DB and profile
- **Expected behavior:** Only Greenhouse-sourced jobs proceed to probing and submission phases. Lever jobs are either not fetched (via `provider_filter='greenhouse'`) or filtered out post-fetch.

#### `test_fetch_eligible_jobs_passes_judge_and_location_filters`
- **What it tests:** The new flags from CLI are forwarded to `fetch_eligible_jobs` as keyword arguments
- **Setup/mocks:** Patch `fetch_eligible_jobs` and inspect the call kwargs
- **Expected behavior:** `min_judge_score='good_fit'` and `location_buckets=['sf']` (or equivalent) appear in the call

---

## 5. Integration Scenarios

These tests verify cross-module behavior. They mock the Supabase client but test the interaction between job_selector, form_prober, and the auto_apply script logic.

### 5.1 Job With No Judge Review Gets Skipped

#### `test_integration_no_judge_review_excluded`
- **What it tests:** End-to-end: a job that passes all filters (triage, coverage, ATS routing) but has no `judge_reviews` entry is never queued
- **Setup/mocks:**
  - Mock DB to return 1 candidate job with good coverage
  - Mock `judge_reviews` table to return empty for that job
  - Run `fetch_eligible_jobs` with judge score filter enabled
- **Expected behavior:** Returns empty list; no queue item created

### 5.2 Job at Company Already in CRM Gets Skipped

#### `test_integration_company_in_crm_excluded`
- **What it tests:** End-to-end: a job at "Acme Corp" is excluded because `applications` table already has a row for Acme Corp (any stage, including rejected)
- **Setup/mocks:**
  - Mock DB to return 1 candidate job at Acme Corp with good coverage + judge review
  - Mock `applications` table to have an entry for "Acme Corp" (stage='rejected_app')
  - Run `fetch_eligible_jobs`
- **Expected behavior:** Returns empty list
- **Key insight:** Even rejected applications trigger the dedup. The plan says "any prior attempt" -- this includes rejected.

### 5.3 Job With Optional Cover Letter Gets Skipped

#### `test_integration_optional_cover_letter_skipped`
- **What it tests:** End-to-end: a job passes selection, but form probing reveals an optional cover letter field, marking it complex and skipping it
- **Setup/mocks:**
  - Mock `fetch_eligible_jobs` to return 1 job
  - Mock DB session/queue creation
  - Patch `requests.get` (for form probing) to return Greenhouse JSON with standard fields + optional cover letter
  - Run the probing phase logic
- **Expected behavior:** The queue item is updated to `form_complexity='complex'`, `status='skipped'`

### 5.4 Job With Marginal Judge Verdict Filtered by Good Fit Threshold

#### `test_integration_marginal_verdict_below_good_fit_threshold`
- **What it tests:** A job with `verdict='marginal'` is excluded when the user sets `min_judge_score='good_fit'`
- **Setup/mocks:**
  - Mock DB to return 1 candidate job
  - Mock `judge_reviews` to return `verdict='marginal'`
  - Call `fetch_eligible_jobs` with `min_judge_score='good_fit'`
- **Expected behavior:** Returns empty list

### 5.5 Multiple Jobs at Same Company -- Only Highest Coverage Kept, Then Blocked on Second Run

#### `test_integration_company_dedup_across_runs`
- **What it tests:** Run 1 selects the highest-coverage DoorDash job. Run 2 skips all DoorDash jobs because company already has an attempt.
- **Setup/mocks:**
  - Run 1: mock 2 DoorDash jobs with coverage 80 and 65. Verify only 1 returned (highest).
  - Run 2: mock `applications` or `apply_queue` to contain DoorDash. Mock 1 new DoorDash job with coverage 90.
- **Expected behavior:** Run 1 returns 1 job (80% coverage). Run 2 returns 0 jobs.

---

## 6. Test Infrastructure Notes

### Mock Patterns (from existing tests)

- **Supabase client:** `db = MagicMock()` with `db.client.table('X').select(...).eq(...).execute()` chained mocks. The chain returns `MagicMock(data=[...])`.
- **HTTP responses (form prober):** `@patch('src.apply.form_prober.requests.get')` returning a `MagicMock` with `.status_code`, `.json()`, `.text`, `.raise_for_status()`.
- **Playwright page:** Use existing `_make_page()` helper from `test_browser_submitter.py`. All page methods are `AsyncMock`.
- **Profile:** Use existing `_make_profile()` helper or the `@pytest.fixture` from `test_submitter.py`.
- **Async tests:** Use `@pytest.mark.asyncio` decorator (requires `pytest-asyncio`).

### New Mock Helpers Needed

- `_make_db_with_jobs(jobs, applications=None, judge_reviews=None)` -- factory that configures a mock Supabase client with the given jobs, applications, and judge_reviews data. Reduces boilerplate across job_selector tests.
- `_make_judge_review(job_id, verdict, confidence=0.8)` -- factory for judge_reviews rows.

### Test File Organization

| Change Area | Test File | New/Modified |
|-------------|-----------|-------------|
| Cover letter = complex | `tests/unit/test_form_prober.py` | 1 modified, 3 new |
| Company dedup | `tests/unit/test_auto_apply.py` | 4 new |
| Judge score filter | `tests/unit/test_auto_apply.py` | 5 new |
| Location filter | `tests/unit/test_auto_apply.py` | 4 new |
| Screenshot capture | `tests/unit/test_browser_submitter.py` | 4 new |
| Result fields | `tests/unit/test_browser_submitter.py` | 2 new |
| CLI flags | `tests/unit/test_auto_apply.py` | 5 new |
| Greenhouse-only | `tests/unit/test_auto_apply.py` | 2 new |
| Integration | `tests/unit/test_auto_apply.py` | 5 new |
| **Total** | | **1 modified, 34 new** |

### Execution

```bash
# Run all auto-apply tests
py -m pytest tests/unit/test_form_prober.py tests/unit/test_auto_apply.py tests/unit/test_browser_submitter.py -v

# Run only new v2 tests (after adding markers)
py -m pytest tests/unit/ -v -k "v2 or judge or cover_letter_complex or location_filter or screenshot"
```
