# Job Search Agent - Development Guide

## Project Overview
Job search pipeline that discovers Strategy & Ops roles, scores them via resume matching, and stores in Supabase.

## Architecture
- Python 3.11 pipeline running locally
- Supabase (Postgres) for storage
- Claude Code resume matching for job scoring (see `prompts/resume_match.md`)
- Next.js dashboard on Vercel

## Status Tracking

**At the start of every session**, read `STATUS.md` for active workstreams and known issues.

**Before ending a session** where you made meaningful changes (features, fixes, specs):
1. Update `STATUS.md` — add/move/update workstreams, update the date
2. New workstream → add under "Active Workstreams"
3. Completed workstream → move to "Completed" with date and summary
4. New issues discovered → add to "Backlog"

Do NOT update for: trivial questions, read-only exploration, or no-op sessions.

## Git Workflow
- Commit after completing each module
- Use conventional commits: feat:, fix:, test:, docs:
- Push after all your work is complete

## Testing
- Run `pytest tests/unit/ -v` for unit tests
- Run `pytest tests/ -v -m "not smoke"` for all non-network tests
- Smoke tests require real API credentials

## Environment
Copy .env.example to .env and fill in credentials.

## Key Files

### Config (src/config.py)
All environment variables and constants. Import from here.

### Storage (src/storage/supabase_client.py)
Supabase client with methods:
- `get_client()` - Get Supabase client
- `create_pipeline_run()` - Start a run
- `complete_pipeline_run()` / `fail_pipeline_run()` - End a run
- `log_pipeline_error()` - Log errors
- `get_active_companies()` - Fetch active companies
- `save_raw_jobs()` - Bulk insert raw jobs
- `upsert_job()` - Upsert to jobs table
- `upsert_company()` - Upsert company

### Filter Configuration (source_parameters table)
The `source_parameters` table in Supabase is the **source of truth** for all job filter lists
(title include/exclude, location patterns, search track keywords). The pipeline fails loudly
at startup if these parameters are missing.

- **To update filters:** Edit `SEED_DATA` in `scripts/seed_source_parameters.py`, then run it
- **Runtime overrides:** Edit rows directly in Supabase; changes take effect within 5 minutes (cache TTL)
- **Do NOT** add hardcoded filter defaults in `filters.py` — the DB is canonical

### LLM (src/llm/client.py) — DEPRECATED
Gemini-based fit scoring is deprecated. Current scoring pipeline:
- **Triage:** Claude Opus title-only PASS/FAIL (`scripts/triage_and_grade.py`)
- **JD Grading:** DeepSeek V3.2 requirement extraction + grading (`scripts/deepseek_parallel_extract_grade.py`)
- **Judge Review:** Kimi K2.5 blind assessment (`scripts/kimi_judge.py`)
- **Resume Match:** Claude Code agents via `prompts/resume_match.md` (batch scoring)

### Gradeable Filter (src/utils/gradeable.py)
Canonical definition of a "gradeable/judgeable" job — used by both DeepSeek grader and Kimi judge:
1. `triage_verdict = 'PASS'`
2. `passes_title_filter = true`
3. `description_full IS NOT NULL` (has a JD)
4. `duplicate_of IS NULL` (not a dupe)
5. `is_hidden = false`

Import `apply_gradeable_filters(query)` to apply all 5 predicates to any PostgREST query builder.
Each script adds its own exclusion on top: grader skips jobs already in `requirement_matches`, judge skips jobs already in `judge_reviews`.

### Utils
- `gradeable.py` - Shared gradeable job filter (see above)
- `token_extractor.py` - Extract ATS tokens from URLs
- `url_normalizer.py` - Normalize and clean URLs
- `logging_config.py` - Configure logging

## Database Tables

- `companies` - Tracked companies with ATS info
- `raw_jobs` - Raw job data from each run
- `jobs` - Deduplicated canonical jobs
- `job_sources` - Links raw jobs to canonical jobs
- `pipeline_runs` - Run history
- `pipeline_errors` - Error logs
- `applications` - Job applications with stage tracking
- `application_stage_history` - Every stage transition with timestamps (see below)

### Triage & Scoring Pipeline (jobs table)

The unified pipeline (`scripts/triage_and_grade.py`) runs in two phases:

**Phase 1 — Triage** (Claude Opus, title-only):
- Targets jobs where `resume_fit_score IS NULL`
- PASS → `resume_fit_score = 7`, FAIL → `resume_fit_score = 1`
- `triage_verdict` is auto-computed by DB trigger (`trg_set_triage_verdict`): PASS if score >= 6, FAIL otherwise
- **Do NOT** manually set `triage_verdict` — it is derived from `resume_fit_score` automatically

**Phase 2 — Grade + Judge** (both use shared gradeable filter from `src/utils/gradeable.py`):
- **DeepSeek grader** (`deepseek_parallel_extract_grade.py`): extracts JD requirements + grades them via DeepSeek V3.2 on OpenRouter → writes to `requirement_matches` table. Skips jobs already graded.
- **Kimi judge** (`kimi_judge.py`): blind independent review via Kimi K2.5 → writes to `judge_reviews` table (verdict: strong_fit/good_fit/marginal/poor_fit). Skips jobs already judged.

Launchable from the dashboard's JD Match page buttons or CLI:
```bash
py scripts/triage_and_grade.py              # full pipeline
py scripts/triage_and_grade.py --triage-only
py scripts/triage_and_grade.py --grade-only
py scripts/deepseek_parallel_extract_grade.py --limit 500 --concurrency 5  # grade only
py scripts/kimi_judge.py --unscored --concurrency 1                         # judge only
```

Env vars required: `ANTHROPIC_API_KEY` (triage), `OPENROUTER_API_KEY` (DeepSeek grader), `KIMI_API_KEY` (judge).

### Application Stage Tracking

The `application_stage_history` table logs every stage transition on the `applications` table. A trigger (`trg_application_stage_change`) fires on INSERT/UPDATE of `applications.stage` and:
1. Closes the previous stage row (`exited_at = now()`, `duration_hours` computed)
2. Opens a new row for the new stage

**`rejected_after_stage`** (on `applications`) records what stage the application was in before rejection. Auto-set by the trigger:
- `applied` → rejected without any response
- `screening` → rejected after recruiter screen
- `interview` → rejected after interview
- etc.

Stages: `saved`, `applied`, `screening`, `interview`, `offer`, `accepted`, `rejected_app`, `rejected_interview`, `withdrawn`

Note: `rejected` was split into `rejected_app` (never interviewed) and `rejected_interview` (reached screening/interview). Transition rules enforce which rejection type is valid from each stage.

Migrations: `043_application_stage_history.sql`, `044_rejected_after_stage.sql`, `045_triage_verdict_from_score.sql`

## Debugging & Bug Fixes

When fixing bugs, always verify the fix addresses the ROOT CAUSE, not just the surface symptom. Test the actual user-reported behavior path, not just the code path you changed. If a first fix does not work, re-read the original bug report before attempting a second fix.

### CRM Pipeline Design
Full architecture, component tree, data flow, and API reference: **`docs/crm-design.md`**

### Auto-Apply Pipeline

Automated job application system using a 3-layer approach: Python pattern matching for boilerplate, LLM judgment for complex fields, and self-healing corrections that improve the Python layer over time.

**When user says "apply", "auto-apply", "let's apply", "grab jobs", or similar:** Read `.claude/skills/auto-apply-orchestrator/SKILL.md` and follow its Session Init. That single skill drives the entire session — pre-filtering, form filling, CRM logging, and session state.

#### Key Files (in order of importance)
| File | Purpose | When to read |
|------|---------|-------------|
| **`.claude/skills/auto-apply-orchestrator/SKILL.md`** | Complete auto-apply workflow (queue, pre-filter, form fill, submit, CRM, state) | Start of every auto-apply session |
| **`docs/auto_apply_playbook.md`** | Operational learnings, known issues, false positives | When debugging form issues |
| **`src/apply/answer_profile.py`** | Python pattern matching for form questions. `classify_questions()` runs first on every form. | When adding/fixing patterns |
| **`docs/answer_profile_corrections.md`** | Log of every Python false positive + fix. Regression test cases. | When reviewing pattern quality |
| **`docs/auto_apply_skip_log.md`** | Every job skipped/hidden during sessions, with reason and rule applied | When rules change (un-hide candidates) |
| **`docs/auto_apply_log.md`** | Every application attempt with outcome, salary, skip reason | After every session |
| **`docs/validator_log.md`** | Every pre-submit validator run (PASS/BLOCK, issues, action taken) — evaluating if validator is worth the overhead | When reviewing validator ROI |
| **`docs/free_response_log.md`** | Every free-response/essay question encountered (answered or not), with exact Q&A | Building essay agent, reusing answers |
| **`.claude/skills/free-response/SKILL.md`** | Free-response/essay drafting skill (voice principles, review passes, essay bank, kill list) | When essay questions encountered during auto-apply or manual request |
| **`memory/essay_*.md`** | Essay bank: pre-approved reusable answers for common question patterns | When the free-response skill checks for bank matches |
| **`src/apply/job_selector.py`** | Job eligibility query (triage, coverage, judge, company dedup) | When adjusting selection criteria |

#### Chrome CDP
- **Port:** 9222 | **Profile:** `JobSearchBot` (`%LOCALAPPDATA%\Google\Chrome\JobSearchBot`)
- **Launcher:** `src/utils/chrome_cdp.py:ensure_chrome_cdp()`
- **Key rule:** Never close Chrome — only disconnect
- **Gmail:** `your@email.com` is logged in within the JobSearchBot profile
- **Skill reference:** `.claude/skills/chrome-cdp/SKILL.md`

### CRM Gmail Sync

**When user says "crm sync", "check email", "process rejections", "sync gmail", "check for updates", or `/crm-sync`:** Read `.claude/skills/crm-sync/SKILL.md` and follow its workflow. Scans Gmail for rejection/advancement emails and updates CRM applications after user confirmation.

### Application Strategy & Analytics
- **Full analysis:** `memory/crm_analytics_20260331.md` — statistical findings and 3-tier strategy
- **Key finding:** Austin + logistics/trucking industry overlap = 12x advancement rate vs baseline (Fisher p=0.011)
- **3-tier strategy:**
  - **Tier 1 (manual):** Austin ops/strategy/CoS + logistics companies anywhere. ~30% hit rate.
  - **Tier 2 (agent, serendipity):** Interesting companies regardless of role fit. Goal is getting resume in front of a human, not matching the posted role. (Doss pattern.)
  - **Tier 3 (skip):** Remote PM roles, weak industry + non-Austin, coverage <60%. ~3% rate.
- **Coverage score** is an independent signal (not confounded by application method). 80%+ = 18% advance rate vs 7% for 60-79%.
- **Re-run analysis** when pending apps (165 as of 2026-03-31) resolve for confirmation.

### Active implementation plans
- **Path B Hybrid Auto-Apply (Active 2026-04-03):** Deterministic Python orchestrator with IPC + subagents. Steps 1-5 code complete, integration test blocked by 2 issues. **Status + issues + next steps:** `memory/auto_apply_v3_hybrid.md`. PRD: `docs/specs/auto_apply_v3_prd.md`. Plan: `docs/specs/auto_apply_v3_hybrid_plan.md`.
- Match feed unification + pagination (Resume Match/JD Match): `docs/specs/match_feed_unification_plan.md`
- **ATS Expansion (COMPLETE 2026-03-31):** Added Workable, Gem, Recruitee, Pinpoint, The Muse, HN Who is Hiring. 581 new companies, 387 jobs ingested on first run. See `docs/specs/ats_expansion_plan.md`.

## Git Workflow section
Before running git commit/push operations, always run `git status` and `git log --oneline -3` first to understand the current state. Never assume files need staging without checking. If a previous session already committed changes, acknowledge that and only handle new changes.

## Build & Type Safety 
This project uses TypeScript (primary) and Python. Always verify builds compile cleanly (`npm run build` or equivalent) before committing. Watch for: type mismatches (provider_id vs provider), missing/incorrect prop types (e.g., Lucide icons don't accept `title` prop), and useEffect dependency array correctness.

## Database (Supabase)
When working with Supabase queries that involve pagination or limits, always consider whether the operation needs to handle ALL records beyond the default/specified limit. Default Supabase query limits can silently truncate results. Use pagination loops for bulk operations.

### HTTP Client Reliability (Codex Windows Sandbox)
In this Codex desktop Windows sandbox, Schannel-based HTTPS clients can fail with `SEC_E_NO_CREDENTIALS` even when network connectivity is healthy.

- For Supabase API connectivity checks and scripted calls in this environment, prefer Python (`requests`) or Node (`https`/`fetch`)
- Avoid PowerShell `Invoke-WebRequest` and Windows `curl.exe` for Supabase calls in this sandbox
- In normal non-sandbox terminals, use whichever client works reliably

### Running Migrations
Always run migration SQL files automatically after creating them, unless they are destructive (DROP TABLE, TRUNCATE, DELETE, etc.). Use the Supabase Management API:
```bash
curl -s -X POST "https://api.supabase.com/v1/projects/your-project-ref/database/query" \
  -H "Authorization: Bearer $SUPABASE_ACCESS_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"query": "<SQL here>"}'
```
In the Codex Windows sandbox, prefer Python requests or Node fetch for this call (Schannel-based curl/Invoke-WebRequest may fail).
- Read `SUPABASE_ACCESS_TOKEN` from `.env` (the `sbp_` token)
- `CREATE INDEX CONCURRENTLY` cannot run inside a transaction — drop the `CONCURRENTLY` keyword when running via this API
- Verify success by querying `pg_indexes` or `information_schema` after running
- For destructive migrations, show the SQL and ask for confirmation first

## Pipeline Execution
When executing long-running pipelines (discovery sprints, scoring batches, enrichment), proactively monitor for rate limits and plan batch sizes accordingly. If hitting rate limits, save progress state so the next session can resume rather than restart.

## Codex Delegation

### SCOPE Test — When to Suggest Delegation

Fast gate: trivial (<1 min) or conversation-coupled → do inline, skip SCOPE.

All 4 must pass to suggest:
- **S**elf-contained — Fully describable without conversation context? (>10 files = note context-limit risk)
- **C**lear acceptance — Verifiable success? (tests pass, lint clean, diff matches spec)
- **O**rthogonal — Different files AND different contracts/interfaces than current work? No shared types/schemas being actively changed.
- **P**arallel-worthy — Saves meaningful time? (read-only ≥3 min, write ≥5 min inline). Can Claude Code work on something else meanwhile?

**All 4 pass → suggest. Any fail → inline.**

When SCOPE passes: mention the opportunity (_"This is a good candidate for Codex — want me to hand it off?"_), wait for confirmation, never auto-delegate.

Suppress suggestions when: rapid edit flow, dependency chain needing this result first, or user declined Codex for similar task this session.

### Decomposition Triggers

When a task touches 3+ independent modules, estimated >10 min, and has clear seams between subtasks → decompose into parallel Codex subtasks. Each subtask must independently pass SCOPE. See SKILL.md for decomposition patterns and integration workflow.

### Project-Specific Patterns

Good Codex candidates:
- Unit tests for completed Python modules (`tests/unit/`) or dashboard components (`dashboard/`)
- Code review / security audit of recent commits (read-only)
- Dead code detection across Python + TypeScript (read-only)
- Boilerplate generation (new ATS provider scaffold, API route template)
- Read-only SQL/query audit for Supabase operations

Always inline (not Codex):
- Resume matching scoring (requires conversation context)
- Pipeline debugging (requires iterative investigation)
- Dashboard UI work requiring visual feedback
- Schema migrations (require sequencing) — but Codex CAN draft SQL in read-only mode

Monorepo scoping:
- Python tasks → `src/` or `scripts/`, never `dashboard/`
- TypeScript tasks → `dashboard/`, never root Python files
- Shared Supabase types used by both → don't delegate changes to those
- Tests → always specify exact output path

