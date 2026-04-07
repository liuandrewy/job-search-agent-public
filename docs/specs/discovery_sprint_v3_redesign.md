# Discovery Sprint v3 — Redesign Plan

**Author:** Claude Code session, 2026-03-23
**Status:** Approved — ready for implementation
**Context:** Based on deep codebase investigation (7 parallel agents), analysis of Sprint #33 (SFNY), Sprint #3 (Seattle), Sprint #32 (Austin), Pipeline Run #1, and a full critique pass. See `docs/discovery_coverage_analysis.md` for findings.

---

## Problem Statement

The current discovery sprint architecture (6 rounds × 5 location variants) was designed when the pipeline covered ~200 companies. The pipeline now covers 964+ boards across Greenhouse/Lever/Ashby/Workday. Recent sprints show:

- **SF/NYC #33:** 78% overlap with pipeline. Only 14/65 jobs were truly unique (11 custom ATS, 3 new companies).
- **Seattle #3:** 39% overlap. 11 unique finds — all from Round 5 (custom ATS watchlist) or manual Workday resolution.
- **Rounds 1-3** consumed 55-85% of token budget with near-zero unique yield in mature geos.
- **Sprint variants duplicate across locations** — same multi-city role discovered 3x independently.
- **Static prompts can't learn** from focus areas (dead sources like BizOpsCareers re-scanned every sprint).
- **No programmatic ingestion path** — sprint JSON requires manual review with no tooling.

## Design Goals

Two distinct output streams:

1. **New pipeline companies** — Discover companies not yet in the `companies` table that use a supported ATS (Greenhouse, Lever, Ashby, Workday, SmartRecruiters). Add them so the pipeline picks them up on the next 4h cycle. The pipeline discovers the actual jobs — the sprint only needs to find and verify the company.
2. **Custom ATS leads** — Identify high-fit S&O roles at companies with proprietary career sites (Google, Meta, Amazon, etc.). Store separately for manual review and application. NOT inserted into the main DB.

Plus: maximize discovery of genuinely new information per token spent.

## Scope

**In scope:** S&O discovery sprints (combined, austin, sfny, seattle, chi_atl variants).

**Out of scope:** The AI PM sprint (`discovery_sprint_ai_pm.md`) is a different product — different role profile ("AI Agent PM", "Forward Deployed PM", "Operator-builder"), different watchlist (30+ companies with Tier 1/2/3 breakdown), different VC portfolios (AI-heavy), different search queries, separate focus areas file. It stays as its own prompt and gets its own cleanup pass later.

## What Gets Eliminated

### Round 1 (ATS Board Searches) — KILL

Current searches: `site:boards.greenhouse.io OR site:jobs.lever.co OR site:jobs.ashbyhq.com "Strategy & Operations" {location}`

**Why:** The pipeline polls these 964 boards every 4 hours. These searches return the same companies. The guardrail (`existing_pairs`) fires at recording time, not search time — the search budget is spent before we discover the result is redundant. Consumed 20-35% of tokens per sprint.

**What's preserved:** The `site:builtinsf.com`, `site:chiefofstaff.network` searches from Round 1 had genuine value for finding NEW companies. These move to the new Round 1 (New Company Discovery).

### Round 2 (Regional Discovery) — KILL

Current searches: `"Austin tech companies hiring 2026"`, `"SF AI startups hiring"` etc.

**Why:** Broad searches return known companies. BuiltIn discovery already seeds new companies from job listings. When this round finds something new, it's usually already on a supported ATS — the prober catches it anyway. Consumed 15-25% of tokens with diminishing returns.

### Round 3 (VC Portfolio Mining) — KILL from regular sprints

**Why:** Fully saturated across all geos. Austin 99% saturated (noted in prompt). SF/NYC: Sprint #33 burned 24% of tokens, zero new companies. Seattle: PSL all acquired, Ignition 404, Flying Fish too early-stage.

**Preserved as:** Standalone quarterly script, not part of every sprint. When run, it should load `existing_pairs` and only probe companies NOT already tracked.

### Pipeline-Covered Companies from Watchlist — KILL

DoorDash, Airbnb, Block, Microsoft, Dell, ServiceNow, Salesforce, Procore, Remitly, Smartsheet, Miro are all on supported ATS (Greenhouse, Workday, SmartRecruiters). Checking them in sprints is redundant — the pipeline sees them every 4 hours.

### Per-Location Prompt Variants — CONSOLIDATE

5 S&O prompts (combined, austin, sfny, seattle, chi_atl) → 1 unified prompt with explicit per-location search blocks. Eliminates multi-city role duplication and prompt maintenance overhead.

---

## New Round Structure

### Round 1: New Company Discovery (Goal 1 — feed the pipeline)

**Purpose:** Find companies not yet in `existing_pairs` that use supported ATS.

The prompt will contain **explicit per-location search blocks** (not a vague "iterate over locations" instruction). Each location bucket gets its own named section with specific searches. This avoids Google search bias when batching locations.

```
## Round 1A: Austin/Remote Searches
1. site:builtinaustin.com "strategy" OR "operations" OR "chief of staff"
2. "series B" OR "series C" Austin tech 2026
3. site:techcrunch.com Austin "series" 2026 hiring

## Round 1B: SF/NYC Searches
1. site:builtinsf.com "strategy" OR "operations" OR "chief of staff"
2. site:builtinnyc.com "strategy" OR "operations" OR "chief of staff"
3. "series B" OR "series C" "San Francisco" tech 2026
4. "series B" OR "series C" "New York" tech 2026
5. site:linkedin.com/jobs "strategy operations" "San Francisco" 2026
6. site:linkedin.com/jobs "strategy operations" "New York" 2026

## Round 1C: Seattle Searches
1. site:builtinseattle.com "strategy" OR "operations" OR "chief of staff"
2. "series B" OR "series C" Seattle tech 2026

## Round 1D: Newsletter & Community Sources
1. Ali Rohde Jobs — fetch latest edition from https://alirohdejobs.substack.com/
2. Dynamic sources from focus areas — read "Active Discovery Sources" section, skip DEAD/PAUSED
```

**For every new company found (across all sub-rounds):**
- Check `company_name.lower()` against `existing_names` first. If known, skip immediately.
- Probe GH/Lever/Ashby/SmartRecruiters/Workday APIs with token guesses (company name lowercased, no spaces, with hyphens, common variants).
- If supported ATS found → add to `new_companies` output with `verified: true`.
- If custom ATS or no ATS found → add to `custom_ats_leads` output with the careers URL.
- If ATS probe fails → record in focus areas as "failed probe, retry in 14 days."

**Checkpoint granularity:** Each sub-round (1A, 1B, 1C, 1D) is a separate checkpoint unit. If interrupted after 1A and 1B, resume from 1C.

**Merge of old Round 6:** ATS probing for unresolved companies is now integrated into this round. No separate probe round needed.

### Round 2: Custom ATS Watchlist (Goal 2 — leads for manual review)

**Purpose:** Find S&O roles at companies with proprietary career sites that the pipeline cannot poll.

**Watchlist (custom ATS only):**

| Company | Search Strategy | Locations |
|---------|----------------|-----------|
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

**Rules:**
- Use WebSearch (Google), never direct fetch (anti-bot).
- Record: company, title, location, URL (from search result), date found, location_bucket.
- Output goes to `sprint_custom_ats_leads_{date}.json`, NOT the main companies JSON.
- Add any new custom ATS companies discovered in Round 1 to this watchlist dynamically.
- If a company on this list is found to have moved to a supported ATS, remove from watchlist and add to pipeline companies instead.
- Read "Custom ATS Watchlist Overrides" from focus areas to ADD/REMOVE companies dynamically.

### Round 3: chiefofstaff.network Deep Scan (Serves both goals)

**Purpose:** Dedicated deep read of chiefofstaff.network. This source consistently produces the highest unique value but is currently split across multiple rounds. Consolidate into one focused pass.

**Approach:**
1. Fetch the listings page (`/jobs`) — this shows only active jobs, sorted by recency. Do NOT use the sitemap (it's a historical graveyard of expired listings — this is why the pipeline scraper is broken).
2. For each listing: extract company name, title, location, salary (if shown), company stage.
3. Apply title and location filters from Target Role Profile.
4. For each matching listing:
   - If company is in `existing_pairs` on a supported ATS → skip (pipeline has it).
   - If company is new and on supported ATS → add to `new_companies` output (Goal 1).
   - If company is on custom/unknown ATS → add to `custom_ats_leads` output (Goal 2).
5. Fetch detail pages only for companies that pass filters and are NOT already tracked. Minimizes HTTP requests.

---

## Structural Changes

### 1. Single Unified Prompt with Per-Location Blocks

One prompt file: `prompts/discovery_sprint_v3.md`

**Location handling:** The prompt contains explicit search blocks per location (Round 1A/1B/1C). Not a vague "iterate" instruction — specific queries for each geo, avoiding Google's search bias when batching locations in one query.

**Override:** The user can narrow locations when launching: `"Run discovery sprint for seattle only"` — the agent skips non-Seattle sub-rounds. The prompt will include an explicit instruction: "If the user specifies a location filter, run ONLY the sub-rounds for that location."

**AI PM:** Stays separate as `discovery_sprint_ai_pm.md`. Not part of this redesign.

### 2. Two Output Files

```
reports/sprint_new_companies_{date}.json     — Goal 1: companies to add to pipeline
reports/sprint_custom_ats_leads_{date}.json  — Goal 2: jobs to review manually
```

**new_companies schema:**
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
          "location_bucket": "austin_remote",
          "url": "https://boards.greenhouse.io/company/jobs/123"
        }
      ]
    }
  ]
}
```

Note: `ats_provider` is always a supported ATS. Custom ATS companies go to the leads file instead. The `matching_jobs` field is evidence/documentation that the company has relevant roles — the pipeline will discover the actual jobs once the company is added. The ingestion script does NOT need to insert these jobs.

**custom_ats_leads schema:**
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
      "date_found": "2026-03-23",
      "notes": "Found via WebSearch"
    }
  ]
}
```

### 3. Dynamic Source List via Focus Areas

The prompt does NOT hardcode newsletter URLs or dead sources. Instead:

**In the prompt:**
```
Read `reports/discovery_focus_areas.md` for:
- "Active Discovery Sources" — check each, skip DEAD/PAUSED
- "Custom ATS Watchlist Overrides" — add/remove companies from Round 2
- "Failed Probes" — skip ATS probing for companies with recent failures
- "Next Sprint Notes" — any ad-hoc instructions from the user
```

**In focus areas (managed by post-sprint update):**
```markdown
## Active Discovery Sources
- Ali Rohde Jobs: https://alirohdejobs.substack.com/ (last checked: #249, 2026-03-19) — ACTIVE
- chiefofstaff.network: ACTIVE (last: 2026-03-19, yield: 5-8/sprint)
- AI Operators: PAUSED (last issue Jan 22, no new issues found)
- BizOps Careers: DEAD (ECONNREFUSED 3+ sprints)
- yourchiefofstaff: DEAD (paywalled)

## Custom ATS Watchlist Overrides
- (none currently — base watchlist in prompt is canonical)

## Failed Probes (skip until date)
- Zillow: custom ATS confirmed 2026-03-10, skip probing until 2026-04-10
- Redfin: custom ATS confirmed 2026-03-10, skip probing until 2026-04-10

## Next Sprint Notes
- (user can add ad-hoc instructions here)
```

This solves the static prompt problem: dead sources get marked DEAD in focus areas after one sprint and are automatically skipped by subsequent sprints, without editing the prompt file.

### 4. Aggressive Exclusion Set in Setup

Current setup loads `existing_pairs` (provider, token) and `fresh_tracked_companies` (seen in 7 days). The guardrail fires at recording time.

**New setup also loads:**
- `existing_names` — set of `company_name.lower()` from ALL companies (including `is_active=False`) to prevent rediscovering deactivated companies.

**New guardrail behavior:**
- Before processing ANY search result, check `company_name.lower() in existing_names`. If yes, skip immediately — don't probe, don't record, don't spend tokens.
- This doesn't prevent the search query itself (can't control what Google returns), but it prevents the agent from wasting time on known companies downstream.

### 5. Ingestion Script

New file: `scripts/ingest_sprint_companies.py`

```
Usage: python scripts/ingest_sprint_companies.py reports/sprint_new_companies_2026-03-23.json [--dry-run]
```

**What it does:**
For each company in the JSON with `verified: true`:
1. Check against `existing_pairs` from DB (double-check, not just the sprint's cache)
2. If new: `upsert_company(name, ats_provider, ats_token, careers_url, is_active=True)`
3. Print summary: N companies added, M already existed, K skipped (unverified)

**What it does NOT do:**
- Insert jobs. The pipeline discovers jobs automatically once the company is in the DB. The `matching_jobs` field in the JSON is evidence for human review, not data to ingest.
- Handle custom ATS leads. Those stay in the leads file for manual review.

**Note on Workday tokens:** Workday tokens are full URL paths (e.g., `remitly.wd5.myworkdayjobs.com/Remitly_Careers`), not short slugs like Greenhouse/Lever. The ingestion script must store them in the exact format `src/discovery/workday.py` expects. The sprint JSON should include the full Workday URL as the `ats_token`.

This closes the ingestion bottleneck. Sprint finds → user reviews JSON → runs ingest → pipeline picks up next cycle.

---

## What's Preserved from v2

- **Checkpoint/resume system** — same mechanism, updated for sub-rounds (1A/1B/1C/1D, 2, 3).
- **Token usage tracking** — same estimation multipliers, same JSONL log.
- **"Codebase is read-only" rule** — sprint agents don't modify code.
- **"No DB writes" rule** — sprint writes to JSON files only. Ingestion is a separate manual step.
- **Fetch resilience rules** — timeouts, no retries, anti-bot site list, graceful skip.
- **Focus areas post-sprint update** — same concept, expanded role as dynamic source list.
- **URL rules** — never fabricate, prefer canonical ATS URLs.
- **Target Role Profile** — same include/exclude/seniority/industry filters.

---

## Estimated Impact

| Metric | Current (v2) | Proposed (v3) | Change |
|--------|-------------|---------------|--------|
| Rounds per sprint | 6 | 3 (with sub-rounds) | -50% |
| Sprint variants | 5 location-specific S&O + 1 AI PM | 1 unified S&O + 1 AI PM (unchanged) | -80% prompt maintenance |
| Overlap with pipeline | 51-78% | ~5% (only if BuiltIn returns tracked companies) | -90% waste |
| Unique company yield | 3-15 per sprint | Similar (same high-value sources, less noise) | Maintained |
| Custom ATS lead yield | Mixed into main JSON | Dedicated file, cleaner signal | Improved |
| Ingestion bottleneck | Manual review, no tooling | JSON → ingest script | Eliminated |
| Cross-location dedup | None (same role found 3x) | Built-in (1 sprint, all locations) | Eliminated |

---

## Migration Path

1. Write `prompts/discovery_sprint_v3.md` (new unified prompt)
2. Update `reports/discovery_focus_areas.md` to new section format (migrate pending items from current format)
3. Write `scripts/ingest_sprint_companies.py`
4. Run one v3 sprint, compare yield to recent v2 sprints on: (a) new companies found, (b) custom ATS leads found, (c) pipeline overlap %
5. If yield is maintained: archive v2 S&O prompts to `prompts/archive/`, update CLAUDE.md references
6. v2 and v3 use different `prompt_variant` values in checkpoints, so they can coexist during transition

---

## Resolved Questions (from critique)

1. **AI PM sprint:** Stays separate. Not part of this redesign. Gets its own cleanup pass later.
2. **VC mining:** Standalone quarterly script. Not part of the regular sprint.
3. **Custom ATS watchlist cadence:** Weekly is sufficient — S&O roles don't turn over in 48 hours.
4. **Ingestion script and jobs:** The script only inserts companies. The pipeline discovers jobs. `matching_jobs` is documentation, not data to ingest.
5. **Workday token format:** Ingestion script must store full URL path, not short slug. Documented above.
6. **Serent/Bamboo Health/Vista:** These are on unsupported ATS (Breezy HR, Rippling, Custom) — they belong in the custom ATS watchlist, not the "kill" list. Fixed in Round 2 watchlist above.
7. **existing_names scope:** Includes `is_active=False` companies to prevent rediscovering deactivated companies.
8. **Location handling:** Explicit per-location search blocks (1A/1B/1C), not a vague "iterate." Each sub-round is a checkpoint unit.
9. **chi_atl:** Chicago/Atlanta can be added as a Round 1 sub-round (1E) if needed. Not included in default — it was a one-off exploration.
