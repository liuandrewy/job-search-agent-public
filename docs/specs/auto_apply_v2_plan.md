# Auto-Apply v2 — Human-in-the-Loop Plan

**Created:** 2026-03-24
**Status:** Planning

---

## Summary

Evolve auto-apply from an automated batch pipeline to a **human-supervised, one-at-a-time** workflow where Claude and the user collaborate on each submission. Every application gets visual review, email confirmation, and CRM tracking before moving to the next.

## What Changed (Lessons from v1)

| Issue | Root Cause | Fix |
|-------|-----------|-----|
| Multiple apps to same company (e.g., DoorDash x2) | `one per company per pass` dedup only works within a single run; re-runs or batch ordering can still double up | Enforce **strict 1 per company** across all historical apply_queue + applications |
| Optional cover letter fields submitted empty | form_prober skips *required* cover letters but lets optional ones through — empty cover letter looks unprofessional | Treat **any cover letter field** (required OR optional) as complex → skip |
| No visual verification before submit | Batch mode auto-clicked submit without human review | Screenshot + user confirmation required before every submit click |
| No email confirmation check | Applied and moved on — some apps may be gated behind email verification | Check Gmail after each submit for confirmation email |
| No configurable quality floor | min_coverage=50 hardcoded, no judge score filter, no location filter | Ask user for min_judge_score, min_coverage, location_bucket(s) at session start |

## New Workflow

### Phase 0: Session Setup (Interactive)
1. Claude asks user for:
   - **Min coverage score** (e.g., 65%)
   - **Min judge score** (e.g., `good_fit` or `strong_fit`)
   - **Location bucket(s)** (e.g., `sf`, `ny`, `austin`, `seattle`, `remote`)
2. Query DB for jobs matching all criteria
3. Show user: total count + top 10 jobs (title, company, coverage, judge verdict)
4. User confirms to proceed (or adjusts criteria)

### Phase 1: Select + Probe (Unchanged)
- Fetch eligible jobs with new filters applied
- Probe forms via API/HTML scrape
- Classify as simple/complex
- **NEW:** Any cover letter field (even optional) → complex → skip

### Phase 2: Submit Loop (One at a Time, Human-in-the-Loop)
For each simple job:
1. **Navigate** — Open Greenhouse/Lever form in Chrome CDP (logged in as user)
2. **Fill** — Standard fields, auto-answers, resume upload
3. **Screenshot** — Full-page screenshot, show to user via Claude
4. **User Review** — User confirms form looks correct, or flags issues
5. **Submit** (if approved) — Click submit
6. **Post-submit screenshot** — Capture confirmation/error page
7. **Email check** — Poll Gmail MCP for confirmation email (10s wait, then every 15s up to 60s)
8. **CRM update** — If confirmed, create application in CRM as `applied`
9. **Code fix** — If anything went wrong (wrong field, missed dropdown, etc.), fix the Python code before next submission
10. **Next job** — Repeat

### Phase 3: Session Summary
- Total applied, skipped, errored
- Any code fixes made during the session

## Technical Changes

### 1. Strict One-Per-Company (job_selector.py)
- Current: dedup within the current batch only
- New: query `applications` table + `apply_queue` (any status) for the company name. If any prior attempt exists, **skip the company entirely**.

### 2. Cover Letter = Complex (form_prober.py)
```python
# Current: only complex if required
if 'cover' in label_lower and 'letter' in label_lower:
    if required:
        ...

# New: any cover letter field = complex
if 'cover' in label_lower and 'letter' in label_lower:
    result.has_cover_letter = True
    result.complexity = 'complex'
    return result
```

### 3. Chrome CDP Instead of Playwright (browser_submitter.py)
- Already using Chrome CDP via `src/utils/chrome_cdp.py` for connection
- Playwright connects over CDP — this is fine architecturally
- Key: use the **JobSearchBot profile** that's logged into Gmail
- This gives us: anti-bot cookies, Gmail access, persistent sessions

### 4. Gmail Confirmation Check (NEW — via Gmail MCP)
After each submission, use **Gmail MCP tools** (not browser navigation):
- `gmail_search_messages` with query `from:greenhouse.io newer_than:5m` (refine with company name)
- Wait 10s after submit, then poll every 15s, up to 60s (4 attempts)
- If found, `gmail_read_message` to get subject + body snippet as confirmation
- If not found after 60s → flag to user ("no confirmation email — may be email-verification gated")
- **Why MCP over browser:** Zero interference with Greenhouse tab, <1s per call, structured JSON, no DOM scraping of Gmail's obfuscated SPA
- The email is **secondary confirmation** — the Greenhouse confirmation page is the primary success signal

### 5. Interactive Session via Claude Code
The `scripts/auto_apply.py` batch script becomes a **setup tool only** (probing, filtering). The actual submission loop runs interactively through Claude Code conversation:
- Claude navigates the browser via Playwright MCP or CDP
- Takes screenshots and shows them in conversation
- User says "looks good" or "fix X"
- Claude submits, checks email, updates CRM

### 6. Configurable Filters
Add to session setup:
- `--min-judge-score` (maps to judge_reviews.verdict: strong_fit > good_fit > marginal > poor_fit)
- `--location` (comma-separated buckets)
- These become WHERE clauses in the job selection query

## Files to Modify

| File | Change |
|------|--------|
| `src/apply/job_selector.py` | Strict cross-run company dedup, add judge score + location filters |
| `src/apply/form_prober.py` | Cover letter = always complex (drop `if required` gate) |
| `src/apply/browser_submitter.py` | Add screenshot capture, remove batch auto-submit, add Gmail check |
| `scripts/auto_apply.py` | Add --min-judge-score, --location flags; make submit phase interactive |

## Decisions

- **Judge score required:** Jobs must have a judge_reviews entry to be eligible. No fallback to coverage-only.
- **Greenhouse only (for now):** Lever and Ashby are backlogged until Greenhouse workflow is solid.

## Backlog

- **Lever API submission** — works via public `/apply` endpoint, no browser needed. Revisit after Greenhouse is stable.
- **Ashby support** — needs form probing research. No current implementation.
- **Screenshot delivery:** Playwright `page.screenshot()` saves to file — Claude reads the file. Or use Playwright MCP `browser_take_screenshot` for inline display?

## Open Questions

1. ~~**Gmail check method:** Navigate to Gmail in browser vs. use Gmail MCP tool?~~ **Resolved: Gmail MCP.** Zero browser interference, faster, more reliable.
