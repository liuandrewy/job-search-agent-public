# PRD: Deterministic Auto-Apply Orchestrator (Path B) — Hybrid Architecture

## Context

The current auto-apply system (Path A) uses a Claude Code skill document where a single LLM self-orchestrates the entire application workflow. After ~10 jobs per session, the LLM degrades — skipping validation (4/7 jobs), pre-submit confirmation (5/7), logging (0/2 validator runs logged, 0/3 essays logged), and completion gates. An April 3 session audit found violations in every single application.

Root cause: every step — including mandatory compliance gates — is an LLM judgment call. The LLM can and does skip steps as context fills with form HTML. Adding more instructions to the skill doc doesn't help; the instructions were already clear.

Enterprise-grade agent systems (Anthropic's own guidance, Temporal/Step Functions deployments) solve this by inverting control: **Python controls flow, LLM is a subroutine.**

### Evolution from v1 to Hybrid

**v1 (built, tested):** Python orchestrator calls `claude -p` subprocesses for LLM judgment. Works, but `claude -p` subagents are blind (no browser vision for form interaction) and `input()` fails in Claude Code Bash (no interactive REVIEW/CONFIRM).

**Hybrid (this revision):** Three-layer architecture:
1. **Python orchestrator** — deterministic backbone, compliance gates, state machine
2. **`claude -p` subagents** — stateless LLM tasks (JD assessment, field resolution, essay drafting). Each starts fresh (no context degradation). Has full Playwright MCP + file access + shares Chrome CDP with Python.
3. **Parent Claude Code session** — user-facing decisions (REVIEW, CONFIRM), escalation handling, monitoring. Communicates with Python via file-based IPC.

Key discovery: `claude -p` subprocesses have **full Playwright MCP access** and share the same Chrome CDP instance (port 9222) as the Python orchestrator. They can `browser_snapshot()`, `browser_click()`, `browser_fill_form()` on the same page Python just navigated to. This enables ATS-agnostic form opening and visual form interaction without per-ATS hardcoding.

Critical fix: `ANTHROPIC_API_KEY` must be stripped from the subprocess environment so `claude -p` uses the user's subscription (free) instead of the API key (paid credits).

## Goals

1. **Zero skippable compliance gates.** Validation, user confirmation, logging, and state updates are Python function calls in a hardcoded sequence — not LLM decisions.
2. **No context degradation.** Each LLM call is an isolated `claude -p` subprocess. Job 50 gets the same quality as job 1.
3. **ATS-agnostic form opening.** Subagents see the page and click "Apply" — no per-ATS hardcoding needed.
4. **Free-response skill integration.** Essay drafting uses the existing `.claude/skills/free-response/SKILL.md` via `claude -p`, with full essay bank and review pass access.
5. **Interactive user review.** Parent Claude Code session handles REVIEW/CONFIRM, showing field tables and getting y/n in natural conversation.
6. **Coexistence with Path A.** Shared state files, DB tables, Chrome profile.

## Non-Goals

- Replacing Path A for complex multi-page forms (Workday, iCIMS multi-step).
- Fully autonomous submission (user always confirms before submit).

---

## Architecture

```
┌───────────────────────────────────────────────────────────────┐
│  Parent Claude Code Session (user-facing)                      │
│  - Launches Python orchestrator via Bash (background)          │
│  - Polls _v3_request.json for escalations                      │
│  - Shows REVIEW tables to user, gets y/n                       │
│  - Handles CAPTCHA escalations (browser_snapshot → user)       │
│  - Reports session summary when orchestrator finishes          │
└───────────────────────┬───────────────────────────────────────┘
                        │  file IPC: _v3_request.json / _v3_response.json
                        │
┌───────────────────────▼───────────────────────────────────────┐
│  Python Orchestrator (deterministic backbone)                   │
│  scripts/auto_apply_v3.py → src/apply/orchestrator.py          │
│                                                                 │
│  INIT ──── Python: fetch queue from Supabase                    │
│  PRE_FILTER ── Python: regex, salary, company dedup (no LLM)   │
│  NAVIGATE ──── Python: FormFiller.navigate()                    │
│  READ_JD ──── Python: DB lookup                                 │
│  ASSESS ──── claude -p subagent (Sonnet, JD assessment)         │
│  OPEN_FORM ── claude -p subagent (browser_snapshot + click)     │
│  SCAN ──── Python: FormFiller.scan_fields() + classify_questions│
│  FILL (known) ── Python: FormFiller + PROFILE dict              │
│  FILL (essays) ── claude -p subagent (free-response skill)      │
│  FILL (unknowns) ─ claude -p subagent (Haiku, field resolver)   │
│  REVIEW ──── ★ IPC to parent: write request, wait for response  │
│  VALIDATE ── Python: deterministic checks against PROFILE       │
│  CONFIRM ─── ★ IPC to parent: write request, wait for response  │
│  SUBMIT ──── Python: FormFiller.click_submit()                  │
│  LOG ──── Python: unconditional file writes + DB inserts         │
│  NEXT ──── Python: increment rank, compaction at 25             │
└───────────────────────────────────────────────────────────────┘
        │
        │  subprocess: claude -p - --model {model}
        │  (stdin pipe, strips ANTHROPIC_API_KEY from env)
        │
┌───────▼───────────────────────────────────────────────────────┐
│  claude -p Subagents (stateless, fresh per call)               │
│  - Full Playwright MCP (browser_snapshot, browser_click, etc.) │
│  - Full file access (Read, Glob, WebSearch)                    │
│  - Shares Chrome CDP on port 9222 with Python orchestrator     │
│  - Uses subscription auth (not API credits)                    │
│  - Each call starts fresh: zero context degradation            │
│                                                                 │
│  Tasks:                                                         │
│  - ASSESS: Read JD, decide PROCEED/HIDE/MANUAL                 │
│  - OPEN_FORM: browser_snapshot, find Apply button, click it     │
│  - FILL (essays): Read free-response skill, draft answer        │
│  - FILL (unknowns): Answer form question from PROFILE facts     │
│  - ESCALATION: Debug broken form, handle unexpected state       │
└─────────────────────────────────────────────────────────────────┘
```

---

## File-Based IPC Protocol

### Request (_v3_request.json)

Written by Python orchestrator when it needs user input. Python blocks (polls) until response appears.

```json
{
  "id": "req_001",
  "type": "review|confirm|escalation",
  "job": {"company": "Percepto", "title": "Chief of Staff", "rank": 3},
  "fields": [
    {"idx": 1, "label": "First Name", "value": "Andrew", "status": "ok"},
    {"idx": 8, "label": "3+ yrs PM?", "value": "No", "status": "flag",
     "reasoning": "~1yr PM, never stretch"}
  ],
  "essays": [
    {"field_id": "abc123", "question": "Why this company?",
     "draft": "...", "source": "essay_bank"}
  ],
  "validator_result": {"passed": true, "issues": [], "fields_checked": 8},
  "screenshot_path": "_apply_screenshots/percepto_review.png"
}
```

### Response (_v3_response.json)

Written by parent Claude Code session after user interaction.

```json
{
  "id": "req_001",
  "approved": true,
  "field_edits": {"8": "No"},
  "essay_edits": {},
  "action": "proceed|skip|edit"
}
```

### Escalation Request

```json
{
  "id": "req_002",
  "type": "escalation",
  "reason": "CAPTCHA detected after clicking Apply",
  "job": {"company": "Gradient Labs", "title": "BizOps Lead"},
  "context": "Ashby form, hCaptcha iframe visible after Apply click"
}
```

### Polling Protocol

- Python writes `_v3_request.json` and then polls for `_v3_response.json` every 2 seconds (timeout: 5 minutes)
- Parent Claude Code checks `_v3_request.json` every 5 seconds (via loop/polling pattern)
- After parent writes response, it deletes `_v3_request.json` to signal completion
- Python reads response, deletes `_v3_response.json`, continues

---

## Detailed Phase Design

### INIT
- **Code:** `job_selector.fetch_eligible_jobs(db)` (existing, already modified to include `description_full`, `salary_min`, `salary_max`)
- **Resume:** `_session_state.json` + `--resume` flag
- **Output:** Print queue summary, first 10 jobs with coverage/ATS

### PRE_FILTER
- **Code:** `src/apply/prefilter.py` (existing, already built)
- **All ATS types pass.** The v1 ATS routing gate is removed. Subagents handle any ATS via browser vision.
- **Remaining gates:** Title auto-hide, domain keywords, salary floor, company dedup, blocked companies
- **Multi-page ATS detection deferred to OPEN_FORM** — subagent will discover if the form requires multiple pages and route to manual if so.

### NAVIGATE
- **Code:** `FormFiller.navigate(url)` (existing)
- **Dead links → auto-hide** (100% were ultimately hidden in log data)

### READ_JD
- **Code:** `job['description_full']` from DB, fallback to page text
- **Salary extraction + floor gate** (existing)

### ASSESS (subagent)
```
claude -p - --model sonnet
```
**Prompt:** System prompt with candidate profile + decision rules. User message with title, company, location, coverage, salary, JD text.
**Returns:** JSON `{"decision": "PROCEED"|"HIDE"|"MANUAL", "reason": "..."}`
**Post-LLM Python gate:** Salary floor override if salary found.

### OPEN_FORM (subagent — ATS-agnostic)
```
claude -p - --model sonnet
```
**Prompt:** "Use browser_snapshot to see the current page. Find and click the Apply/application button. Handle any CAPTCHA or email verification you encounter. If the form requires multiple pages (e.g. Workday), return `{\"status\": \"multi_page\"}`. If successful, return `{\"status\": \"form_open\"}`."

The subagent:
1. Calls `browser_snapshot()` — sees the page
2. Identifies the Apply button (works for any ATS — Greenhouse, Ashby, Lever, Workday, Comeet, custom)
3. Calls `browser_click()` on it
4. Handles ATS-specific quirks it sees (MyGreenhouse autofill, email verification, CAPTCHA)
5. Returns status JSON

**On multi_page:** Route to manual pile (too complex for deterministic fill)
**On CAPTCHA:** Write escalation request → parent shows user → user solves → subagent continues
**On form_open:** Python continues to SCAN

### SCAN
- **Code:** `FormFiller.scan_fields()` + `classify_questions()` (existing)
- **Complexity gate:** Cover letter → manual; >5 unknowns → manual; >2 long essays → manual

### FILL (known fields — Python)
- Standard fields from PROFILE dict
- Auto-answerable from `match_answer()` patterns
- Resume upload, name casing, checkboxes

### FILL (essays — subagent with free-response skill)
```
claude -p - --model sonnet
```
**Prompt:** "Read `.claude/skills/free-response/SKILL.md` and follow it. Company: {company} | Role: {title} | JD: {jd_text} | Question: {question_text} | Max chars: {limit}. Return the answer text only."

The subagent:
1. Reads the free-response skill
2. Checks essay bank (`memory/essay_*.md`)
3. Runs review passes (overclaiming, BS detection, kill list)
4. Returns draft text

Python fills the field with the draft. Always marked for REVIEW.

### FILL (unknown fields — subagent)
```
claude -p - --model haiku
```
**Prompt:** System prompt with PROFILE facts + honesty rules. "Question: {text}, Options: {list}. Return JSON."
**Returns:** `{"answer": "...", "confidence": "...", "reasoning": "..."}`

Low-confidence → marked for REVIEW.

### REVIEW (IPC to parent)
Python:
1. Takes screenshot of filled form
2. Writes `_v3_request.json` with type `review`, field table, essay drafts, screenshot path
3. Blocks polling for `_v3_response.json`

Parent Claude Code:
1. Reads request
2. Shows user the field summary table + any flagged fields/essays
3. User approves, edits, or skips
4. Writes response

Python reads response, applies any edits via `FormFiller.fill_text()`, continues.

### VALIDATE
- **Code:** `validator.validate_fields()` (existing, deterministic)
- **Re-scan fields** on current page (never re-navigate)
- **Auto-fix:** zip, name casing, LinkedIn URL prefix
- **Always logs** to `docs/validator_log.md`

### CONFIRM (IPC to parent)
Python:
1. Writes `_v3_request.json` with type `confirm`, final field summary, validator result
2. Blocks polling for response

Parent: Shows summary, asks "Submit? (y/n)", writes response.

### SUBMIT
- **Code:** `FormFiller.click_submit()` (existing)
- **Post-submit verification:** URL + body text checks
- **Screenshot** for records

### LOG (unconditional)
All logging is Python — session state, apply log, skip log, validator log, free response log, CRM insert. Called from one place. Cannot be skipped.

### NEXT
- Increment rank, compaction at 25 jobs
- On compaction: save state, exit process

---

## What's Already Built (v1)

These files exist and are tested (191 unit tests passing):

| File | LOC | Status |
|------|-----|--------|
| `scripts/auto_apply_v3.py` | 80 | CLI entry point |
| `src/apply/orchestrator.py` | 1230 | State machine with all phases implemented |
| `src/apply/logger_io.py` | 313 | All log file I/O |
| `src/apply/prefilter.py` | 189 | Deterministic pre-filter |
| `src/apply/validator.py` | 250 | Deterministic validator |
| `src/apply/llm_client.py` | ~100 | Claude CLI wrapper (subprocess, strips API key, UTF-8, stdin pipe) |
| `src/apply/jd_assessor.py` | 131 | ASSESS phase |
| `src/apply/field_resolver.py` | 191 | Unknown field + essay resolution |
| `src/apply/form_filler.py` | ~470 | FormFiller class (pre-existing) |
| `src/apply/answer_profile.py` | ~850 | PROFILE + patterns (pre-existing) |

## What Needs to Change for Hybrid

| Change | Files | Description |
|--------|-------|-------------|
| IPC protocol | `src/apply/ipc.py` (new) | Write/read/poll `_v3_request.json` / `_v3_response.json` |
| REVIEW via IPC | `src/apply/orchestrator.py` | Replace `input()` with IPC request + poll |
| CONFIRM via IPC | `src/apply/orchestrator.py` | Replace `input()` with IPC request + poll |
| OPEN_FORM via subagent | `src/apply/orchestrator.py` | Replace per-ATS click code with `claude -p` subagent that uses browser_snapshot + browser_click |
| FILL essays via skill | `src/apply/field_resolver.py` | Replace `draft_short_essay()` with `claude -p` invocation of free-response skill |
| Remove ATS gate | `src/apply/prefilter.py` | Remove ATS provider check (all ATS now supported via subagent) |
| Parent monitor skill | `.claude/skills/v3-monitor/SKILL.md` (new) | Skill for parent session to monitor orchestrator + handle IPC |
| Escalation handling | `src/apply/orchestrator.py` | Write escalation requests for CAPTCHA, broken forms |

---

## Parent Session Monitor Skill

When user says "launch path b" or "auto-apply v3":

1. Launch Python orchestrator in background
2. Enter monitoring loop:
   - Every 5 seconds, check `_v3_request.json`
   - If request found:
     - `review`: Show field table + essays to user, get approval
     - `confirm`: Show pre-submit summary, get y/n
     - `escalation`: Show context, help user resolve (CAPTCHA, broken form)
   - Write response to `_v3_response.json`
3. When orchestrator process ends, read `_session_state.json` and report summary

---

## Verification Plan

1. **Unit tests** (existing 191 pass) — prefilter, validator, logger_io, llm_client, jd_assessor, field_resolver
2. **IPC unit tests** — write request, poll response, timeout handling, concurrent access
3. **Dry-run E2E** — Queue processing without browser (pre-filter only)
4. **Subagent E2E** — ASSESS with real JD via `claude -p` (tested, works on subscription)
5. **OPEN_FORM subagent test** — Navigate to a Greenhouse job, have subagent click Apply
6. **Free-response subagent test** — Invoke free-response skill via `claude -p` for a test question
7. **IPC integration** — Parent session launches orchestrator, handles one REVIEW request
8. **Full pipeline** — Process 3 jobs end-to-end with parent monitoring (1 hide, 1 manual, 1 submit)
9. **Compliance audit** — After 10-job session, verify all logs written, all states updated, zero skipped gates
