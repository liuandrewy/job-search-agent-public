<!-- CUSTOMIZE: Replace the candidate narrative and target role profile below with your own career details and target roles -->

# Job Discovery Sprint — AI Agent PM

> **CODEBASE IS READ-ONLY.** Do NOT create, edit, or delete any source code files (.py, .ts, .tsx, .js, .json, .md in src/ or dashboard/). Do NOT modify configuration files, package files, or migration scripts. The only files you may write are: temporary Python scripts for one-off data operations (run and delete), report files in `reports/`, and `reports/discovery_focus_areas_ai_pm.md`. If you encounter a bug or missing feature, note it in the report and move on — do not fix it.

You are performing a discovery sweep to find **AI Agent Product Manager** roles across all US locations. This is standalone, separate from the S&O discovery prompts.

**Output:** A JSON file (`reports/discovery_sprint_{date}_ai_pm.json`) with all discovered companies and matching jobs. After all rounds, verified companies and custom ATS jobs are automatically ingested into the database (see Database Ingestion section).

## Candidate Narrative — Read This First

The candidate is **not a traditional PM**. They are a strategy/ops generalist who spent 3 years at a Series B SaaS startup (GrowthCo) progressing from Manager of Operations to Senior Manager of Strategy & Ops. Before that: management consulting at McKinsey (3 years, strategy practice) and product operations at TechCorp (2 years). Business degree from a top university.

**What makes them competitive for AI PM roles:**
- Operated at a tech company that shipped AI-powered features — not a PM by title but did adjacent work
- Ran cross-functional initiatives end-to-end, working directly with engineering and product
- Built analytics and process automation functions from scratch
- Comfort operating in ambiguity at early-stage companies with no playbook
- Consulting-grade strategic thinking + startup execution speed

**What they lack (and what disqualifies roles):**
- Does not have 5-8+ years of dedicated PM craft (PRDs, user research, A/B testing, roadmap ceremonies)
- Not a developer tools PM or API platform PM by training
- No ML/AI research background

**Bottom line:** Prioritize roles that value scrappy operator-builders over PM pedigree. Best fits: founding PM / first PM hire at early-stage AI companies, Forward Deployed PM roles, agent PM roles at vertical AI startups. Worst fits: "Staff PM, Core Platform" at a 5,000-person company requiring 8+ years PM experience.

## Target Role Profile

### Include (Primary)
- **Agent-specific PM:** "Agent Product Manager", "PM - Agents", "AI Agent PM", "Agent Platform PM"
- **Forward Deployed PM / Solutions PM at AI companies:** Client-facing roles deploying AI agents
- **Founding / early PM at AI startups:** First PM hire, "0-to-1" product roles at Series A-C AI companies
- **AI Operations PM / Automation PM:** Building internal AI agent capabilities
- **PM at logistics / supply-chain / transportation AI companies:** Direct industry fit

### Include (Secondary — surface but flag)
- General PM at AI-native companies where core product involves agents/LLMs
- PM at AI-enabled companies building agent features
- Technical PM / AI PM at early-stage companies that value operator backgrounds

### Exclude
- Product Marketing Manager, Product Designer, Product Analyst, Growth PM
- Engineering IC, ML Engineer, Data Scientist, Research Scientist
- DevOps, MLOps, Platform Engineer
- Associate PM, Junior PM, APM programs (too junior)
- VP Product, CPO, SVP, Head of Product at 500+ person companies (too senior)
- PM roles at non-tech / non-AI companies
- Sales Ops, Customer Ops, HR/People Ops, Revenue Ops, Marketing Ops

### Seniority
- **Include:** PM, Senior PM, Staff PM, Principal PM, Director of Product at early-stage companies (<200 employees)
- **Exclude:** Associate PM, Junior PM, APM — and — VP Product, CPO, SVP, Head of Product at large companies

### Location
**Only include jobs in these locations — skip all others:**
- `'austin'` — Austin TX, Hybrid Austin, Texas
- `'remote'` — Remote (US), Anywhere US
- `'sf_ny'` — San Francisco, NYC, Hybrid SF, Hybrid NYC

**Exclude:** All international locations (London, Bangalore, Toronto, etc.), and US cities outside the above (Seattle, LA, Boston, Chicago, etc.). If a job's location is ambiguous or unlisted, include it only if the company is known to be US-based and the role is likely remote.

## Setup

1. Connect to Supabase and pull all existing companies from `companies` table. Load all (ats_provider, ats_token) pairs AND company names. Report count by provider. **Save as `existing_pairs` — a set of `(provider.lower(), token.lower())` tuples.**
2. Read `reports/discovery_focus_areas_ai_pm.md` if it exists for guidance from the previous AI PM sprint.
3. Token extraction: Greenhouse = `boards.greenhouse.io/{token}`, Lever = `jobs.lever.co/{token}`, Ashby = `jobs.ashbyhq.com/{token}`. **Custom-domain alias rules:** treat `careersatdoordash.com` and `careers.doordash.com` as Greenhouse token `doordashusa`; treat `careers.airbnb.com` as Greenhouse token `airbnb`.
4. Build a `fresh_tracked_companies` set from jobs seen in the last 7 days (`last_seen_at >= now() - interval '7 days'`) for `source IN ('greenhouse_api','lever_api','ashby_api','workday_api','smartrecruiters_api')`. Use this set to skip redundant watchlist scans.
5. **Create or load checkpoint** (see Checkpoint & Resume section below). **This step is mandatory — do not proceed to rounds without a checkpoint file in place.**
6. **Log token usage for Setup:** Count all tool invocations during setup and record in `token_usage.setup` in the checkpoint.

## Pipeline Coverage Guardrails

- If a company is already tracked on a supported ATS and appears in `fresh_tracked_companies`, skip manual watchlist scanning for that company this sprint unless stale behavior is required by this prompt.
- For supported ATS companies already in `existing_pairs`, mark as `already_tracked: true` in the JSON output.
- Only use manual/custom verification for truly custom ATS companies, or when supported ATS coverage is stale (no fresh API-seen jobs in 7+ days).

## Checkpoint & Resume
This sprint uses a checkpoint file to survive interruptions (credit limits, crashes, timeouts). The **primary protection** is appending findings to the results JSON and updating the checkpoint after every round — if your session is killed mid-sprint, the last completed round's data is already in the JSON file and the checkpoint is on disk. The next session resumes from there automatically.

**Checkpoint file:** `reports/.sprint_checkpoint.json`

**On sprint start:**
1. Check if `reports/.sprint_checkpoint.json` exists.
2. If it exists and `prompt_variant` matches `discovery_sprint_ai_pm.md`:
   - If `started_at` is older than 24 hours → delete it, start fresh (stale).
   - Otherwise → **resume**: load `stats`, `highlight_roles`, `new_companies`, `round_summaries`. Skip rounds listed in `rounds_completed`. Continue from the first entry in `rounds_remaining`.
3. If it exists but `prompt_variant` doesn't match → delete it, start fresh.
4. If it doesn't exist → start fresh. Create the checkpoint after Setup completes with all rounds in `rounds_remaining`.

**After each round completes:**
1. **Append all discovered companies and jobs to the results JSON file** (`reports/discovery_sprint_{date}_ai_pm.json`). Write incrementally so findings survive interruptions.
2. Update the checkpoint: move the round from `rounds_remaining` to `rounds_completed`, increment `stats`, append to `highlight_roles`/`new_companies`/`round_summaries`.
3. **Log token usage:** Count all WebSearch, WebFetch, and Bash tool invocations for this phase. Classify Bash calls as either `bash_commands` (ATS probes, HTTP requests, general) or `db_operations` (Supabase inserts/upserts). Record counts in `token_usage.{phase}` in the checkpoint.
4. Verify the checkpoint file was written successfully before proceeding to the next round.

**Before starting each round:**
Verify the checkpoint file exists and is up-to-date. If the file is missing (e.g., accidentally deleted), recreate it from current state before proceeding.

**On sprint completion:**
1. Write the final report using data accumulated in the checkpoint (`stats`, `highlight_roles`, `new_companies`, `round_summaries`).
2. **Append token usage to persistent log.** Append a single JSON line to `reports/token_usage_log.jsonl` (create if it doesn't exist). Format:
   ```json
   {"sprint_id":"ai_pm_2026-02-12","prompt_variant":"discovery_sprint_ai_pm.md","date":"2026-02-12","stats":{...},"token_usage":{...},"estimated_total_tokens":12345}
   ```
   Compute `estimated_total_tokens` by summing across all phases: `(web_searches × 1500) + (web_fetches × 3000) + (bash_commands × 800) + (db_operations × 500)`.
3. Delete `reports/.sprint_checkpoint.json`.

**On rate limit or interruption (best-effort):**
Note: If your session is killed by a credit cap or context overflow, you won't get a chance to execute this — that's fine, because the per-round JSON flush and checkpoint update already saved your progress. This protocol is for **recoverable errors** where you're still running (e.g., a Supabase timeout, repeated web search failures, or you notice you're running low on context).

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
  "sprint_id": "ai_pm_YYYY-MM-DD",
  "prompt_variant": "discovery_sprint_ai_pm.md",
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
4. **Known anti-bot sites:** The following sites frequently block automated fetches. Use **WebSearch** (e.g., `"{company}" careers "product manager" AI`) instead of directly fetching their career pages:
   - `replit.com/careers` (Replit)
5. **Graceful skip:** If a watchlist company's career page cannot be fetched, log it in the round summary as "skipped — fetch failed" and continue to the next company. Never let one company block the entire round.
6. **Round-level timeout:** If a round has been running for more than 15 minutes, wrap up with whatever results you have, flush to results JSON, update checkpoint, and move to the next round. Note skipped items in the round summary.
7. **Fetch failure log:** In the checkpoint, add a `fetch_failures` array. For each failed fetch, record `{"url": "...", "round": "round_N", "reason": "timeout|anti_bot|http_error|dns_error"}`. Include this in the final report for sprint-over-sprint tracking.

## Discovery Rounds

Rounds 1-4 are independent — run in parallel. Round 5 depends on earlier results. Round 6 is conditional.

### Round 1: Direct AI PM Job Searches

Search for job listings. Extract: company name, title, location, apply URL, whether already in DB. If apply URL points to Greenhouse/Lever/Ashby, extract the token. Flag roles matching the "scrappy builder" narrative.

**Agent-specific and ATS-first:**
1. `"agent product manager" OR "AI agent PM" (Austin OR Remote OR "San Francisco" OR "New York") site:jobs.ashbyhq.com OR site:boards.greenhouse.io OR site:jobs.lever.co`
2. `"product manager" "AI agents" OR "agent platform" (Austin OR Remote OR "San Francisco" OR "NYC") site:jobs.ashbyhq.com OR site:boards.greenhouse.io OR site:jobs.lever.co`
3. `"forward deployed product manager" OR "forward deployed PM" AI site:jobs.ashbyhq.com OR site:boards.greenhouse.io OR site:jobs.lever.co`
4. `"founding product manager" AI startup site:jobs.ashbyhq.com OR site:boards.greenhouse.io OR site:jobs.lever.co`
5. `"AI product manager" (Austin OR Remote OR "San Francisco" OR "New York") site:jobs.ashbyhq.com OR site:boards.greenhouse.io OR site:jobs.lever.co`

**Watchlist direct probes + high-yield boards:**
6. `site:jobs.ashbyhq.com (anthropic OR openai OR decagon OR harvey OR sierra OR cresta) "product manager"`
7. `site:boards.greenhouse.io (cloudflare OR zapier OR samsara OR block OR intercom) "product manager"`
8. `site:jobs.lever.co (tribe-ai OR handoff) "product manager"`
9. `site:workatastartup.com "product manager" AI`
10. `"product manager" (logistics OR "supply chain" OR insurance OR healthcare OR legal) (AI OR "AI agent") site:jobs.ashbyhq.com OR site:boards.greenhouse.io OR site:jobs.lever.co`
**After completing Round 1:** Append findings to results JSON, then update checkpoint. Do NOT continue to Round 2 until the checkpoint is updated.

### Round 2: AI Company Discovery

Find companies building AI agents, then check their careers pages for PM roles.

**Funding round scanning:**
1. `AI agent startup funding 2025 2026`
2. `"series A" OR "series B" "AI agent" startup 2025 2026`
3. `"raised" "million" "AI agent" OR "agentic" startup 2025 2026`
4. `TechCrunch "AI agent" startup funding 2025 2026`
5. `Crunchbase AI agent companies raised 2025 2026`

**AI company directories:**
6. `AI agent companies hiring 2025 2026`
7. `top AI agent startups list 2025 2026`
8. `"AI agent" company landscape OR ecosystem OR market map 2025 2026`
9. `Y Combinator AI agent companies batch 2025`
10. `AI startups Austin OR "San Francisco" OR "New York" hiring 2025 2026`

**Product launches:**
11. Search Product Hunt for recently launched AI agent products (last 3 months)
12. `"launched" "AI agent" product 2025 2026 startup`

For each company: check if in DB, probe ATS APIs, insert companies on supported ATS even if no PM roles now.

**After completing Round 2:** Append findings to results JSON, then update checkpoint. Do NOT continue to Round 3 until the checkpoint is updated.

### Round 3: AI-Focused VC Portfolio Mining

Mine portfolios of VCs investing in AI and agent companies.

**AI-heavy VCs:**
1. `a16z AI portfolio companies`
2. `Sequoia Capital AI portfolio companies`
3. `Lightspeed Venture Partners AI portfolio companies`
4. `Index Ventures AI portfolio companies`
5. `Founders Fund AI portfolio companies`
6. `Accel portfolio AI companies` (backed Decagon)
7. `Bain Capital Ventures portfolio AI` (backed Decagon)
8. `Greylock Partners AI portfolio companies`

**Logistics / Vertical-focused VCs:**
9. `Lux Capital portfolio companies AI logistics robotics`
10. `Eclipse Ventures portfolio AI robotics logistics`
11. `8VC portfolio AI logistics supply chain`

For each portfolio company: check if in DB, probe ATS APIs. Insert companies on supported ATS even if no PM roles now.

**After completing Round 3:** Append findings to results JSON, then update checkpoint. Do NOT continue to Round 4 until the checkpoint is updated.

### Round 4: AI PM Communities, Newsletters & Events

**Newsletters:**
1. AI Operators newsletter (latest issue) — 29 AI BizOps/PM roles per issue
2. Lenny's Newsletter job board — filter for AI PM roles
3. ai-jobs.net or similar AI-specific job aggregators

**Communities:**
4. `AI Engineer Summit jobs board 2025 2026`
5. `"hiring" "product manager" AI agent site:twitter.com OR site:x.com 2025 2026`
6. `"hiring" "product manager" AI agent site:linkedin.com 2025 2026`

**Conference sponsors:**
7. `AI Engineer Summit 2025 2026 sponsors exhibitors`
8. `NeurIPS 2025 sponsors exhibitors companies`

**After completing Round 4:** Append findings to results JSON, then update checkpoint. Do NOT continue to Round 5 until the checkpoint is updated.

### Round 5: AI PM Watchlist

Use this round for custom ATS companies and stale supported-ATS companies only. If a company is in `fresh_tracked_companies`, skip it unless stale behavior is required. For supported ATS companies, prefer direct API probes and canonical ATS URLs; for custom ATS, search `site:{careers_domain} "product manager"` with citation evidence.

**Tier 1 — Highest Priority:**

| Company | ATS | Token | Notes |
|---------|-----|-------|-------|
| Sierra | Ashby | sierra | 6 PM roles, Agent Dev + Platform + SDK. Co-founded by Bret Taylor. |
| Anthropic | Ashby | anthropic | 5 PM roles, Claude Code PM is dream role. |
| OpenAI | Ashby | openai | Finance Transformation PM scored 7. |
| Decagon | Ashby | decagon | 3 Agent PM roles (SF + NYC). |
| Harvey | Ashby | harvey | PM Agents + Staff PM Integrations. $178-242K. |
| Cresta | Ashby | cresta | Forward Deployed PM AI Agent (Remote $170-280K). |
| Pallet | Ashby | pallet | Founding Agent PM — logistics AI! Perfect industry fit. |
| LangChain | Ashby | langchain | PM LangSmith (NYC). Leading agent framework. |

**Tier 2 — Strong Signal:**

| Company | ATS | Token | Notes |
|---------|-----|-------|-------|
| Scale AI | Ashby | scaleai | AI PM + Gen AI Platform PM. |
| Intercom | Greenhouse | intercom | Forward Deployed PM. Customer AI agent platform. |
| Cloudflare | Greenhouse | cloudflare | AI Agents Platform PM (Austin hybrid!). |
| Zapier | Greenhouse | zapier | Sr PM AI Capabilities. Automation → agentic. |
| FleetWorks | Ashby | fleetworks | Sr PM — logistics AI voice agents (SF). Industry fit. |
| webAI | Ashby | webai | 3 PM roles in Austin! Distributed AI infrastructure. |
| Samsara | Greenhouse | samsara | Principal PM Agent Platform. IoT/fleet. |
| Block | Greenhouse | block | PM Automation (SF). AI-powered ops. |
| Fireworks AI | Ashby | fireworksai | Forward Deployed PM. AI inference. |
| Replit | Custom | — | Sr PM (AI dev tools). Check replit.com/careers. |

**Tier 3 — Logistics / Vertical AI:**

| Company | ATS | Token | Notes |
|---------|-----|-------|-------|
| GoMotive | Greenhouse | gomotive | AI Ops PM (Remote, scored 7). Fleet/logistics IoT. |
| Tribe AI | Lever | tribe-ai | Forward Deployed PM Lead. |
| Liberate | Ashby | liberate | AI PM — insurance AI agents (SF). |
| EliseAI | Ashby | eliseai | Founding Sr PM Healthcare. |
| Standard Bots | Ashby | standardbots | PM — robotics platform (NYC). |
| Handoff | Lever | handoff | PM — construction AI (Austin!). |
| Adaptive Security | Ashby | adaptivesecurity | PM — cybersecurity AI (NYC). |

Add companies discovered during Rounds 1-4 to this watchlist for future sprints.

**After completing Round 5:** Append findings to results JSON, then update checkpoint. Do NOT continue to Round 6 until the checkpoint is updated.

### Round 6: Probe Unresolved Companies

**Skip if last AI PM sprint was less than 14 days ago.** Check watchlist companies on custom ATS and AI companies with unresolved ATS from previous sprints.

**After completing Round 6:** Append findings to results JSON, then update checkpoint.

## Results Storage

**Output file:** `reports/discovery_sprint_{date}_ai_pm.json`

Write the JSON file incrementally after each round. Initialize it after Setup with an empty `companies` array. After each round, re-write the file with all accumulated results.

### JSON Format

```json
{
  "sprint_id": "ai_pm_YYYY-MM-DD",
  "date": "YYYY-MM-DD",
  "prompt_variant": "discovery_sprint_ai_pm.md",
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
          "title": "AI Agent Product Manager",
          "location": "San Francisco, CA",
          "url": "https://jobs.ashbyhq.com/company/job-id",
          "location_bucket": "sf_ny"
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

**Do NOT record:** wrong roles (ML Engineer, Product Designer, Sales Manager), dead URLs, fabricated URLs, PM roles at non-AI companies, or jobs outside target locations.

## Database Ingestion

After all rounds are complete and the output JSON is finalized, ingest findings into the database. Both scripts handle dedup automatically — safe to re-run.

1. **New pipeline companies** (supported ATS, verified):
   ```bash
   python scripts/ingest_sprint_companies.py reports/discovery_sprint_{date}_ai_pm.json
   ```
   Adds verified companies to the `companies` table. The pipeline discovers actual jobs on the next cycle. Dedup key: `(ats_provider, ats_token)`.

2. **Custom ATS jobs** (non-ATS companies):
   ```bash
   python scripts/ingest_sprint_jobs.py reports/discovery_sprint_{date}_ai_pm.json
   ```
   Extracts jobs from custom/unknown ATS companies and adds them to the `jobs` table with `source='discovery_sprint'`. Dedup key: `canonical_url`.

Record the ingestion results (added/skipped/errors) and include them in the Final Report.

## Final Report

Write summary to `reports/discovery_sprint_{date}_ai_pm.md` following the format of previous reports. Include these sections:
1. **Sprint Summary** — searches, new companies, jobs inserted by location_bucket, watchlist companies with new PM roles
2. **Top Roles — Builder Narrative Fit** — top 10-15 roles prioritizing founding PM, 0-to-1, logistics/vertical AI, operator-friendly language
3. **New Companies Added** — table with ATS, token, verified status, how discovered
4. **Discovery Candidates** — unsupported ATS companies
5. **AI PM Market Observations** — which sub-verticals hiring most, new agent companies, ATS patterns, salary trends, traditional PM vs operator preferences, emerging role titles
6. **Recommendations** — new watchlist additions, high-yield VCs/communities, incidental S&O roles found
7. **Token Usage Summary** — see format below

**Token Usage Summary format.** Use the `token_usage` data from the checkpoint to compute estimated tokens per phase and percentages:

```markdown
## Token Usage Summary

| Phase | WebSearches | WebFetches | Bash (ATS) | Bash (DB) | Est. Tokens | % of Total |
|-------|-------------|------------|------------|-----------|-------------|------------|
| Setup | 0 | 0 | 2 | 1 | 2,100 | 2% |
| Round 1 | 10 | 2 | 5 | 3 | 26,500 | 24% |
| Round 2 | 12 | 1 | 4 | 2 | 22,700 | 19% |
| ... | | | | | | |
| **Total** | **X** | **Y** | **Z** | **W** | **N** | **100%** |

Estimated tokens = (web_searches × 1500) + (web_fetches × 3000) + (bash_commands × 800) + (db_operations × 500)
```

Use actual counts from the checkpoint. Highlight the most expensive round and note optimization opportunities.

After writing the markdown report, **print a conversation summary** so the user can review without opening files:

```
=== DISCOVERY SPRINT RESULTS (AI PM) ===
Results JSON: reports/discovery_sprint_{date}_ai_pm.json

## New Companies (not yet tracked)
| Company | ATS | Token | # Jobs | Verified |
|---------|-----|-------|--------|----------|

## Already Tracked (with new matching jobs)
| Company | # Jobs Found |
|---------|-------------|

## Top Matching Jobs (Builder Narrative Fit)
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

1. **Update focus areas:** Replace `reports/discovery_focus_areas_ai_pm.md` entirely with your guidance for the next sprint.

## Important

- Do NOT modify any existing code files. This is a data + research operation.
- **NEVER fabricate job URLs.** Every URL must come directly from an API response or web page.
- **Do NOT write job descriptions or score jobs.** Leave those fields NULL.
- If a search returns no useful results, note it and move on.
- Prioritize breadth over depth.
- Do NOT re-scan supported ATS boards for companies already in `companies` unless stale (no fresh API-seen jobs in 7+ days).
- This prompt is independent of S&O discovery. Note incidental S&O roles in recommendations but don't insert them as `pm_agent_builder`.
