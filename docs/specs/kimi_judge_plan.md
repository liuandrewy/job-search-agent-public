# Kimi Judge — Implementation Plan

> **v2** — Updated with Codex review fixes (blockers, should-fix, nice-to-have all addressed)

## Overview

A blind judge system using Kimi K2.5 that independently evaluates resume-JD fit for jobs with high coverage scores. The judge does NOT see existing sonnet grades — it performs its own semantic assessment and stores results in a new `judge_reviews` table.

## Design Decisions

- **Blind mode**: Judge receives resume + preferences + full JD only. No existing grades, no extracted requirements. Enforced via explicit field allowlist in prompt builder + unit tests that verify no score leakage.
- **Skeptical framing**: System prompt positions Kimi as a senior recruiter/hiring committee skeptic — the adversarial counterweight to the optimistic grader.
- **Holistic over checkbox**: No per-requirement grading. The judge evaluates narrative fit, career trajectory alignment, and hiring manager gut reaction.
- **Persistence**: New `judge_reviews` table (structurally different from `requirement_matches`).
- **CLI args**: `--min-coverage` and `--limit` are user inputs (required). No hardcoded thresholds.

---

## Phase 1: Database Migration

**File**: `scripts/migrations/036_judge_reviews.sql`

```sql
CREATE TABLE IF NOT EXISTS judge_reviews (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id UUID NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  model TEXT NOT NULL DEFAULT 'kimi',

  -- Independent assessment (blind — no existing grades seen)
  verdict TEXT NOT NULL CHECK (verdict IN ('strong_fit', 'good_fit', 'marginal', 'poor_fit')),
  confidence TEXT NOT NULL CHECK (confidence IN ('high', 'medium', 'low')),
  adjusted_coverage INTEGER CHECK (adjusted_coverage BETWEEN 0 AND 100),

  -- Structured assessment
  narrative_fit TEXT NOT NULL,
  hiring_manager_reaction TEXT NOT NULL,
  strongest_signal TEXT,
  red_flag TEXT,
  one_liner TEXT NOT NULL,

  -- Requirement-level audit (judge extracts its own view)
  key_requirements JSONB NOT NULL DEFAULT '[]'::jsonb,
  requirement_gaps JSONB NOT NULL DEFAULT '[]'::jsonb,

  -- Industry assessment
  industry_fit TEXT CHECK (industry_fit IS NULL OR industry_fit IN ('strong', 'moderate', 'weak')),
  industry_reasoning TEXT,

  -- Metadata
  thinking_trace TEXT,
  scored_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

  UNIQUE(job_id, model)
);

-- Note: UNIQUE(job_id, model) already provides an index on job_id.
-- Only add query-driven indexes for dashboard/reporting patterns.
CREATE INDEX IF NOT EXISTS idx_judge_reviews_verdict ON judge_reviews(verdict);

ALTER TABLE judge_reviews ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "Allow all for service role" ON judge_reviews;
CREATE POLICY "Allow all for service role" ON judge_reviews FOR ALL USING (true);
```

**Schema notes**:
- `CHECK` constraints on verdict, confidence, adjusted_coverage, industry_fit for data quality
- `JSONB NOT NULL DEFAULT '[]'` for list columns
- No redundant `idx_judge_reviews_job_id` (covered by unique constraint)
- Idempotent policy creation via `DROP POLICY IF EXISTS`
- `UNIQUE(job_id, model)` supports upsert and future multi-model judging
- `thinking_trace` stored for debugging/calibration (truncated to 10K chars at write time)

---

## Phase 2: Judge Prompt

The prompt is built programmatically in the script. Key sections:

### System-level framing (embedded in prompt preamble)
```
You are a senior recruiter and hiring committee member reviewing whether a
candidate is genuinely a good fit for this role. You have screened thousands
of resumes. You are skeptical by default — your job is to find the REAL
signal, not to be encouraging.

You have NOT seen any prior scoring. You are forming your own independent
opinion from the raw materials: the candidate's resume, their preferences,
and the full job description.
```

### Assessment instructions
```
Read the resume and JD carefully. Then answer:

1. KEY REQUIREMENTS: What are the 5-7 most important requirements for this
   role? (Not every bullet — the ones a hiring manager actually screens on.)

2. REQUIREMENT GAPS: Which of those key requirements does the candidate NOT
   clearly satisfy? Be specific about what's missing.

3. NARRATIVE FIT: Does this person's career story make sense for this role?
   Would a hiring manager see a coherent thread, or would they wonder "why
   is this person applying here?"

4. HIRING MANAGER REACTION: You're the VP who posted this role. You see this
   resume in your stack. What's your 5-second gut reaction? Be honest.

5. INDUSTRY FIT: Does the candidate have relevant domain experience?
   Rules: Candidate's industries are logistics/trucking and management
   consulting ONLY. "AI-native" is not an industry. "Both use AI" is not
   overlap. Same broad sector = strong. Adjacent with clear connection =
   moderate. No overlap = weak.

6. STRONGEST SIGNAL: What's the single best thing about this candidate for
   this role?

7. RED FLAG: What's the single biggest concern?

8. VERDICT: One of: strong_fit, good_fit, marginal, poor_fit

9. ADJUSTED COVERAGE: Your estimate of what % of this role's core
   requirements the candidate genuinely covers (0-100). Be honest — a 70
   from you should mean "this person can actually do most of this job."

10. ONE LINER: A single sentence a recruiter would write in their notes
    after reviewing this application.
```

### Output format instructions (strict JSON rules)
```
CRITICAL: Return EXACTLY ONE JSON object. No markdown code fences, no
commentary before or after, no explanation text. The response must start
with { and end with }.

For enum fields, use EXACTLY one of the listed values (not the pipe-
separated string):
- verdict: "strong_fit", "good_fit", "marginal", or "poor_fit"
- confidence: "high", "medium", or "low"
- industry_fit: "strong", "moderate", or "weak"
- importance: "critical", "important", or "nice_to_have"
- severity: "blocker", "significant", or "minor"
```

```json
{
  "key_requirements": [
    {"text": "5+ years in strategy and operations", "importance": "critical"}
  ],
  "requirement_gaps": [
    {"text": "Fintech domain experience", "severity": "blocker", "detail": "No payments/fintech background"}
  ],
  "narrative_fit": "Career story reads as...",
  "hiring_manager_reaction": "First impression is...",
  "industry_fit": "weak",
  "industry_reasoning": "No overlap between logistics/consulting and fintech",
  "strongest_signal": "Cross-functional operator with board-level experience",
  "red_flag": "No domain experience in this vertical",
  "adjusted_coverage": 55,
  "verdict": "marginal",
  "confidence": "high",
  "one_liner": "Strong operator profile but wrong domain — would need convincing cover letter"
}
```

---

## Phase 3: Script Implementation

**File**: `scripts/kimi_judge.py`

### Architecture

Follows the pattern of `kimi_batch_grade.py`:
- Async with semaphore-controlled concurrency
- Reuses from `jd_grade_helper.py`:
  - `_read_candidate_inputs()` — loads resume + preferences
  - `_extract_json_from_response()` — robust JSON extraction from model output
- Own prompt builder (`_build_judge_prompt`) with explicit field allowlist
- Own validation (`_validate_judge_response`) + upsert logic
- Exponential backoff for 429/5xx errors (max 2 retries)
- Explicit `finish_reason='length'` handling (mark as truncated, skip upsert)

### CLI Interface

```bash
# Judge top jobs by coverage (required args)
py scripts/kimi_judge.py --min-coverage 60 --limit 20

# With options
py scripts/kimi_judge.py --min-coverage 70 --limit 10 --concurrency 3 --no-thinking

# Filter by location
py scripts/kimi_judge.py --min-coverage 60 --limit 20 --location sf,ny

# Dry run (print first prompt, skip API)
py scripts/kimi_judge.py --min-coverage 60 --limit 5 --dry-run
```

### Arguments

| Arg | Type | Default | Description |
|-----|------|---------|-------------|
| `--min-coverage` | int | **required** | Minimum coverage score to include |
| `--limit` | int | **required** | Max jobs to judge |
| `--concurrency` | int | 5 | Max parallel Kimi calls |
| `--location` | str | 'all' | Location filter (sf,ny,seattle,all) |
| `--thinking/--no-thinking` | bool | True | Thinking mode toggle |
| `--max-tokens` | int | 8192 | Max response tokens (lowered from 16384) |
| `--dry-run` | flag | False | Print first prompt, skip API |

### Core Flow

```python
async def main():
    # 1. Parse args (--min-coverage, --limit are required)
    # 2. Query eligible jobs (paginated):
    #    a. Paginate requirement_matches to get ALL scored jobs
    #    b. Null-coalesce counts, skip rows with total <= 0
    #    c. Compute coverage per row, keep best per job_id
    #    d. Filter: coverage >= min_coverage
    #    e. Paginate judge_reviews to get already-judged job_ids
    #    f. Exclude already-judged
    #    g. Fetch full job data for remaining (only blind-safe fields)
    #    h. Apply location filter if specified
    #    i. Order by coverage DESC, limit to args.limit
    # 3. Read candidate inputs once
    # 4. Create async Kimi client
    # 5. For each job (with semaphore):
    #    a. Build judge prompt (ONLY: title, company, location, description_full)
    #    b. Call Kimi API (with exponential backoff on 429/5xx)
    #    c. Check finish_reason — if 'length', mark truncated and skip
    #    d. Parse JSON response via _extract_json_from_response
    #    e. Validate output shape via _validate_judge_response
    #    f. Upsert to judge_reviews (truncate thinking_trace to 10K chars)
    # 6. Print summary table with verdict distribution + coverage comparison
```

### Eligible Jobs Query (with pagination + null safety)

```python
INDUSTRY_ADJ = {'strong': 5, 'moderate': 0, 'weak': -20}
PAGE_SIZE = 1000

def _fetch_eligible_jobs(db, min_coverage, location_filter=None):
    """Fetch jobs eligible for judging. Paginated, null-safe."""

    # 1. Paginate ALL requirement_matches rows
    all_scored = []
    offset = 0
    while True:
        page = db.table('requirement_matches').select(
            'job_id, model, strong_match_count, match_count, partial_count, gap_count, industry_fit'
        ).range(offset, offset + PAGE_SIZE - 1).execute()
        if not page.data:
            break
        all_scored.extend(page.data)
        if len(page.data) < PAGE_SIZE:
            break
        offset += PAGE_SIZE

    # 2. Compute coverage per row, keep best per job_id
    best_coverage = {}  # job_id -> (coverage, model)
    for row in all_scored:
        strong = int(row.get('strong_match_count') or 0)
        match = int(row.get('match_count') or 0)
        partial = int(row.get('partial_count') or 0)
        gap = int(row.get('gap_count') or 0)
        total = strong + match + partial + gap
        if total <= 0:
            continue
        raw = (strong * 1.0 + match * 0.75 + partial * 0.4) / total * 100
        adj = INDUSTRY_ADJ.get(row.get('industry_fit'), 0)
        coverage = max(0, min(100, round(raw + adj)))

        if coverage >= min_coverage:
            existing = best_coverage.get(row['job_id'])
            if existing is None or coverage > existing[0]:
                best_coverage[row['job_id']] = (coverage, row['model'])

    # 3. Exclude already-judged job_ids (paginated)
    judged_ids = set()
    offset = 0
    while True:
        page = db.table('judge_reviews').select('job_id').range(
            offset, offset + PAGE_SIZE - 1
        ).execute()
        if not page.data:
            break
        judged_ids.update(r['job_id'] for r in page.data)
        if len(page.data) < PAGE_SIZE:
            break
        offset += PAGE_SIZE

    eligible_ids = {jid for jid in best_coverage if jid not in judged_ids}

    # 4. Return sorted by coverage DESC
    return sorted(
        [(jid, *best_coverage[jid]) for jid in eligible_ids],
        key=lambda x: -x[1]
    )
```

### Prompt Builder (explicit field allowlist)

```python
# BLIND-SAFE FIELDS ONLY — never pass scores, grades, or requirements
_BLIND_JOB_FIELDS = ('title', 'company_name', 'location', 'description_full')

def _build_judge_prompt(job, career_profile, candidate_preferences):
    """Build a blind judge prompt. Only uses _BLIND_JOB_FIELDS from job dict."""
    title = job['title']
    company = job['company_name']
    location = job.get('location') or 'Not specified'
    description = job['description_full']

    # Assertion: no score data leaks into prompt
    assert 'jd_requirements' not in {k for k in job if k not in _BLIND_JOB_FIELDS and job[k] is not None}, \
        "Score data detected in job dict passed to judge prompt builder"

    return f"""================================================================
BLIND JUDGE REVIEW — {title} at {company}
================================================================

[... framing, instructions, output format as defined in Phase 2 ...]

RESUME
------
{career_profile}

PREFERENCES
-----------
{candidate_preferences}

JOB
---
{title} at {company} — {location}

{description}

[... output format instructions ...]
================================================================"""
```

### Validation

```python
VALID_VERDICTS = {'strong_fit', 'good_fit', 'marginal', 'poor_fit'}
VALID_CONFIDENCE = {'high', 'medium', 'low'}
VALID_INDUSTRY_FIT = {'strong', 'moderate', 'weak'}

def _validate_judge_response(data):
    """Validate judge JSON output. Returns list of error strings."""
    errors = []
    if not isinstance(data, dict):
        return ['response is not a JSON object']

    # Required string fields
    for field in ('narrative_fit', 'hiring_manager_reaction', 'one_liner'):
        if not isinstance(data.get(field), str) or not data[field].strip():
            errors.append(f"'{field}' must be a non-empty string")

    # Enum fields
    if data.get('verdict') not in VALID_VERDICTS:
        errors.append(f"'verdict' must be one of {VALID_VERDICTS}, got: {data.get('verdict')}")
    if data.get('confidence') not in VALID_CONFIDENCE:
        errors.append(f"'confidence' must be one of {VALID_CONFIDENCE}, got: {data.get('confidence')}")
    if data.get('industry_fit') is not None and data['industry_fit'] not in VALID_INDUSTRY_FIT:
        errors.append(f"'industry_fit' must be one of {VALID_INDUSTRY_FIT}, got: {data.get('industry_fit')}")

    # Coverage range
    cov = data.get('adjusted_coverage')
    if not isinstance(cov, int) or cov < 0 or cov > 100:
        errors.append(f"'adjusted_coverage' must be int 0-100, got: {cov}")

    # JSONB arrays
    for field in ('key_requirements', 'requirement_gaps'):
        val = data.get(field)
        if val is not None and not isinstance(val, list):
            errors.append(f"'{field}' must be an array or null")
        elif isinstance(val, list):
            for i, item in enumerate(val):
                if not isinstance(item, dict):
                    errors.append(f"'{field}[{i}]' must be an object")

    return errors
```

### Truncation + Retry Handling

```python
async def judge_one_job(sem, client, db, job, career_profile, candidate_preferences, sonnet_coverage, results):
    """Judge a single job under the semaphore."""
    job_id = job['id']
    label = f"{job['company_name']} — {job['title']}"
    max_retries = 2

    async with sem:
        for attempt in range(max_retries + 1):
            start = time.time()
            try:
                prompt = _build_judge_prompt(job, career_profile, candidate_preferences)
                answer, reasoning, finish_reason = await _call_kimi_async(client, prompt)
                elapsed = time.time() - start

                # Handle truncation
                if finish_reason == 'length':
                    results.append({
                        'job_id': job_id, 'label': label, 'status': 'truncated',
                        'error': 'finish_reason=length', 'elapsed': elapsed,
                    })
                    print(f"  TRUNCATED | {elapsed:5.1f}s | {label}")
                    return  # Don't retry truncation — would need more tokens

                data = _extract_json_from_response(answer)
                validation_errors = _validate_judge_response(data)
                if validation_errors:
                    raise ValueError(f"Validation: {'; '.join(validation_errors)}")

                _upsert_judge_review(db, job_id, 'kimi', data, thinking_trace=reasoning)

                results.append({
                    'job_id': job_id, 'label': label, 'status': 'ok',
                    'verdict': data['verdict'], 'judge_coverage': data['adjusted_coverage'],
                    'sonnet_coverage': sonnet_coverage,
                    'confidence': data['confidence'], 'elapsed': elapsed,
                })
                verdict_short = data['verdict'].replace('_', ' ')
                print(f"  OK {verdict_short:10s} {data['adjusted_coverage']:3d}% {data['confidence']:4s} | {elapsed:5.1f}s | {label}")
                return

            except Exception as exc:
                elapsed = time.time() - start
                if attempt < max_retries and _is_retryable(exc):
                    wait = 2 ** (attempt + 1)
                    print(f"  RETRY {attempt+1}/{max_retries} | {elapsed:5.1f}s | {label} | waiting {wait}s")
                    await asyncio.sleep(wait)
                    continue

                error_msg = f"{type(exc).__name__}: {str(exc)[:200]}"
                results.append({
                    'job_id': job_id, 'label': label, 'status': 'error',
                    'error': error_msg, 'elapsed': elapsed,
                })
                print(f"  FAIL | {elapsed:5.1f}s | {label} | {error_msg}")
                return


def _is_retryable(exc):
    """Check if an exception is retryable (429, 5xx, connection errors)."""
    msg = str(exc).lower()
    return any(s in msg for s in ('429', '500', '502', '503', '504', 'timeout', 'connection'))
```

### Console Output

Per-job line during execution:
```
  OK marginal   52% high | 14.2s | DoorDash — Strategy & Operations Manager
  OK good_fit   71% med  | 12.8s | Samsara — Senior Strategy Manager
  TRUNCATED     |  8.3s | Long JD Corp — Some Role
  RETRY 1/2     |  2.1s | Rate Ltd Corp — Other Role | waiting 4s
  FAIL          |  3.1s | Bad Corp — Some Role | ValueError: Validation: 'verdict' must be...
```

Summary at end:
```
=== JUDGE COMPLETE ===
Done in 142s (2.4min)
  OK: 18 | Failed: 2 | Truncated: 1

Verdict distribution:
  strong_fit: 2
  good_fit: 7
  marginal: 6
  poor_fit: 3

Coverage comparison (sonnet/kimi vs judge):
  Avg grader coverage: 72%
  Avg judge coverage:  58%
  Avg delta: -14%

Biggest downgrades:
  Bad Corp — Some Role: grader 82% → judge 45% (-37%)
  ...

Detailed results saved to _kimi_judge_results.json
```

---

## Phase 4: Unit Tests

**File**: `tests/unit/test_kimi_judge.py`

### Test categories (~20-25 tests):

1. **Prompt builder tests** (5)
   - Prompt includes resume, preferences, JD content
   - Prompt does NOT include existing grades (assert 'strong_match' not in prompt)
   - Prompt does NOT include extracted requirements (assert 'requirement_id' not in prompt)
   - Prompt does NOT include coverage scores
   - Handles missing optional fields (location=None)

2. **Validation tests** (9)
   - Valid complete response passes with 0 errors
   - Missing required string fields caught (narrative_fit, hiring_manager_reaction, one_liner)
   - Invalid verdict value caught
   - Invalid confidence value caught
   - Invalid industry_fit value caught (but None is OK)
   - adjusted_coverage must be int 0-100 (test: float, negative, >100, None)
   - key_requirements must be array of objects (test: string, array of strings)
   - requirement_gaps must be array of objects
   - Non-dict response returns error

3. **Coverage computation tests** (4)
   - Standard coverage formula matches expected value
   - Null counts coalesced to 0
   - Zero total skipped
   - Industry adjustment applied correctly

4. **Eligible jobs filtering tests** (4)
   - Jobs below threshold excluded
   - Already-judged jobs excluded
   - Best coverage per job_id kept when multiple models exist
   - Empty result set handled gracefully

5. **Retryable error detection tests** (2)
   - 429/5xx/timeout/connection classified as retryable
   - ValueError/KeyError not retryable

6. **Truncation handling test** (1)
   - finish_reason='length' → status='truncated', no upsert attempted

---

## File Inventory

| File | Action | Description |
|------|--------|-------------|
| `scripts/migrations/036_judge_reviews.sql` | CREATE | Migration for new table |
| `scripts/kimi_judge.py` | CREATE | Main judge script (async batch) |
| `tests/unit/test_kimi_judge.py` | CREATE | Unit tests |

No existing files are modified. No separate prompt doc needed (prompt is inline in script).

---

## Build Sequence

1. Write migration SQL → run it via Supabase Management API
2. Write `kimi_judge.py` (prompt builder → validator → eligible query → async runner → CLI)
3. Write unit tests
4. Run tests: `py -m pytest tests/unit/test_kimi_judge.py -v`
5. Dry-run test: `py scripts/kimi_judge.py --min-coverage 70 --limit 1 --dry-run`
6. Live test: `py scripts/kimi_judge.py --min-coverage 70 --limit 2`
7. Review output quality, tune prompt if needed

---

## Codex Review Fixes Applied

| Severity | Issue | Resolution |
|----------|-------|------------|
| BLOCKER | Non-paginated eligible-jobs fetch | Added PAGE_SIZE=1000 with `.range()` loops |
| BLOCKER | Coverage math not null-safe | Added `int(row.get(field) or 0)` coalescing + `total <= 0` skip |
| BLOCKER | Prompt not strict enough for JSON | Added "EXACTLY ONE JSON object, no fences" rule + explicit enum values |
| BLOCKER | Truncation handling missing | Added finish_reason='length' branch, mark as truncated |
| SHOULD-FIX | Model selection inconsistent | Take best coverage across any model, clearly documented |
| SHOULD-FIX | No DB constraints | Added CHECK constraints on verdict, confidence, coverage, industry_fit |
| SHOULD-FIX | No retry/backoff | Added exponential backoff with max 2 retries, _is_retryable() |
| SHOULD-FIX | Blindness not enforced | Added _BLIND_JOB_FIELDS allowlist + assertion + test coverage |
| SHOULD-FIX | Test plan missing failure paths | Added null-count, truncation, retry, multi-model tests |
| SHOULD-FIX | Token budget too high | Lowered default to 8192, kept --max-tokens override |
| NICE-TO-HAVE | Redundant index | Removed idx_judge_reviews_job_id |
| NICE-TO-HAVE | Policy not idempotent | Added DROP POLICY IF EXISTS |
