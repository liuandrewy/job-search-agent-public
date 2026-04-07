# Job Discovery Sprint v3

> **CODEBASE IS READ-ONLY.** Do NOT create, edit, or delete any source code files (.py, .ts, .tsx, .js, .json, .md in src/ or dashboard/). Do NOT modify configuration files, package files, or migration scripts. The only files you may write are: report files in `reports/`, and `reports/discovery_focus_areas.md`. If you encounter a bug or missing feature, note it in the report and move on — do not fix it.

You are performing a unified discovery sweep across all target locations to find companies hiring for Strategy & Operations roles.

**Two output streams:**
1. **Pipeline companies** (`reports/sprint_new_companies_{date}.json`) — Companies on supported ATS (Greenhouse, Lever, Ashby, Workday, SmartRecruiters) not yet tracked. The pipeline discovers actual jobs once the company is added.
2. **Custom ATS leads** (`reports/sprint_custom_ats_leads_{date}.json`) — S&O roles at companies with proprietary career sites (Google, Meta, Amazon, etc.) for manual review.

After all rounds, verified companies and custom ATS jobs are automatically ingested into the database (see Database Ingestion section).

---

## Target Role Profile

- **Include:** Strategy & Operations, BizOps, Chief of Staff, Strategic Initiatives, Business Operations, Corporate Strategy, General Manager, cross-functional Program Manager, VC/PE Platform & Operations, Internal Consulting / Business Manager, Marketplace & Platform Strategy, Digital/Business Transformation, Corporate Innovation, Corp Dev / M&A Integration, Strategic Finance, AI Agent PM, Agent Platform PM, AI Operations Manager
- **Exclude roles:** Sales Ops, Customer Ops, HR/People Ops, DevOps/MLOps, Revenue Ops, Marketing Ops, engineering IC, data science IC, fund administration, IB analyst, Product Marketing Manager, Product Designer, Product Analyst, Growth PM
- **Seniority:** Manager through Director (3-10 years). Not Coordinator/Associate/Junior/Analyst I/Senior Director+/VP/C-suite.
- **Location (five buckets):**
  - **austin:** Austin TX, Hybrid Austin, Texas
  - **sf_ny:** San Francisco, New York City, Hybrid SF, Hybrid NYC (in-office or hybrid only — not remote-only roles tagged to these cities)
  - **seattle:** Seattle WA metro (Seattle, Bellevue, Redmond, Kirkland, Tacoma, Renton, Bothell, Woodinville, Issaquah, Everett)
  - **remote:** Remote (US), Anywhere US
  - Assign each job a `location_bucket` using the above rules. Skip jobs that don't match any bucket.
- **Industries:** Tech, AI/ML, SaaS, fintech, healthtech, proptech, tech-adjacent. Not consulting, government, non-tech manufacturing, retail.
- **Company stage:** Startup through public. Preference for growth-stage and VC-backed.

**Location override:** If the user specifies a location filter when launching the sprint (e.g., "Run discovery sprint for seattle only"), run ONLY the sub-rounds for that location. Round 2 (Custom ATS Watchlist) and Round 3 (chiefofstaff.network) still run but filter results to the specified location(s).

---

## Setup

1. **Load existing companies from Supabase.** Pull ALL companies from the `companies` table (including `is_active=False`). Build two data structures:
   - `existing_pairs` — a set of `(ats_provider.lower(), ats_token.lower())` tuples. This is the ground truth for "already tracked."
   - `existing_names` — a set of `company_name.lower()` from ALL companies (including inactive). This prevents rediscovering deactivated companies.
   - Report count by provider.

2. **Build `fresh_tracked_companies` set** from jobs seen in the last 7 days (`last_seen_at >= now() - interval '7 days'`) for `source IN ('greenhouse_api','lever_api','ashby_api','workday_api','smartrecruiters_api')`. Use this set to skip redundant scans.

3. **Read focus areas:** Read `reports/discovery_focus_areas.md` for dynamic configuration:
   - "Active Discovery Sources" — check each, skip sources marked DEAD or PAUSED.
   - "Custom ATS Watchlist Overrides" — add/remove companies from Round 2.
   - "Failed Probes" — skip ATS probing for companies with recent failures (until the specified date).
   - "Next Sprint Notes" — any ad-hoc instructions from the user.

4. **Token extraction rules:**
   - Greenhouse: `boards.greenhouse.io/{token}`
   - Lever: `jobs.lever.co/{token}`
   - Ashby: `jobs.ashbyhq.com/{token}`
   - Workday: Full URL path (e.g., `remitly.wd5.myworkdayjobs.com/Remitly_Careers`)
   - SmartRecruiters: `careers.smartrecruiters.com/{token}` (API: `api.smartrecruiters.com/v1/companies/{token}/postings`)
   - **Custom-domain alias rules:** treat `careersatdoordash.com` and `careers.doordash.com` as Greenhouse token `doordashusa`; treat `careers.airbnb.com` as Greenhouse token `airbnb`.

5. **Create or load checkpoint** (see Checkpoint & Resume section). This step is mandatory — do not proceed to rounds without a checkpoint file in place.

6. **Log token usage for Setup:** Count all tool invocations during setup and record in `token_usage.setup` in the checkpoint.

---

## Pipeline Coverage Guardrails

Before processing ANY search result or company name:
1. Check `company_name.lower() in existing_names`. If yes, **skip immediately** — do not probe ATS, do not record, do not spend tokens.
2. If a company is in `existing_pairs` on a supported ATS and appears in `fresh_tracked_companies`, skip manual scanning.
3. **DoorDash/Airbnb alias rule:** treat these as Greenhouse-backed (`doordashusa`, `airbnb`). Do not run manual scans unless stale (no fresh `greenhouse_api` jobs in 7+ days).
4. For supported ATS companies already in `existing_pairs` that you encounter in search results, note as "already tracked" in the round summary but do not add to output files.

---

## Checkpoint & Resume

This sprint uses a checkpoint file to survive interruptions (credit limits, crashes, timeouts). The **primary protection** is writing to the output JSON files and updating the checkpoint after every round — if your session is killed mid-sprint, the last completed round's data is already on disk. The next session resumes from there automatically.

**Checkpoint file:** `reports/.sprint_checkpoint.json`

**On sprint start:**
1. Check if `reports/.sprint_checkpoint.json` exists.
2. If it exists and `prompt_variant` matches `discovery_sprint_v3.md`:
   - If `started_at` is older than 24 hours → delete it, start fresh (stale).
   - Otherwise → **resume**: load `stats`, `highlight_roles`, `new_companies`, `custom_ats_leads`, `round_summaries`. Skip rounds/sub-rounds listed in `rounds_completed`. Continue from the first entry in `rounds_remaining`.
3. If it exists but `prompt_variant` doesn't match → delete it, start fresh.
4. If it doesn't exist → start fresh. Create the checkpoint after Setup completes with all rounds in `rounds_remaining`.

**After each round/sub-round completes:**
1. **Write accumulated findings to both output JSON files.** Write the full file each time (not append) so partial writes are safe.
2. Update the checkpoint: move the round from `rounds_remaining` to `rounds_completed`, increment `stats`, append to `highlight_roles`/`new_companies`/`custom_ats_leads`/`round_summaries`.
3. **Log token usage:** Count all WebSearch, WebFetch, and Bash tool invocations for this phase. Classify Bash calls as either `bash_commands` (ATS probes, HTTP requests, general) or `db_operations` (Supabase queries). Record counts in `token_usage.{phase}` in the checkpoint.
4. Verify the checkpoint file was written successfully before proceeding to the next round.

**Before starting each round:**
Verify the checkpoint file exists and is up-to-date. If the file is missing, recreate it from current state before proceeding.

**On sprint completion:**
1. Write the final report using data accumulated in the checkpoint.
2. **Append token usage to persistent log.** Append a single JSON line to `reports/token_usage_log.jsonl` (create if it doesn't exist). Format:
   ```json
   {"sprint_id":"v3_2026-03-23","prompt_variant":"discovery_sprint_v3.md","date":"2026-03-23","stats":{...},"token_usage":{...},"estimated_total_tokens":12345}
   ```
   Compute `estimated_total_tokens` by summing across all phases: `(web_searches * 1500) + (web_fetches * 3000) + (bash_commands * 800) + (db_operations * 500)`.
3. Delete `reports/.sprint_checkpoint.json`.

**On rate limit or interruption (best-effort):**
Note: If your session is killed by a credit cap or context overflow, you won't get a chance to execute this — that's fine, because the per-round JSON write and checkpoint update already saved your progress. This protocol is for **recoverable errors** where you're still running (e.g., a Supabase timeout, repeated web search failures, or you notice you're running low on context).

If you hit a recoverable error that prevents continuing:
1. Immediately save any pending findings to the output JSON files.
2. Update the checkpoint file with current progress. If the current round was only partially completed, leave it in `rounds_remaining` (do not move it to `rounds_completed`).
3. Print a clearly-formatted resume block:
```
=== SPRINT INTERRUPTED ===
Checkpoint saved: reports/.sprint_checkpoint.json
Rounds completed: [list]
Rounds remaining: [list]
Stats so far: {stats}
TO RESUME: Start a new session with the same discovery sprint prompt. It will auto-detect the checkpoint.
=== END ===
```
4. **Stop execution. Do not attempt to continue.**

**Checkpoint format:**
```json
{
  "sprint_id": "v3_YYYY-MM-DD",
  "prompt_variant": "discovery_sprint_v3.md",
  "started_at": "ISO-8601",
  "rounds_completed": ["round_1a", "round_1b"],
  "rounds_remaining": ["round_1c", "round_1d", "round_2", "round_3"],
  "stats": { "new_companies_found": 0, "custom_ats_leads_found": 0, "searches_run": 0 },
  "token_usage": {
    "setup": { "web_searches": 0, "web_fetches": 0, "bash_commands": 0, "db_operations": 0 },
    "round_1a": { "web_searches": 0, "web_fetches": 0, "bash_commands": 0, "db_operations": 0 },
    "round_1b": { "web_searches": 0, "web_fetches": 0, "bash_commands": 0, "db_operations": 0 },
    "round_1c": { "web_searches": 0, "web_fetches": 0, "bash_commands": 0, "db_operations": 0 },
    "round_1d": { "web_searches": 0, "web_fetches": 0, "bash_commands": 0, "db_operations": 0 },
    "round_2": { "web_searches": 0, "web_fetches": 0, "bash_commands": 0, "db_operations": 0 },
    "round_3": { "web_searches": 0, "web_fetches": 0, "bash_commands": 0, "db_operations": 0 }
  },
  "highlight_roles": [],
  "new_companies": [],
  "custom_ats_leads": [],
  "round_summaries": {},
  "fetch_failures": []
}
```

---

## Token Usage Tracking

Track tool invocations per phase to estimate token consumption. This enables cost analysis and optimization across sprints.

**What to count per phase (Setup, Round 1A-1D, Round 2, Round 3):**
- `web_searches` — each WebSearch tool call
- `web_fetches` — each WebFetch tool call (page fetches, newsletter reads)
- `bash_commands` — Bash calls for ATS API probes, HTTP requests, file operations
- `db_operations` — Bash calls that run Supabase queries (selects)

**Estimation multipliers** (applied in the final report):
| Tool Call | Est. Tokens | Rationale |
|-----------|-------------|-----------|
| WebSearch | ~1,500 | Search query + results |
| WebFetch | ~3,000 | Full page fetch + processing |
| Bash (ATS probe) | ~800 | HTTP request + JSON response |
| Bash (DB operation) | ~500 | SQL query + small result |

**When to count:** Increment counters as you go. Record totals in the checkpoint after each phase completes.

---

## Fetch Resilience & Timeout Rules

Web fetches frequently hang or fail due to anti-bot protection, Cloudflare challenges, slow servers, or DNS issues. The sprint **must not stall** on any single fetch. Follow these rules strictly:

1. **Per-fetch timeout:** If a WebFetch or WebSearch call has not returned after ~60 seconds, treat it as failed. Do not wait longer. Log the URL as "timed out" and move on.
2. **Max retries per URL:** 0. Do not retry a failed or timed-out fetch. Log it and move on. The checkpoint preserves progress — a future sprint can try again.
3. **Parallel fetch failures:** When running multiple fetches in parallel, if some succeed and some fail/hang, process the successful results immediately. Do not wait for stragglers.
4. **Known anti-bot sites:** The following sites frequently block automated fetches. Use **WebSearch** (Google search) instead of directly fetching their career pages:
   - `metacareers.com` (Meta)
   - `amazon.jobs` (Amazon)
   - `careers.google.com` (Google)
   - `careers.microsoft.com` (Microsoft)
   - `uber.com/careers` (Uber)
   - `jobs.netflix.com` (Netflix)
   - `stripe.com/jobs` (Stripe)
   - `careers.servicenow.com` (ServiceNow)
   - `t-mobile.careers` (T-Mobile)
   - `lifeatexpediagroup.com` (Expedia)
5. **Graceful skip:** If a watchlist company's career page cannot be fetched, log it in the round summary as "skipped — fetch failed" and continue to the next company. Never let one company block the entire round.
6. **Round-level timeout:** If a round has been running for more than 15 minutes, wrap up with whatever results you have, write findings to output JSON, update checkpoint, and move to the next round. Note skipped items in the round summary.
7. **Fetch failure log:** In the checkpoint, add a `fetch_failures` array. For each failed fetch, record `{"url": "...", "round": "round_N", "reason": "timeout|anti_bot|http_error|dns_error"}`. Include this in the final report for sprint-over-sprint tracking.

---

## Discovery Rounds

Three rounds with sub-rounds. Round 1 sub-rounds (1A-1D) are independent — can run in any order. Round 2 and Round 3 are independent of each other but benefit from Round 1 results (new custom ATS companies discovered in Round 1 get added to the Round 2 watchlist dynamically).

### Round 1: New Company Discovery (Goal 1 — feed the pipeline)

**Purpose:** Find companies not yet in `existing_pairs` or `existing_names` that use a supported ATS (Greenhouse, Lever, Ashby, Workday, SmartRecruiters). Add them to `sprint_new_companies_{date}.json` so the pipeline picks them up on the next cycle.

**For every new company found (across all sub-rounds):**
1. Check `company_name.lower()` against `existing_names` first. If known, skip immediately.
2. Probe supported ATS APIs with token guesses (company name lowercased, no spaces, with hyphens, common variants):
   - Greenhouse: `https://boards-api.greenhouse.io/v1/boards/{token}/jobs`
   - Lever: `https://api.lever.co/v0/postings/{token}`
   - Ashby: `https://api.ashbyhq.com/posting-api/job-board/{token}`
   - SmartRecruiters: `https://api.smartrecruiters.com/v1/companies/{token}/postings`
   - Workday: Check if career page URL matches `*.wd*.myworkdayjobs.com/*` pattern
3. If supported ATS found → add to `new_companies` output with `verified: true`.
4. If custom ATS or no ATS found → add to `custom_ats_leads` output with the careers URL.
5. If ATS probe fails → check "Failed Probes" in focus areas. If already listed, skip. Otherwise record in focus areas update as "failed probe, retry in 14 days."

**Checkpoint granularity:** Each sub-round (1A, 1B, 1C, 1D) is a separate checkpoint unit. If interrupted after 1A and 1B, resume from 1C.

---

#### Round 1A: Austin / Remote Searches

Searches:
1. `site:builtinaustin.com "strategy" OR "operations" OR "chief of staff"`
2. `"series B" OR "series C" Austin tech 2026 hiring`
3. `site:techcrunch.com Austin "series" 2026 hiring`
4. `site:linkedin.com/jobs "strategy operations" "Austin" 2026`

For each search result: extract company name, check against `existing_names`, probe ATS if new.

**After completing Round 1A:** Write findings to output JSON files, then update checkpoint. Do NOT continue to Round 1B until the checkpoint is updated.

---

#### Round 1B: SF / NYC Searches

Searches:
1. `site:builtinsf.com "strategy" OR "operations" OR "chief of staff"`
2. `site:builtinnyc.com "strategy" OR "operations" OR "chief of staff"`
3. `"series B" OR "series C" "San Francisco" tech 2026 hiring`
4. `"series B" OR "series C" "New York" tech 2026 hiring`
5. `site:linkedin.com/jobs "strategy operations" "San Francisco" 2026`
6. `site:linkedin.com/jobs "strategy operations" "New York" 2026`

For each search result: extract company name, check against `existing_names`, probe ATS if new.

**After completing Round 1B:** Write findings to output JSON files, then update checkpoint. Do NOT continue to Round 1C until the checkpoint is updated.

---

#### Round 1C: Seattle Searches

Searches:
1. `site:builtinseattle.com "strategy" OR "operations" OR "chief of staff"`
2. `"series B" OR "series C" Seattle tech 2026 hiring`
3. `site:linkedin.com/jobs "strategy operations" "Seattle" 2026`

For each search result: extract company name, check against `existing_names`, probe ATS if new.

**After completing Round 1C:** Write findings to output JSON files, then update checkpoint. Do NOT continue to Round 1D until the checkpoint is updated.

---

#### Round 1D: Newsletter & Community Sources

Check high-yield non-geographic sources. Read "Active Discovery Sources" from `reports/discovery_focus_areas.md` — skip any marked DEAD or PAUSED.

**Core sources (always check unless marked DEAD/PAUSED in focus areas):**
1. **Ali Rohde Jobs** — Fetch the latest edition from https://alirohdejobs.substack.com/. Extract company names, check against `existing_names`, probe ATS for unknowns. 10-15 S&O/CoS roles per edition.
2. **AI Operators** — Search for latest issue. Extract company names, check against `existing_names`, probe ATS for unknowns.

**Dynamic sources from focus areas:** Read all entries in "Active Discovery Sources" that are marked ACTIVE. For each, follow the URL/search pattern specified.

**After completing Round 1D:** Write findings to output JSON files, then update checkpoint. Do NOT continue to Round 2 until the checkpoint is updated.

---

### Round 2: Custom ATS Watchlist (Goal 2 — leads for manual review)

**Purpose:** Find S&O roles at companies with proprietary career sites that the pipeline cannot poll. These go to `sprint_custom_ats_leads_{date}.json`.

**Rules:**
- Use **WebSearch** (Google search) for every company on this list. Never directly fetch anti-bot career sites.
- Record: company, title, location, URL (from search result), date found, location_bucket.
- Output goes to `sprint_custom_ats_leads_{date}.json`, NOT the main companies JSON.
- Add any new custom ATS companies discovered in Round 1 to this watchlist dynamically.
- If a company on this list is found to have moved to a supported ATS, remove from watchlist and add to pipeline companies instead.
- Read "Custom ATS Watchlist Overrides" from focus areas — process ADD entries (add to watchlist) and REMOVE entries (skip).

**Base watchlist:**

| Company | Search Query | Locations |
|---------|-------------|-----------|
| Google | `"strategy" OR "operations" OR "chief of staff" site:careers.google.com` | All |
| Meta | `"strategy" OR "operations" site:metacareers.com` | All |
| Amazon | `"strategy" OR "operations" OR "BizOps" site:amazon.jobs` | All |
| Uber | `uber careers "strategy" OR "operations" OR "BizOps"` | SF, NYC |
| Stripe | `stripe careers "strategy" OR "operations"` | SF, NYC, Seattle |
| Netflix | `netflix careers "strategy" OR "operations"` | NYC, Remote |
| T-Mobile | `t-mobile careers "strategy" OR "corporate strategy"` | Seattle/Bellevue |
| Expedia | `expedia careers "strategy" OR "operations"` | Seattle |
| Lyft | `lyft careers "strategy" OR "operations"` | SF |
| Zillow | `zillow careers "strategy" OR "operations"` | Seattle |
| Redfin | `redfin careers "strategy" OR "operations"` | Seattle |
| Vista Equity Partners | `"vista equity" careers "operations" OR "value creation"` | Austin, SF |
| Bamboo Health | `"bamboo health" careers "strategy" OR "operations"` | Remote |

For each company:
1. Run the WebSearch query.
2. For each result matching the Target Role Profile (title, seniority, location):
   - Record in `custom_ats_leads` with: company, title, location, URL, location_bucket, source = "round_2_watchlist", date_found, notes.
3. If no matching results: note "no matching roles found" in round summary and move on.

**After completing Round 2:** Write findings to output JSON files, then update checkpoint. Do NOT continue to Round 3 until the checkpoint is updated.

---

### Round 3: chiefofstaff.network Deep Scan (Serves both goals)

**Purpose:** Dedicated deep read of chiefofstaff.network. This source consistently produces the highest unique value across all sprints.

**Approach:**
1. **Fetch the listings page** at `https://chiefofstaff.network/jobs`. This shows only active jobs, sorted by recency. Do NOT use the sitemap (it contains expired listings).
2. For each listing on the page: extract company name, title, location, salary (if shown), company stage.
3. Apply Target Role Profile filters (title include/exclude, seniority, location bucket).
4. For each matching listing:
   - Check `company_name.lower()` against `existing_names`. If known and in `existing_pairs` on a supported ATS → skip (pipeline has it).
   - If company is new: probe supported ATS APIs with token guesses.
     - If supported ATS found → add to `new_companies` output (Goal 1) with `source: "chiefofstaff.network"`.
     - If custom/unknown ATS → add to `custom_ats_leads` output (Goal 2).
   - If company is known but NOT on a supported ATS (e.g., custom ATS) → add to `custom_ats_leads` with the specific job info.
5. **Minimize HTTP requests:** Fetch detail pages only for companies that pass filters AND are NOT already tracked.

**After completing Round 3:** Write findings to output JSON files, then update checkpoint.

---

## Output Files

### `reports/sprint_new_companies_{date}.json` — Pipeline companies (Goal 1)

Write this file incrementally after each round. Initialize after Setup with an empty `companies` array.

```json
{
  "sprint_id": "v3_YYYY-MM-DD",
  "date": "YYYY-MM-DD",
  "companies": [
    {
      "name": "Company Name",
      "ats_provider": "greenhouse|lever|ashby|smartrecruiters|workday",
      "ats_token": "verified-token",
      "careers_url": "https://...",
      "verified": true,
      "source": "chiefofstaff.network|ali_rohde|builtin|funding_event|linkedin_signal",
      "source_round": "round_1a",
      "notes": "how discovered",
      "matching_jobs": [
        {
          "title": "Strategy & Operations Manager",
          "location": "Austin, TX",
          "location_bucket": "austin",
          "url": "https://boards.greenhouse.io/company/jobs/123"
        }
      ]
    }
  ]
}
```

**Notes:**
- `ats_provider` is always a supported ATS (greenhouse, lever, ashby, smartrecruiters, workday). Custom ATS companies go to the leads file.
- `ats_token` for Workday must be the full URL path (e.g., `remitly.wd5.myworkdayjobs.com/Remitly_Careers`).
- `verified: true` means the ATS board was confirmed live via API probe.
- `matching_jobs` is evidence that the company has relevant roles — the pipeline discovers the actual jobs once the company is added.

### `reports/sprint_custom_ats_leads_{date}.json` — Custom ATS leads (Goal 2)

```json
{
  "sprint_id": "v3_YYYY-MM-DD",
  "date": "YYYY-MM-DD",
  "leads": [
    {
      "company": "Google",
      "title": "Strategy & Operations Manager, Cloud",
      "location": "Kirkland, WA",
      "location_bucket": "seattle",
      "url": "https://careers.google.com/jobs/results/123",
      "careers_site": "careers.google.com",
      "source": "round_2_watchlist",
      "date_found": "YYYY-MM-DD",
      "notes": "Found via WebSearch"
    }
  ]
}
```

### For each company/lead discovered:

1. **Check against `existing_names`** — skip immediately if the company name (lowercased) is already known.
2. **Check against `existing_pairs`** — if `(ats_provider, ats_token)` exists, the company is already tracked.
3. **For supported ATS (Greenhouse, Lever, Ashby, SmartRecruiters):** Verify board is live via API, extract real company name and token.
4. **For Workday:** Confirm the career page URL pattern matches `*.wd*.myworkdayjobs.com/*`. Store the full URL path as the token.
5. **For custom/unsupported ATS:** Record the careers URL and add to custom ATS leads.
6. **Token guesses:** company name lowercased, no spaces/hyphens. Also try with hyphens and common variants (e.g., `companyname`, `company-name`, `companynameinc`, `company`).

**URL Rules:** Every URL must come from an API response or the source web page — never fabricate. Prefer canonical ATS URLs over aggregator URLs.

**Do NOT record:** wrong roles, dead URLs, fabricated URLs, or snippet-only listings without verifiable URLs.

---

## Database Ingestion

After all rounds are complete and output JSON files are finalized, ingest findings into the database. Both scripts handle dedup automatically — safe to re-run.

1. **New pipeline companies** (supported ATS, verified):
   ```bash
   python scripts/ingest_sprint_companies.py reports/sprint_new_companies_{date}.json
   ```
   Adds verified companies to the `companies` table. The pipeline discovers actual jobs on the next cycle. Dedup key: `(ats_provider, ats_token)`.

2. **Custom ATS jobs** (non-ATS companies):
   ```bash
   python scripts/ingest_sprint_jobs.py reports/sprint_custom_ats_leads_{date}.json
   ```
   Adds individual job leads directly to the `jobs` table with `source='discovery_sprint'`. Dedup key: `canonical_url`. Only jobs with valid URLs are inserted.

Record the ingestion results (added/skipped/errors) and include them in the Final Report.

---

## Final Report

Write summary to `reports/discovery_sprint_{date}_v3.md` with:
- Sprint Summary (date, rounds run, location filter if any)
- New Pipeline Companies (from `sprint_new_companies` file)
- Custom ATS Leads (from `sprint_custom_ats_leads` file)
- Discovery Candidates (companies where ATS probe failed — need follow-up)
- Highlight Roles (highest-signal jobs found)
- Recommendations (what to apply to, what to probe next sprint)
- Token Usage Summary

**Token Usage Summary section:**

```markdown
## Token Usage Summary

| Phase | WebSearches | WebFetches | Bash (ATS) | Bash (DB) | Est. Tokens | % of Total |
|-------|-------------|------------|------------|-----------|-------------|------------|
| Setup | 0 | 0 | 2 | 1 | 2,100 | 3% |
| Round 1A | 4 | 1 | 3 | 0 | 10,400 | 14% |
| Round 1B | 6 | 1 | 4 | 0 | 15,200 | 20% |
| Round 1C | 3 | 1 | 2 | 0 | 8,100 | 11% |
| Round 1D | 2 | 3 | 2 | 0 | 13,600 | 18% |
| Round 2 | 13 | 0 | 0 | 0 | 19,500 | 26% |
| Round 3 | 0 | 2 | 3 | 0 | 8,400 | 11% |
| **Total** | **28** | **8** | **16** | **1** | **77,300** | **100%** |

Estimated tokens = (web_searches x 1500) + (web_fetches x 3000) + (bash_commands x 800) + (db_operations x 500)
```

Use actual counts from the checkpoint. Highlight the most expensive round and note optimization opportunities.

After writing the markdown report, **print a conversation summary** so the user can review without opening files:

```
=== DISCOVERY SPRINT v3 RESULTS ===
Results: reports/sprint_new_companies_{date}.json
Leads:   reports/sprint_custom_ats_leads_{date}.json

## New Pipeline Companies (verified ATS)
| Company | ATS | Token | # Matching Jobs | Source |
|---------|-----|-------|-----------------|--------|

## Custom ATS Leads
| Company | Title | Location | Source |
|---------|-------|----------|--------|

## Discovery Candidates (probe failed — follow up)
| Company | Careers URL | Notes |
|---------|------------|-------|

## Ingestion Results
| Type | Added | Already Existed | Errors |
|------|-------|-----------------|--------|
| Pipeline Companies | X | Y | Z |
| Custom ATS Jobs | X | Y | Z |

Total: X new pipeline companies, Y custom ATS leads, Z discovery candidates
=== END ===
```

---

## Post-Sprint

1. **Update focus areas:** Update `reports/discovery_focus_areas.md` preserving the section structure:
   - "Active Discovery Sources" — update last-checked dates, mark dead sources as DEAD, add new sources found.
   - "Custom ATS Watchlist Overrides" — add/remove based on findings.
   - "Failed Probes" — add new failed probes with skip-until dates (14 days from now).
   - "Next Sprint Notes" — clear completed notes, add new ones.
2. **Write final report** to `reports/discovery_sprint_{date}_v3.md`.
3. **Append token usage** to `reports/token_usage_log.jsonl`.
4. **Delete checkpoint** file.

---

## Important

- Do NOT modify any existing code files. This is a data + research operation.
- **NEVER fabricate job URLs.** Every URL must come directly from an API response or web page.
- **Do NOT write job descriptions or score jobs.** Leave those fields NULL.
- If a search returns no useful results, note it and move on.
- Prioritize breadth over depth — find as many new companies as possible.
- Do NOT re-scan supported ATS boards for companies already in `existing_names`.
- The pipeline polls 964+ boards every 4 hours. Your job is to find companies NOT yet tracked, not to duplicate what the pipeline already does.
