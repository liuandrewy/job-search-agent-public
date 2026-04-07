# Implementation Plan: Path B Hybrid Architecture

**PRD:** `docs/specs/auto_apply_v3_prd.md`
**Status:** Phase 1-3 built and tested (191 tests, E2E dry-run + live browser verified). This plan covers the hybrid upgrade.

---

## What Exists (do not rebuild)

| File | What it does |
|------|-------------|
| `src/apply/orchestrator.py` (1230 LOC) | Full state machine, all 14 phases implemented. NAVIGATE→SUBMIT use FormFiller. ASSESS/FILL use `claude -p`. REVIEW/CONFIRM use `input()` (broken in Claude Code Bash — the reason for hybrid). |
| `src/apply/llm_client.py` | `call_llm()` → `subprocess.run(["claude", "-p", "-", ...])`. Strips `ANTHROPIC_API_KEY` from env so it uses subscription. UTF-8 stdin pipe. Retry with JSON parse. |
| `src/apply/prefilter.py` | Title/domain/salary/company dedup. Currently has ATS routing gate (removes unsupported ATS). |
| `src/apply/validator.py` | Deterministic identity/zip/required/salary/qualification/URL/education checks. |
| `src/apply/logger_io.py` | Session state read/write/validate, apply log, skip log, validator log, free response log. |
| `src/apply/jd_assessor.py` | ASSESS phase prompt + salary override gate. |
| `src/apply/field_resolver.py` | `resolve_unknown_field()` (Haiku) + `draft_short_essay()` (Sonnet). |
| `src/apply/form_filler.py` | FormFiller class: navigate, scan_fields, fill_text, fill_react_select, upload_resume, click_submit, etc. |
| `src/apply/answer_profile.py` | PROFILE dict, ANSWER_PATTERNS, match_answer(), classify_questions(). |
| `scripts/auto_apply_v3.py` | CLI entry point. |

---

## Step 1: IPC Module

**File:** `src/apply/ipc.py` (~100 LOC)
**Tests:** `tests/unit/test_ipc.py`

```python
REQUEST_PATH = '_v3_request.json'
RESPONSE_PATH = '_v3_response.json'

def write_request(request: dict) -> None:
    """Write IPC request and clear any stale response."""

def poll_response(timeout_seconds: int = 300, interval: float = 2.0) -> dict:
    """Block until _v3_response.json appears. Returns parsed response.
    Raises TimeoutError after timeout_seconds."""

def read_request() -> dict | None:
    """Non-blocking read of _v3_request.json. Returns None if not present."""

def write_response(response: dict) -> None:
    """Write IPC response and delete request file."""

def cleanup() -> None:
    """Delete both IPC files."""
```

Key details:
- Atomic writes via tempfile + rename (prevents partial reads)
- `poll_response` checks every `interval` seconds, returns dict or raises `TimeoutError`
- Request includes monotonic `id` field for matching
- Both files are in project root (same as `_session_state.json`)

**Test cases:**
- Write request → read request → returns same data
- Write request → write response → poll returns response
- Poll with no response → TimeoutError after short timeout
- Concurrent write safety (tempfile + rename)
- Cleanup removes both files
- Stale response from previous request is cleared on new write_request

---

## Step 2: REVIEW + CONFIRM via IPC

**File:** `src/apply/orchestrator.py` (modify existing)

Replace the `input()` calls in REVIEW and CONFIRM phases with IPC:

### REVIEW phase (currently ~lines 990-1040):
```python
# BEFORE (broken in Claude Code Bash):
choice = input('[a]ccept / [e]dit / [s]kip job > ')

# AFTER:
from src.apply.ipc import write_request, poll_response
screenshot = await ff.screenshot('review')
write_request({
    'id': f'review_{rank}',
    'type': 'review',
    'job': {'company': company, 'title': title, 'rank': rank},
    'fields': fields_for_review,   # list of field dicts with status
    'essays': essay_qa,            # list of essay Q&A dicts
    'validator_result': None,      # not yet validated
    'screenshot_path': screenshot,
})
try:
    response = poll_response(timeout_seconds=300)
except TimeoutError:
    return {'outcome': 'manual', 'reason': 'Review timeout (no parent response)'}

if response.get('action') == 'skip':
    return {'outcome': 'manual', 'reason': 'User skipped at review'}
# Apply any field edits from response
for field_id, new_value in response.get('field_edits', {}).items():
    await ff.fill_text(field_id, new_value)
```

### CONFIRM phase (currently ~lines 1050-1070):
```python
# BEFORE:
answer = input('Submit? [y/n/inspect]: ')

# AFTER:
screenshot = await ff.screenshot('confirm')
write_request({
    'id': f'confirm_{rank}',
    'type': 'confirm',
    'job': {'company': company, 'title': title, 'rank': rank},
    'fields': current_fields,
    'validator_result': {'passed': val_result.passed, ...},
    'screenshot_path': screenshot,
})
response = poll_response(timeout_seconds=300)
if not response.get('approved'):
    return {'outcome': 'manual', 'reason': 'User declined at confirm'}
```

### Fallback for terminal mode:
Keep `input()` as fallback when `--interactive` flag is passed (running from real terminal, not Claude Code). Check: `if sys.stdin.isatty(): use input() else: use IPC`.

---

## Step 3: OPEN_FORM via Subagent (ATS-agnostic)

**File:** `src/apply/orchestrator.py` (modify OPEN_FORM phase)

Replace the per-ATS click code with a single `claude -p` call:

```python
from src.apply.llm_client import call_llm

# The subagent has Playwright MCP — it can see and click the page
open_result = call_llm(
    system=OPEN_FORM_PROMPT,
    user_message=f"Job URL: {url}\nATS: {ats}\nCompany: {company}\nRole: {title}",
    model="sonnet",
    max_tokens=500,
)
# Returns: {"status": "form_open"|"multi_page"|"captcha"|"error", "details": "..."}
```

**OPEN_FORM_PROMPT** (store in `src/apply/orchestrator.py` or separate constants file):
```
You are opening a job application form. The browser is already on the job page.

1. Call browser_snapshot() to see the current page.
2. Find the Apply/Application button and click it using browser_click().
3. Wait 3 seconds, then browser_snapshot() again to verify the form loaded.
4. If you see a MyGreenhouse autofill button, click it.
5. If you see email verification inputs, look for the code in the page and enter it.
6. If you see a CAPTCHA, return {"status": "captcha", "details": "type of captcha"}.
7. If the form requires multiple pages/steps (Workday-style), return {"status": "multi_page"}.
8. If the form is now open and visible, return {"status": "form_open"}.
9. If something went wrong, return {"status": "error", "details": "what happened"}.

Respond with ONLY the JSON status object.
```

Handle results:
- `form_open` → continue to SCAN
- `multi_page` → manual pile
- `captcha` → write IPC escalation → parent shows user → user solves → retry subagent
- `error` → manual pile

**Remove from prefilter.py:** The ATS routing gate (`_ats_provider not in {greenhouse, ashby, lever}`). All ATS types now pass pre-filter. The subagent handles any ATS.

---

## Step 4: Essays via Free-Response Skill

**File:** `src/apply/field_resolver.py` (modify `draft_short_essay`)

Replace the inline essay prompt with a `claude -p` call that invokes the free-response skill:

```python
def draft_short_essay(question_text, company, title, jd_context, **kwargs):
    result_text = call_llm_text(  # new: returns raw text, not JSON
        system="",  # no system prompt — the skill IS the system prompt
        user_message=(
            f"Read .claude/skills/free-response/SKILL.md and follow every instruction in it.\n\n"
            f"Company: {company} | Role: {title}\n"
            f"JD:\n{jd_context[:4000]}\n\n"
            f"Question: {question_text}\n"
            f"Max length: 500 characters\n\n"
            f"Draft the answer. Return ONLY the answer text, no JSON wrapper."
        ),
        model="sonnet",
        max_tokens=1000,
    )
    return {'draft': result_text, 'source': 'free_response_skill', 'category': 'unknown'}
```

**New function in `llm_client.py`:** `call_llm_text()` — same as `call_llm()` but returns raw text instead of parsing JSON. For essay drafts, the response IS the text, not JSON-wrapped.

```python
def call_llm_text(system, user_message, model="sonnet", max_tokens=1000) -> str:
    """Like call_llm but returns raw text response (no JSON parsing)."""
    # Same subprocess logic, but return result.stdout.strip() directly
```

---

## Step 5: Parent Monitor Skill

**File:** `.claude/skills/v3-monitor/SKILL.md` (new)

This skill tells the parent Claude Code session how to monitor and interact with the orchestrator.

```markdown
---
name: v3-monitor
description: Monitor Path B orchestrator and handle IPC requests
---

# Path B Monitor

## Launch
1. Run orchestrator in background:
   Bash("python scripts/auto_apply_v3.py --execute --limit 25", run_in_background=True)
2. Enter monitoring loop (poll every 5 seconds)

## Monitoring Loop
1. Read `_v3_request.json` (if exists)
2. Based on request type:

### type: review
- Read screenshot at `screenshot_path`
- Show user the field summary table from `fields`
- Show any flagged fields with proposed answers
- Show any essay drafts
- Ask user: approve all / edit specific fields / skip job
- Write response:
  {"id": "req_id", "approved": true, "field_edits": {}, "action": "proceed"}

### type: confirm
- Read screenshot at `screenshot_path`
- Show user pre-submit summary
- Ask: "Submit [company] — [role]? (y/n)"
- Write response:
  {"id": "req_id", "approved": true/false, "action": "proceed/skip"}

### type: escalation
- Read context and reason
- Take browser_snapshot() for current state
- Help user resolve (CAPTCHA: show screenshot, user solves manually)
- Write response with resolution

## Session End
- When orchestrator exits, read `_session_state.json`
- Report: X submitted, Y hidden, Z manual, W skipped
- Update `docs/auto_apply_log.md` session header if needed
```

---

## Step 6: Integration Test

**Verification sequence:**

1. **IPC unit tests** — `py -m pytest tests/unit/test_ipc.py -v`
2. **Existing tests still pass** — `py -m pytest tests/unit/test_prefilter.py tests/unit/test_validator.py tests/unit/test_logger_io.py tests/unit/test_llm_client.py tests/unit/test_jd_assessor.py tests/unit/test_field_resolver.py -v`
3. **OPEN_FORM subagent test** — Navigate to a known Greenhouse job, call the OPEN_FORM subagent, verify it clicks Apply
4. **Free-response subagent test** — Call `draft_short_essay` with a real question, verify it reads the skill and essay bank
5. **IPC round-trip test** — Orchestrator writes review request, manually write response file, verify orchestrator continues
6. **Parent monitor test** — Launch orchestrator, have parent session handle one REVIEW and one CONFIRM
7. **Full 3-job pipeline** — 1 hide + 1 manual + 1 submit with parent monitoring

---

## Implementation Order

| Step | Files | Depends on | Can parallelize? |
|------|-------|------------|-----------------|
| 1. IPC module | `src/apply/ipc.py`, `tests/unit/test_ipc.py` | Nothing | Yes |
| 2. REVIEW/CONFIRM via IPC | `src/apply/orchestrator.py` | Step 1 | No |
| 3. OPEN_FORM subagent | `src/apply/orchestrator.py` | Nothing | Yes (parallel with 1) |
| 4. Essays via skill | `src/apply/field_resolver.py`, `src/apply/llm_client.py` | Nothing | Yes (parallel with 1,3) |
| 5. Parent monitor skill | `.claude/skills/v3-monitor/SKILL.md` | Steps 1-2 | No |
| 6. Integration test | Manual | Steps 1-5 | No |

**Steps 1, 3, 4 can run in parallel.** Then 2 and 5 sequentially. Then 6.

---

## Risk Mitigation

| Risk | Mitigation |
|------|-----------|
| `claude -p` subagent fails to find Apply button | Fallback: try generic `browser_click("Apply")` via Python first, subagent only if that fails |
| IPC timeout (parent not polling) | 5-minute timeout → manual pile with reason. Orchestrator never hangs indefinitely. |
| Subagent fills wrong field | Subagent for OPEN_FORM only clicks Apply. All field filling is still Python (deterministic). |
| Parent session context degrades | Parent only handles REVIEW/CONFIRM (short interactions). ~95% of work is Python + subagents. |
| Rate limiting on `claude -p` calls | Max ~4 calls per job (ASSESS + OPEN_FORM + 1-2 field resolves). 25 jobs = ~100 calls. Well within subscription limits. |
| Free-response skill returns kill-list phrases | Validator checks for kill-list phrases. If found, BLOCK → auto-fix or manual. |
