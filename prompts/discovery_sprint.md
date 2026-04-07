# Job Discovery Sprint

> **CODEBASE IS READ-ONLY.** Do NOT create, edit, or delete any source code files (.py, .ts, .tsx, .js, .json, .md in src/ or dashboard/). Do NOT modify configuration files, package files, or migration scripts. The only files you may write are: temporary Python scripts for one-off data operations (run and delete), report files in `reports/`, and `reports/discovery_focus_areas.md`. If you encounter a bug or missing feature, note it in the report and move on — do not fix it.

You are performing a discovery sweep to find companies hiring in Austin/Remote and SF/NY for roles matching a Strategy & Operations profile.

**Output:** A JSON file (`reports/discovery_sprint_{date}.json`) with all discovered companies and matching jobs. After all rounds, verified companies and custom ATS jobs are automatically ingested into the database (see Database Ingestion section).

## Target Role Profile

- **Include:** Strategy & Operations, BizOps, Chief of Staff, Strategic Initiatives, Business Operations, Corporate Strategy, General Manager, cross-functional Program Manager, VC/PE Platform & Operations, Internal Consulting / Business Manager, Marketplace & Platform Strategy, Digital/Business Transformation, Corporate Innovation, Corp Dev / M&A Integration, Strategic Finance, AI Agent PM, Agent Platform PM, AI Operations Manager
- **Exclude roles:** Sales Ops, Customer Ops, HR/People Ops, DevOps/MLOps, Revenue Ops, Marketing Ops, engineering IC, data science IC, fund administration, IB analyst, Product Marketing Manager, Product Designer, Product Analyst, Growth PM
- **Seniority:** Manager through Director (3-10 years). Not Coordinator/Associate/Junior/Analyst I/Senior Director+/VP/C-suite.
- **Location (three buckets):**
  - **austin:** Austin TX, Hybrid Austin, Texas
  - **remote:** Remote (US), Anywhere US
  - **sf_ny:** San Francisco, New York City, Hybrid SF, Hybrid NYC (in-office or hybrid only — not remote-only roles tagged to these cities)
- **Industries:** Tech, AI/ML, SaaS, fintech, healthtech, proptech, tech-adjacent. Not consulting, government, non-tech manufacturing, retail.
- **Company stage:** Startup through public. Preference for growth-stage and VC-backed.

## Setup

1. Connect to Supabase and pull all existing companies from `companies` table. Load all (ats_provider, ats_token) pairs AND company names. Report count by provider. **Save as `existing_pairs` — a set of `(provider.lower(), token.lower())` tuples.**
2. Read `reports/discovery_focus_areas.md` for guidance from the previous sprint.
3. Token extraction: Greenhouse = `boards.greenhouse.io/{token}`, Lever = `jobs.lever.co/{token}`, Ashby = `jobs.ashbyhq.com/{token}`. **Custom-domain alias rules:** treat `careersatdoordash.com` and `careers.doordash.com` as Greenhouse token `doordashusa`; treat `careers.airbnb.com` as Greenhouse token `airbnb`.
4. Build a `fresh_tracked_companies` set from jobs seen in the last 7 days (`last_seen_at >= now() - interval '7 days'`) for `source IN ('greenhouse_api','lever_api','ashby_api','workday_api','smartrecruiters_api')`. Use this set to skip redundant watchlist scans.
5. **Create or load checkpoint** (see Checkpoint & Resume section below). **This step is mandatory — do not proceed to rounds without a checkpoint file in place.**
6. **Log token usage for Setup:** Count all tool invocations during setup and record in `token_usage.setup` in the checkpoint.

## Pipeline Coverage Guardrails

- If a company is already tracked on a supported ATS and appears in `fresh_tracked_companies`, skip manual watchlist scanning for that company this sprint.
- For supported ATS companies already in `existing_pairs`, mark as `already_tracked: true` in the JSON output.
- Treat custom domains that map to supported ATS tokens (for example DoorDash/Airbnb Greenhouse aliases) as supported ATS, not custom.

## Checkpoint & Resume
This sprint uses a checkpoint file to survive interruptions (credit limits, crashes, timeouts). The **primary protection** is appending to the results JSON and updating the checkpoint after every round — if your session is killed mid-sprint, the last completed round's data is already in the JSON file and the checkpoint is on disk. The next session resumes from there automatically.

**Checkpoint file:** `reports/.sprint_checkpoint.json`

**On sprint start:**
1. Check if `reports/.sprint_checkpoint.json` exists.
2. If it exists and `prompt_variant` matches `discovery_sprint.md`:
   - If `started_at` is older than 24 hours → delete it, start fresh (stale).
   - Otherwise → **resume**: load `stats`, `highlight_roles`, `new_companies`, `round_summaries`. Skip rounds listed in `rounds_completed`. Continue from the first entry in `rounds_remaining`.
3. If it exists but `prompt_variant` doesn't match → delete it, start fresh.
4. If it doesn't exist → start fresh. Create the checkpoint after Setup completes with all rounds in `rounds_remaining`.

**After each round completes:**
1. **Append all discovered companies and jobs to the results JSON file** (`reports/discovery_sprint_{date}.json`). Write incrementally so findings survive interruptions.
2. Update the checkpoint: move the round from `rounds_remaining` to `rounds_completed`, increment `stats`, append to `highlight_roles`/`new_companies`/`round_summaries`.
3. **Log token usage:** Count all WebSearch, WebFetch, and Bash tool invocations for this phase. Classify Bash calls as either `bash_commands` (ATS probes, HTTP requests, general) or `db_operations` (Supabase inserts/upserts). Record counts in `token_usage.{phase}` in the checkpoint.
4. Verify the checkpoint file was written successfully before proceeding to the next round.

**Before starting each round:**
Verify the checkpoint file exists and is up-to-date. If the file is missing (e.g., accidentally deleted), recreate it from current state before proceeding.

**On sprint completion:**
1. Write the final report using data accumulated in the checkpoint (`stats`, `highlight_roles`, `new_companies`, `round_summaries`).
2. **Append token usage to persistent log.** Append a single JSON line to `reports/token_usage_log.jsonl` (create if it doesn't exist). Format:
   ```json
   {"sprint_id":"combined_2026-02-12","prompt_variant":"discovery_sprint.md","date":"2026-02-12","stats":{...},"token_usage":{...},"estimated_total_tokens":12345}
   ```
   Compute `estimated_total_tokens` by summing across all phases: `(web_searches × 1500) + (web_fetches × 3000) + (bash_commands × 800) + (db_operations × 500)`.
3. Delete `reports/.sprint_checkpoint.json`.

**On rate limit or interruption (best-effort):**
Note: If your session is killed by a credit cap or context overflow, you won't get a chance to execute this — that's fine, because the per-round JSON write and checkpoint update already saved your progress. This protocol is for **recoverable errors** where you're still running (e.g., a Supabase timeout, repeated web search failures, or you notice you're running low on context).

If you hit a recoverable error that prevents continuing:
1. Immediately save any pending findings to the results JSON file.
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
  "sprint_id": "combined_YYYY-MM-DD",
  "prompt_variant": "discovery_sprint.md",
  "started_at": "ISO-8601",
  "rounds_completed": ["round_1", "round_2"],
  "rounds_remaining": ["round_3", "round_4", "round_5", "round_6"],
  "stats": { "companies_found": 0, "jobs_found": 0, "searches_run": 0 },
  "token_usage": {
    "setup": { "web_searches": 0, "web_fetches": 0, "bash_commands": 0, "db_operations": 0 },
    "round_1": { "web_searches": 0, "web_fetches": 0, "bash_commands": 0, "db_operations": 0 },
    "round_2": { "web_searches": 0, "web_fetches": 0, "bash_commands": 0, "db_operations": 0 },
    "round_3": { "web_searches": 0, "web_fetches": 0, "bash_commands": 0, "db_operations": 0 },
    "round_4": { "web_searches": 0, "web_fetches": 0, "bash_commands": 0, "db_operations": 0 },
    "round_5": { "web_searches": 0, "web_fetches": 0, "bash_commands": 0, "db_operations": 0 },
    "round_6": { "web_searches": 0, "web_fetches": 0, "bash_commands": 0, "db_operations": 0 }
  },
  "highlight_roles": [],
  "new_companies": [],
  "round_summaries": {},
  "fetch_failures": []
}
```

## Token Usage Tracking

Track tool invocations per phase to estimate token consumption. This enables cost analysis and optimization across sprints.

**What to count per phase (Setup, Round 1-6):**
- `web_searches` — each WebSearch tool call
- `web_fetches` — each WebFetch tool call (page fetches, newsletter reads)
- `bash_commands` — Bash calls for ATS API probes, HTTP requests, file operations
- `db_operations` — Bash calls that run Supabase queries (inserts, upserts, selects)

**Estimation multipliers** (applied in the final report):
| Tool Call | Est. Tokens | Rationale |
|-----------|-------------|-----------|
| WebSearch | ~1,500 | Search query + results |
| WebFetch | ~3,000 | Full page fetch + processing |
| Bash (ATS probe) | ~800 | HTTP request + JSON response |
| Bash (DB operation) | ~500 | SQL query + small result |

**When to count:** Increment counters as you go. Record totals in the checkpoint after each phase completes (step 3 of "After each round completes").

## Fetch Resilience & Timeout Rules

Web fetches to company career pages frequently hang or fail due to anti-bot protection, Cloudflare challenges, slow servers, or DNS issues. The sprint **must not stall** on any single fetch. Follow these rules strictly:

1. **Per-fetch timeout:** If a WebFetch or WebSearch call has not returned after ~60 seconds, treat it as failed. Do not wait longer. Log the URL as "timed out" and move on.
2. **Max retries per URL:** 0. Do not retry a failed or timed-out fetch. Log it and move on. The checkpoint preserves progress — a future sprint can try again.
3. **Parallel fetch failures:** When running multiple fetches in parallel, if some succeed and some fail/hang, process the successful results immediately. Do not wait for stragglers.
4. **Known anti-bot sites:** The following sites frequently block automated fetches. Use **WebSearch** (e.g., `"{company}" careers "strategy" OR "operations"`) instead of directly fetching their career pages:
   - `metacareers.com` (Meta)
   - `amazon.jobs` (Amazon)
   - `careers.google.com` (Google)
   - `careers.microsoft.com` (Microsoft)
   - `uber.com/careers` (Uber)
   - `jobs.netflix.com` (Netflix)
   - `stripe.com/jobs` (Stripe)
   - `careers.servicenow.com` (ServiceNow)
5. **Graceful skip:** If a Round 5 watchlist company's career page cannot be fetched, log it in the round summary as "skipped — fetch failed" and continue to the next company. Never let one company block the entire round.
6. **Round-level timeout:** If a round has been running for more than 15 minutes, wrap up with whatever results you have, append findings to results JSON, update checkpoint, and move to the next round. Note skipped items in the round summary.
7. **Fetch failure log:** In the checkpoint, add a `fetch_failures` array. For each failed fetch, record `{"url": "...", "round": "round_N", "reason": "timeout|anti_bot|http_error|dns_error"}`. Include this in the final report for sprint-over-sprint tracking.

## Discovery Rounds

Rounds 1-4 are independent — run in parallel. Rounds 5-6 depend on earlier results.

### Round 1: Direct Job Board Searches

Search for job listings matching the target profile. Extract: company name, title, location, apply URL, whether already in DB. If apply URL points to Greenhouse/Lever/Ashby, extract the token.

Searches:
1. `"Strategy & Operations" OR "Strategic Operations" OR "BizOps" ("Austin" OR "Remote US" OR "San Francisco" OR "New York" OR "NYC") site:boards.greenhouse.io OR site:jobs.lever.co OR site:jobs.ashbyhq.com`
2. `"Chief of Staff" ("Austin" OR "Remote US" OR "San Francisco" OR "New York" OR "NYC") site:boards.greenhouse.io OR site:jobs.lever.co OR site:jobs.ashbyhq.com`
3. `"Business Operations" (manager OR director) ("Austin" OR "Remote US" OR "San Francisco" OR "New York" OR "NYC") site:boards.greenhouse.io OR site:jobs.lever.co OR site:jobs.ashbyhq.com`
4. `"marketplace strategy" OR "monetization strategy" ("Austin" OR "Remote US" OR "San Francisco" OR "New York" OR "NYC") site:boards.greenhouse.io OR site:jobs.lever.co OR site:jobs.ashbyhq.com`
5. `site:builtinaustin.com "strategy" OR "operations" OR "chief of staff"`
6. `site:builtinsf.com "strategy" OR "operations" OR "chief of staff"`
7. `site:builtinnyc.com "strategy" OR "operations" OR "chief of staff"`
8. `site:chiefofstaff.network "Austin" OR "Remote" OR "San Francisco" OR "New York" OR "NYC"`
9. `"product manager" "AI agent" (Austin OR "Remote US" OR "San Francisco" OR "New York") site:jobs.ashbyhq.com OR site:boards.greenhouse.io OR site:jobs.lever.co`
**After completing Round 1:** Append findings to results JSON, then update checkpoint. Do NOT continue to Round 2 until the checkpoint is updated.

### Round 2: Regional Tech Company Discovery

Find companies that are hiring in target locations, then check for relevant roles.

**Austin:**
1. `Austin tech companies hiring 2025 2026`
2. `Austin AI startups hiring`
3. `"Austin, TX" series A OR series B OR series C hiring`
4. `Austin venture capital firms hiring operations OR platform 2025 2026`

**SF/NY:**
5. `San Francisco tech companies hiring "strategy" OR "operations" 2025 2026`
6. `"New York" tech startups hiring "strategy" OR "operations" 2025 2026`
7. `site:builtinsf.com "strategy" OR "operations" OR "chief of staff"`
8. `site:builtinnyc.com "strategy" OR "operations" OR "chief of staff"`
9. `"San Francisco" OR "NYC" series A OR series B "strategy and operations" hiring`

For promising companies: follow-up search for `{company name} careers` to find their careers page.

**After completing Round 2:** Append findings to results JSON, then update checkpoint. Do NOT continue to Round 3 until the checkpoint is updated.

### Round 3: VC Portfolio Mining

**Austin VC portfolios are 99% saturated.** Skip Austin VCs unless 30+ days since last scan.

**National VCs (search for SF, NY, and Austin portfolio companies):**
1. `site:a16z.com/portfolio` OR `a16z portfolio companies Austin OR "San Francisco" OR "New York"`
2. `foundersfund.com portfolio companies Austin OR "San Francisco" OR remote`
3. `site:sapphireventures.com portfolio`
4. `battery.com portfolio companies Austin OR Texas OR "San Francisco" OR "New York"`

For each portfolio company: check if in DB, probe ATS APIs with token guesses (company name lowercased, no spaces/hyphens, also try with hyphens).

**After completing Round 3:** Append findings to results JSON, then update checkpoint. Do NOT continue to Round 4 until the checkpoint is updated.

### Round 4: Newsletters & Niche Sources

**Austin:**
1. **Ali Rohde Jobs** — https://alirohdejobs.substack.com/ (latest edition). 10-15 S&O/CoS roles per edition.
2. **AI Operators** — Search for latest issue. 29 AI BizOps/CoS roles per issue.
3. **chiefofstaff.network** — Check current listings for Austin/Remote CoS roles.
4. **BizOps Careers** — Check bizopscareers.com for new postings.

**SF/NY:**
5. `"San Francisco" tech job board "strategy" OR "operations" 2025 2026`
6. `"New York" tech job board "strategy" OR "operations" 2025 2026`
7. `site:techjobs.nyc "strategy" OR "operations" OR "chief of staff"`
8. Search for recent SF/NYC tech hiring roundups or newsletters

**After completing Round 4:** Append findings to results JSON, then update checkpoint. Do NOT continue to Round 5 until the checkpoint is updated.

### Round 5: Watchlist Companies

Use this round only for companies that are on custom ATS or are stale in pipeline coverage. If a company is in `fresh_tracked_companies`, skip it unless explicitly marked as a stale exception.

Check these companies' careers pages for S&O, BizOps, Chief of Staff roles. For supported ATS, probe the API only when stale.

| Company | Careers URL | ATS | Notes |
|---------|------------|-----|-------|
| Google | careers.google.com | Custom | S&O, BizOps, CoS — Austin/Remote/SF/NYC (always check) |
| Meta | metacareers.com | Custom | S&O, Business Operations — Austin/Remote/SF/NYC (always check) |
| Amazon | amazon.jobs | Custom | Strategy, BizOps, CoS — Austin/Remote/SF/NYC (always check) |
| Uber | uber.com/careers | Custom | S&O, BizOps — SF/NYC/Remote |
| Netflix | jobs.netflix.com | Custom | Strategy, Operations — Remote/NYC |
| Lyft | lyft.com/careers | Custom | S&O — SF/Remote |
| Stripe | stripe.com/jobs | Custom | S&O, BizOps — SF/NYC/Remote |
| Figma | figma.com/careers | Custom | S&O — SF/NYC |
| Notion | notion.so/careers | Custom | S&O, BizOps — SF/NYC |
| Ramp | ramp.com/careers | Custom | S&O, BizOps — NYC |
| Brex | brex.com/careers | Custom | S&O, BizOps — SF/Remote |
| Instacart | instacart.careers | Custom | Marketplace strategy — SF/Remote |
| Microsoft | careers.microsoft.com | Workday | Skip if fresh; pipeline already covers Workday |
| Dell | jobs.dell.com | Workday | Skip if fresh; pipeline already covers Workday |
| ServiceNow | careers.servicenow.com/jobs/ | Workday | Skip if fresh; pipeline already covers Workday |
| Salesforce | salesforce.com/company/careers | Custom/Workday | Check only if no fresh `workday_api` rows in last 7 days |
| Procore | careers.procore.com | SmartRecruiters | Skip if fresh; pipeline already covers SmartRecruiters |
| Block (Square) | block.xyz/careers | Greenhouse (`block`) | Skip if fresh; already tracked via Greenhouse |
| DoorDash | careersatdoordash.com | Greenhouse alias (`doordashusa`) | Skip unless stale (>7 days with no fresh `greenhouse_api` S&O rows). If scanned, prefer `job-boards.greenhouse.io/doordashusa/...` URLs. |
| Airbnb | careers.airbnb.com | Greenhouse alias (`airbnb`) | Skip unless stale (>7 days with no fresh `greenhouse_api` S&O rows). |
| Miro | miro.com/careers/open-positions/ | Custom | Downgraded — check quarterly |
| Vista Equity Partners | vistaequitypartners.com/careers | Custom | Value creation team — Austin/SF |
| Serent Capital | serent-capital.breezy.hr | Breezy HR | Portfolio ops — check monthly |
| Bamboo Health | ats.rippling.com/bamboo-health-careers/ | Rippling | Sr Strategy & Ops Analyst (Remote) |
Add companies discovered during Rounds 1-4 with relevant roles on unsupported ATS to this watchlist.

**After completing Round 5:** Append findings to results JSON, then update checkpoint. Do NOT continue to Round 6 until the checkpoint is updated.

### Round 6: Probe Unresolved Companies

**Skip if last sprint was less than 14 days ago.** For companies where ats_provider is NULL or 'custom': search `{company name} careers`, probe Greenhouse/Lever/Ashby APIs with reasonable token guesses.

**After completing Round 6:** Append findings to results JSON, then update checkpoint.

## Results Storage

**Output file:** `reports/discovery_sprint_{date}.json`

Write the JSON file incrementally after each round. Initialize it after Setup with an empty `companies` array. After each round, re-write the file with all accumulated results.

### JSON Format

```json
{
  "sprint_id": "combined_YYYY-MM-DD",
  "date": "YYYY-MM-DD",
  "prompt_variant": "discovery_sprint.md",
  "companies": [
    {
      "name": "Company Name",
      "ats_provider": "greenhouse|lever|ashby|custom|unknown",
      "ats_token": "token-slug or null",
      "careers_url": "https://...",
      "already_tracked": false,
      "verified": true,
      "source_round": "round_1",
      "notes": "how discovered, any context",
      "matching_jobs": [
        {
          "title": "Strategy & Operations Manager",
          "location": "Austin, TX",
          "url": "https://boards.greenhouse.io/company/jobs/123",
          "location_bucket": "austin"
        }
      ]
    }
  ]
}
```

### For each company discovered:

1. **Check against `existing_pairs`** — set `already_tracked: true` if `(ats_provider, ats_token)` already exists.
2. **For supported ATS (Greenhouse, Lever, Ashby):** Verify board is live via API, extract real company name and token.
   - Greenhouse: `https://boards-api.greenhouse.io/v1/boards/{token}/jobs`
   - Lever: `https://api.lever.co/v0/postings/{token}`
   - Ashby: `https://api.ashbyhq.com/posting-api/job-board/{token}`
3. **For custom/unsupported ATS:** Record the careers URL and platform name.
4. **Token guesses:** company name lowercased, no spaces/hyphens. Also try with hyphens and common variants.
5. **Matching jobs:** Include all jobs matching the target profile. Compute `location_bucket` with `assign_location_bucket(location)` — keep only `austin`, `remote`, or `sf_ny`.

**URL Rules:** Every URL must come from an API response or the source web page — never fabricate. Prefer canonical ATS URLs over aggregator URLs.

**Do NOT record:** wrong roles, dead URLs, fabricated URLs, or snippet-only listings.

## Database Ingestion

After all rounds are complete and the output JSON is finalized, ingest findings into the database. Both scripts handle dedup automatically — safe to re-run.

1. **New pipeline companies** (supported ATS, verified):
   ```bash
   python scripts/ingest_sprint_companies.py reports/discovery_sprint_{date}.json
   ```
   Adds verified companies to the `companies` table. The pipeline discovers actual jobs on the next cycle. Dedup key: `(ats_provider, ats_token)`.

2. **Custom ATS jobs** (non-ATS companies):
   ```bash
   python scripts/ingest_sprint_jobs.py reports/discovery_sprint_{date}.json
   ```
   Extracts jobs from custom/unknown ATS companies and adds them to the `jobs` table with `source='discovery_sprint'`. Dedup key: `canonical_url`.

Record the ingestion results (added/skipped/errors) and include them in the Final Report.

## Final Report

Write summary to `reports/discovery_sprint_{date}.md` following the format of previous reports (Sprint Summary, Highlight Roles, New Companies, Discovery Candidates, Recommendations).

**Include a Token Usage Summary section** at the end of the report. Use the `token_usage` data from the checkpoint to compute estimated tokens per phase and percentages:

```markdown
## Token Usage Summary

| Phase | WebSearches | WebFetches | Bash (ATS) | Bash (DB) | Est. Tokens | % of Total |
|-------|-------------|------------|------------|-----------|-------------|------------|
| Setup | 0 | 0 | 2 | 1 | 2,100 | 2% |
| Round 1 | 9 | 2 | 5 | 3 | 25,000 | 25% |
| Round 2 | 9 | 1 | 4 | 2 | 19,700 | 22% |
| ... | | | | | | |
| **Total** | **X** | **Y** | **Z** | **W** | **N** | **100%** |

Estimated tokens = (web_searches × 1500) + (web_fetches × 3000) + (bash_commands × 800) + (db_operations × 500)
```

Use actual counts from the checkpoint. Highlight the most expensive round and note optimization opportunities (e.g., "Round 3 VC mining used 40% of tokens — consider skipping saturated VCs").

After writing the markdown report, **print a conversation summary** so the user can review without opening files:

```
=== DISCOVERY SPRINT RESULTS ===
Results JSON: reports/discovery_sprint_{date}.json

## New Companies (not yet tracked)
| Company | ATS | Token | # Jobs | Verified |
|---------|-----|-------|--------|----------|

## Already Tracked (with new matching jobs)
| Company | # Jobs Found |
|---------|-------------|

## Top Matching Jobs
| Company | Title | Location | URL |
|---------|-------|----------|-----|

## Ingestion Results
| Type | Added | Already Existed | Errors |
|------|-------|-----------------|--------|
| Pipeline Companies | X | Y | Z |
| Custom ATS Jobs | X | Y | Z |

Total: X new companies, Y already tracked, Z matching jobs
=== END ===
```

## Post-Sprint

1. **Update focus areas:** Replace `reports/discovery_focus_areas.md` entirely. Keep it under 40 lines — only ephemeral state: newsletter edition last checked, failed token probes, goldmine company changes, next sprint plan, emerging signals, stats. The prompt has the static config.

## Important

- Do NOT modify any existing code files. This is a data + research operation.
- **NEVER fabricate job URLs.** Every URL must come directly from an API response or web page.
- **Do NOT write job descriptions or score jobs.** Leave those fields NULL.
- If a search returns no useful results, note it and move on.
- Prioritize breadth over depth.
- Do NOT re-scan supported ATS boards for companies already in `companies` unless stale (no fresh API-seen jobs in 7+ days).
