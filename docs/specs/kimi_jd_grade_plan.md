# Implementation Plan: Kimi K2.5 JD Grade Commands

## 1. Overview

Add `grade` and `grade-batch` subcommands to `scripts/jd_grade_helper.py` that call Kimi K2.5 via the NVIDIA NIM OpenAI-compatible API to grade JD requirements, then validate and write results to the database — all in one step. This replaces the current two-step workflow of `fetch` (print prompt) → Claude Code subagent → `write` (save JSON).

---

## 2. Refactoring Existing Functions

### 2a. Extract prompt-building from `cmd_fetch`

Currently `cmd_fetch` (lines 211-309) does three things interleaved:
1. Fetches job data from DB and validates
2. Builds the prompt string
3. Prints it to stdout

Refactor into:
- `_fetch_job_for_grading(db, job_id) -> dict` — fetches and validates a single job (calls `normalize_jd_requirements`)
- `_build_single_grade_prompt(job, career_profile, candidate_preferences) -> str` — builds prompt string, returns it. Takes pre-read strings as arguments (does NOT call `_read_candidate_inputs` internally). This makes the function pure and easy to test.
- `cmd_fetch` becomes: call `_read_candidate_inputs()`, call `_fetch_job_for_grading`, call `_build_single_grade_prompt`, print result

### 2b. Extract prompt-building from `cmd_fetch_batch`

Same pattern:
- `_fetch_jobs_for_grading(db, job_ids) -> list[dict]` — fetches and validates multiple jobs. **Must call `normalize_jd_requirements`** on each job's requirements for consistency with `_fetch_job_for_grading`. (Existing `cmd_fetch_batch` skips this — fix during refactor.)
- `_build_batch_grade_prompt(jobs, career_profile, candidate_preferences) -> str` — builds combined prompt
- `cmd_fetch_batch` becomes: call both, print result

### 2c. Extract validation+upsert from `cmd_write`

- `_validate_and_upsert_single(db, job_id, model, data) -> dict` — validate grades, compute coverage, upsert, return result dict. **Must wrap the DB upsert in try/except** (existing `cmd_write` lacks this — fix during refactor). On DB failure: raise a descriptive exception that callers handle.
- `cmd_write` becomes: read JSON file, call shared function, print summary
- **Note:** `coverage` is computed and returned in the result dict for display, but is **not written to the DB** — there is no `coverage` column in `requirement_matches`. This is intentional; coverage is derived at read-time by the dashboard.

### 2d. Extract batch validation from `cmd_write_batch`

- `_validate_and_upsert_batch(db, model, results_list) -> (success_ids, failed)` — core validation loop
- `cmd_write_batch` becomes: read JSON file, call shared function, print summary

---

## 3. New Functions

### 3a. `_get_kimi_client() -> OpenAI`

```python
def _get_kimi_client():
    api_key = os.environ.get('KIMI_API_KEY')
    if not api_key:
        print("Error: KIMI_API_KEY not set in environment", file=sys.stderr)
        sys.exit(1)
    base_url = os.environ.get('KIMI_BASE_URL', 'https://integrate.api.nvidia.com/v1')
    base_url = base_url.replace('/chat/completions', '').rstrip('/')
    return OpenAI(api_key=api_key, base_url=base_url)
```

### 3b. `_extract_json_from_response(content: str) -> dict`

Robust JSON extraction handling:
1. Markdown fences (````json ... ```)
2. Direct JSON parse
3. First `{` to last `}` extraction (object only — no array fallback needed since grade output is always a JSON object; this intentionally diverges from `src/llm/client.py::clean_llm_json` which also handles arrays)
4. Raise `ValueError` with diagnostic info on failure

```python
def _extract_json_from_response(content: str) -> dict:
    text = content.strip()
    fence_match = re.search(r'```(?:json)?\s*\n?([\s\S]*?)\n?\s*```', text)
    if fence_match:
        text = fence_match.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    obj_match = re.search(r'(\{[\s\S]*\})', text)
    if obj_match:
        try:
            return json.loads(obj_match.group(1))
        except json.JSONDecodeError:
            pass
    raise ValueError(f"Could not extract valid JSON from response (length={len(content)})")
```

### 3c. `_call_kimi_api(prompt, thinking, max_tokens) -> (answer, reasoning, finish_reason)`

Returns a 3-tuple including `finish_reason` so callers can detect truncation.

```python
def _call_kimi_api(prompt, thinking=True, max_tokens=16384):
    client = _get_kimi_client()
    model = os.environ.get('KIMI_MODEL', 'moonshotai/kimi-k2.5')
    response = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        temperature=1.0 if thinking else 0.7,
        top_p=0.95,
        max_tokens=max_tokens,
        extra_body={'chat_template_kwargs': {'thinking': thinking}},
    )
    choice = response.choices[0]
    answer = choice.message.content or ''
    finish_reason = choice.finish_reason  # 'stop' or 'length'
    reasoning = None
    if hasattr(choice.message, 'model_extra') and choice.message.model_extra:
        reasoning = choice.message.model_extra.get('reasoning_content')
    return answer, reasoning, finish_reason
```

### 3d. `cmd_grade(args)` — single job

Flow: fetch job → build prompt → call API → **check finish_reason** → extract JSON → validate → upsert (with `model='kimi'`) → print summary

- `cmd_grade` reads candidate inputs, calls `_fetch_job_for_grading`, calls `_build_single_grade_prompt` (passing pre-read career_profile + candidate_preferences as arguments), calls `_call_kimi_api`, checks `finish_reason`, extracts JSON, calls `_validate_and_upsert_single(db, job_id, 'kimi', data)`, prints results.
- If `finish_reason == 'length'`: print warning to stderr suggesting `--max-tokens` increase, then still attempt JSON extraction (partial JSON may parse if truncation hit after closing brace).
- The `model='kimi'` string is passed by `cmd_grade` into `_validate_and_upsert_single` — it is NOT hardcoded inside the helper function.

### 3e. `cmd_grade_batch(args)` — multi-job

Flow: fetch jobs → build batch prompt → call API → **check finish_reason** → extract JSON → validate each → upsert (with `model='kimi'`) → print summary

- Same pattern: `cmd_grade_batch` passes `'kimi'` to `_validate_and_upsert_batch(db, 'kimi', data['results'])`.

---

## 4. CLI Interface

```bash
# Single job (thinking on by default)
python scripts/jd_grade_helper.py grade <job_id>

# Thinking off (instant mode)
python scripts/jd_grade_helper.py grade <job_id> --no-thinking

# Dry run (print prompt, no API call)
python scripts/jd_grade_helper.py grade <job_id> --dry-run

# Batch (up to 5 jobs)
python scripts/jd_grade_helper.py grade-batch --ids <id1>,<id2>,<id3>

# Custom token budget
python scripts/jd_grade_helper.py grade-batch --ids <id1>,<id2> --max-tokens 32768
```

Parser additions (uses `BooleanOptionalAction` from Python 3.9+, which we have since the project requires 3.11):
```python
grade_parser = subparsers.add_parser('grade', help='Grade a job via Kimi K2.5 API')
grade_parser.add_argument('job_id', help='Job UUID to grade')
grade_parser.add_argument('--thinking', action=argparse.BooleanOptionalAction, default=True,
                          help='Enable/disable thinking mode (default: on)')
grade_parser.add_argument('--dry-run', action='store_true', help='Print prompt, skip API call')
grade_parser.add_argument('--max-tokens', type=int, default=16384,
                          help='Max response tokens (default: 16384)')

grade_batch_parser = subparsers.add_parser('grade-batch', help='Grade multiple jobs via Kimi K2.5')
grade_batch_parser.add_argument('--ids', required=True, help='Comma-separated job UUIDs (max 5)')
grade_batch_parser.add_argument('--thinking', action=argparse.BooleanOptionalAction, default=True,
                                help='Enable/disable thinking mode (default: on)')
grade_batch_parser.add_argument('--dry-run', action='store_true', help='Print prompt, skip API call')
grade_batch_parser.add_argument('--max-tokens', type=int, default=32768,
                                help='Max response tokens (default: 32768)')
```

---

## 5. Token Budget Calculations

### Input tokens (per job)

| Component | Chars | ~Tokens |
|-----------|-------|---------|
| Career profile | 10,750 | 2,700 |
| Candidate preferences | 3,600 | 900 |
| Rubric + format instructions | 2,000 | 500 |
| Average JD | 4,000-8,000 | 1,000-2,000 |
| Requirements (15-20 items) | 1,500 | 375 |
| **Total per single job** | | **~5,475-6,475** |
| **Total per batch (5 jobs)** | | **~8,475-13,475** |

### Output tokens (with thinking)

| Component | Tokens |
|-----------|--------|
| Reasoning trace (15-20 reqs) | 3,000-5,000 |
| JSON output (single job) | 2,000-3,000 |
| **Total single job** | **~5,000-8,000** |
| **Total batch (5 jobs)** | **~15,000-25,000** |

### Defaults
- Single `grade`: `max_tokens=16384` (comfortable for 1 job with thinking)
- Batch `grade-batch`: `max_tokens=32768` (covers up to 5 jobs with thinking — the NVIDIA NIM max)

### Finish reason check
If `finish_reason == 'length'`, warn user that response was truncated and suggest increasing `--max-tokens`.

---

## 6. JSON Extraction Strategy

Priority order:
1. Strip markdown code fences (````json ... ```)
2. Direct `json.loads()` on stripped text
3. Find first `{` to last `}` and parse
4. Raise `ValueError` with first 500 chars of response for debugging

Edge cases:
- Kimi separates reasoning into `reasoning_content` field, so `content` should be cleaner
- With `--no-thinking`, content may have preamble text before JSON

---

## 7. Error Handling

| Layer | Scenario | Action |
|-------|----------|--------|
| Environment | Missing `KIMI_API_KEY` | Clear error, exit(1) |
| Data | Job not found / no JD / no requirements | Same as existing fetch validation |
| API | Timeout, connection, rate limit | Print error class + message, exit(1) |
| Parsing | JSON extraction fails | Print raw response (truncated), exit(1) |
| Validation | Grade validation errors | Single: exit(1). Batch: skip job, continue |
| DB | Upsert failure | Single: exit(1). Batch: add to failed list |

---

## 8. Model Name in DB

Kimi grades stored with `model='kimi'` in `requirement_matches`. The string `'kimi'` is passed by `cmd_grade` / `cmd_grade_batch` into the shared `_validate_and_upsert_single(db, job_id, model, data)` / `_validate_and_upsert_batch(db, model, results)` functions as the `model` argument — NOT hardcoded inside those helpers (they remain model-agnostic). Coexists with existing `model='sonnet'` scores via `(job_id, model)` unique constraint.

---

## 9. Implementation Sequence

| Step | What | Files |
|------|------|-------|
| 1 | Add `import os, re` | `jd_grade_helper.py` |
| 2 | Create `_extract_json_from_response` | `jd_grade_helper.py` |
| 3 | Refactor `cmd_fetch` → `_fetch_job_for_grading` + `_build_single_grade_prompt` | `jd_grade_helper.py` |
| 4 | Refactor `cmd_fetch_batch` → `_fetch_jobs_for_grading` + `_build_batch_grade_prompt` | `jd_grade_helper.py` |
| 5 | Refactor `cmd_write` → `_validate_and_upsert_single` | `jd_grade_helper.py` |
| 6 | Refactor `cmd_write_batch` → `_validate_and_upsert_batch` | `jd_grade_helper.py` |
| 7 | Create `_get_kimi_client` + `_call_kimi_api` | `jd_grade_helper.py` |
| 8 | Create `cmd_grade` | `jd_grade_helper.py` |
| 9 | Create `cmd_grade_batch` | `jd_grade_helper.py` |
| 10 | Update `build_parser` + `main` | `jd_grade_helper.py` |
| 11 | Add `KIMI_API_KEY`, `KIMI_BASE_URL`, `KIMI_MODEL` to `.env.example` (keep existing `LLM_*` vars — they're used by the deprecated `src/llm/client.py`) | `.env.example` |
| 12 | Update file docstring | `jd_grade_helper.py` |

---

## 10. Testing Plan

### New unit tests (~15 tests)

**JSON extraction:**
1. `test_extract_json_plain` — clean JSON object
2. `test_extract_json_markdown_fenced` — JSON in ```json blocks
3. `test_extract_json_with_preamble` — text before JSON
4. `test_extract_json_failure` — raises ValueError

**Prompt building (after refactor):**
5. `test_build_single_grade_prompt_contains_rubric`
6. `test_build_single_grade_prompt_contains_resume`
7. `test_build_single_grade_prompt_no_write_instructions`

**Grade commands (mock API):**
8. `test_cmd_grade_dry_run` — prints prompt, no API call
9. `test_cmd_grade_api_failure` — mock API raises, verify exit(1)
10. `test_cmd_grade_malformed_json` — mock API returns garbage, verify exit(1)
11. `test_cmd_grade_valid_response` — mock API returns valid JSON, verify DB upsert
12. `test_cmd_grade_stores_kimi_model` — verify model='kimi' in upserted row
13. `test_cmd_grade_truncated_response` — mock API returns `finish_reason='length'`, verify warning printed to stderr
14. `test_cmd_grade_batch_dry_run`
15. `test_cmd_grade_batch_valid_response`
16. `test_cmd_grade_batch_partial_failure`

**Regression:** All 5 existing tests must still pass.

**Mock pattern:** Use `monkeypatch` to replace `_call_kimi_api` (returns `(answer, reasoning, finish_reason)` tuple), `get_db`, and `_read_candidate_inputs`. The prompt-building functions (`_build_single_grade_prompt`, `_build_batch_grade_prompt`) take pre-read `career_profile` and `candidate_preferences` strings as arguments (not calling `_read_candidate_inputs` internally), so mocking `_read_candidate_inputs` at the `cmd_grade` level is sufficient.

### Manual smoke test

```bash
# Dry run
python scripts/jd_grade_helper.py grade <real_job_id> --dry-run

# Actual grade
python scripts/jd_grade_helper.py grade <real_job_id>

# Verify in DB
python -c "
from src.storage.supabase_client import SupabaseClient
db = SupabaseClient()
print(db.client.table('requirement_matches').select('*').eq('job_id', '<id>').eq('model', 'kimi').execute().data)
"
```

---

## 11. Potential Challenges

1. **Token budget underruns** — If `finish_reason == 'length'`, JSON is truncated. Detect and warn user to increase `--max-tokens`.
2. **NVIDIA NIM rate limits** — No automatic retry. Error messages include HTTP status.
3. **Prompt drift** — Refactoring eliminates this by sharing `_build_*_grade_prompt` between `fetch` and `grade` commands.
4. **Windows encoding** — Already handled (stdout reconfigure + utf-8 file reads).
5. **Reasoning content field** — Accessed via `model_extra['reasoning_content']`. Non-critical if field name changes.

---

## 12. Review Changelog

Fixes applied from code review (2026-03-10):

| # | Finding | Fix |
|---|---------|-----|
| 1 | `coverage` column ambiguity | Added explicit note: coverage is NOT written to DB, only computed for display |
| 2 | Missing try/except in single upsert | `_validate_and_upsert_single` must wrap DB upsert in try/except |
| 3 | `--thinking` argparse anti-pattern | Switched to `BooleanOptionalAction` (Python 3.9+) |
| 4 | JSON array fallback omitted | Documented as intentional (grade output is always an object) |
| 5 | `normalize_jd_requirements` inconsistency | `_fetch_jobs_for_grading` must call it (fixing existing `cmd_fetch_batch` gap) |
| 6 | Batch token default too tight | Changed `grade-batch` default from 24,576 to 32,768 |
| 7 | `model='kimi'` injection point unclear | Clarified: passed by `cmd_grade`/`cmd_grade_batch`, not inside helpers |
| 8 | No `finish_reason='length'` test | Added `test_cmd_grade_truncated_response` |
| 9 | Mock target ambiguity | Clarified: `_build_*_grade_prompt` takes pre-read strings as args, not calling `_read_candidate_inputs` internally |
| 10 | `.env.example` naming conflict | Noted: keep existing `LLM_*` vars, add new `KIMI_*` vars alongside |
