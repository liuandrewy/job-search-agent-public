# Discovery Coverage Analysis

**Purpose:** Living document tracking what's working, what's broken, where undiscovered jobs are hiding, and what to change. Updated by any Claude session running discovery sprints or pipeline work.

**Last updated:** 2026-03-23

---

## Source Coverage Map

### Automated Pipeline (runs every 4h via `src/main.py`)

| Source | Status | Companies | Jobs (all time) | Jobs (30d) | Notes |
|--------|--------|-----------|-----------------|------------|-------|
| greenhouse_api | **Active** | 441 | 7,594 (45.6%) | 5,042 | Core source. Fully public API. 12 new companies added via BuiltIn discovery. |
| ashby_api | **Active** | 414 | 3,665 (22.0%) | 2,340 | HTML scrape + GraphQL enrichment. |
| lever_api | **Active** | 109 | 1,083 (6.5%) | 439 | Fully public API. |
| workday_api | **Active** | 22 | 216 (1.3%) | 72 | POST-based pagination. Covers Microsoft, Dell, Salesforce. |
| builtin | **Active** | — | 279 (1.7%) | 181 | Scrapes builtinaustin.com. Also seeds new companies. Austin only. |
| chiefofstaff_network | **BROKEN** | — | 13 (0.1%) | 2 | Sitemap scraper. Site is NOT redesigned — JSON-LD is intact. Root cause: sitemap is a historical graveyard (170 URLs, most expired via 30-day `validThrough`), and the scraper uses it as primary source. The listing page (`/jobs`) shows only active jobs but is the fallback. Strategy inversion needed. Webflow pagination hash `4b2fa278_page` is also stale. |
| smartrecruiters_api | **NOT WIRED** | 28 tracked | 178 (1.1%) | 0 | Module fully built (fetch, transform, enrichment, identity, dashboard, 14 tests). Not a 1-line fix — 7 gaps across 5 files: `_ATS_PROVIDERS`, `_ALL_SOURCES`, `SMARTRECRUITERS_ENABLED`, `seed_source_parameters`, `_update_token_health`, `SOURCE_AUTHORITY` in dedup, `is_ats_url()`. Last ran Feb 8. |
| wellfound | **Manual-trigger only** | — | 2,619 (15.7%) | 2,521* | Three parallel implementations exist: (1) original HTTP scraper (dead, DataDome blocks), (2) Python CDP scraper (Windows-only, broken unit tests, Chrome-dependent), (3) TypeScript dashboard scraper (this is what produced the 2,619 jobs — bypasses Python pipeline entirely). PRD explicitly lists cron scheduling as a non-goal. `config.py` falsely lists it in `_ALL_SOURCES` / `WELLFOUND_ENABLED` but `main.py` has zero Wellfound code. *Recent batch run inflates 30d. |
| indeed | **Disabled** | — | 336 (2.0%) | 127 | 3-layer anti-bot system. CDP approach works but fragile. Only via manual scripts. |
| yc_companies | **BROKEN** | — | 0 (seeding only) | — | Algolia 403 is NOT a key expiry — the hardcoded key is the same one live on YC's website today. Likely origin/referrer restriction on the secured Algolia key. Adding `Referer: https://www.ycombinator.com/companies` header may fix it. But ROI is near-zero (seeds companies only, 0 direct jobs). Better alternative: `yc-oss/api` GitHub Pages JSON (5,690 companies, free, no key, daily updates). |

### Manual Discovery Sprint (Claude agent, on demand)

| Source | Jobs (all time) | Unique Companies | Notes |
|--------|----------------|------------------|-------|
| discovery_sprint | 618 (3.7%) | 221 | Manual web search + ATS probing. Primary mechanism for custom ATS coverage. |
| discovery_sprint_unverified | 19 (0.1%) | — | Sprint findings not yet verified. |
| manual | 19 (0.1%) | — | One-off script insertions (e.g., DoorDash before GH tracking). |

**Total jobs in DB: 16,639** across 1,530+ tracked companies (was undercounted at 1,000 due to Supabase query limit bug — see Pipeline Run #1 update).

---

## Critical Issues

### 1. SmartRecruiters Not Running (Medium Fix — 7 Gaps, 5 Files)

28 companies tracked on SmartRecruiters including ServiceNow (104 historical jobs) and Visa. The module, schema, enrichment, dashboard, identity, token extraction, ATS prober, and 14 unit tests are all fully built. But wiring it requires changes across 7 integration points:

| File | Gap |
|------|-----|
| `src/main.py` | Add to `_ATS_PROVIDERS`; add to provider list in `_update_token_health` |
| `src/config.py` | Add `SMARTRECRUITERS_ENABLED`; add `'smartrecruiters'` to `_ALL_SOURCES` |
| `src/processing/deduplication.py` | Add `'smartrecruiters_api': 100` to `SOURCE_AUTHORITY` (without this, BuiltIn wins over direct API during dedup) |
| `scripts/seed_source_parameters.py` | Add `('smartrecruiters', 'enabled', True, ...)` (without this, `get_param` returns `None` and provider is silently skipped) |
| `src/utils/url_normalizer.py` | Add `careers.smartrecruiters.com` to `is_ats_url()` (low priority) |

**Bonus:** SmartRecruiters fetches full JDs at discovery time (unlike GH/Lever/Ashby), so no separate enrichment pass is needed.

**Architectural note:** SmartRecruiters was never deliberately excluded — it entered the system organically via BuiltIn token extraction and manual imports. The infrastructure was built piecemeal but the main loop was never updated.

### 2. 555 "Dead" Company Boards (Three Distinct Populations — Not a Bulk Deactivation)

The 555 number conflates three populations that need different responses:

**Population A: Truly dead boards (~100-200 est.)** — Company gone, ATS deleted, endpoint returns 404. GetScale, Guild, Upstart etc. Safe to deactivate permanently.

**Population B: Data quality failures (~20-50 est.)** — Wrong tokens or malformed URLs. These should be FIXED, not deactivated:
- 14 Workday companies have bare domains (`https://salesforce`, `https://disney`) — regex fails instantly, returns `[]`, streak increments forever. The board is alive; the stored URL is broken.
- Ashby ghost boards (EliseAI, Whatnot, Airwallex minimum) — wrong slugs stored. BuiltIn shows active listings.

**Population C: Hiring freezes (~50-150 est.)** — Real company, live board, 0 open positions right now. Deactivating means missing their next hiring wave.

**Why bulk deactivation is dangerous:**
- `upsert_company()` defaults `is_active=True` — BuiltIn discovery will silently reactivate any deactivated company it still indexes, making deactivation non-durable.
- No `deactivated_at` timestamp or `deactivation_reason` column exists — no audit trail.
- No reactivation infrastructure — `deactivate_company()` is only called by one manual script (`fix_motive_duplicate.py`), never by automated logic.
- No dormant state — only binary active/inactive. No reduced-frequency polling option.

**Right approach:**
1. Run `audit_tokens.py` against all 555 to get actual 404 confirmation (separates Population A from B+C)
2. Fix Workday URLs and Ashby slugs (Population B)
3. Add a `dormant` state with reduced polling frequency for Population C
4. Add `deactivated_at` + `deactivation_reason` columns before any bulk action
5. Build reactivation monitoring (weekly probe of deactivated companies)

### 3. chiefofstaff.network Scraper — Wrong Strategy, Not Broken Site

**The site is NOT redesigned.** JSON-LD structure is intact, detail pages return valid data, sitemap is live. The failure has 4 layers:

**Layer 1 (primary): Sitemap is a historical graveyard.** 170 URLs including years of expired listings. Every listing has a 30-day `validThrough` window. The scraper fetches up to 150 and `_filter_active_jobs` discards nearly all of them as expired. The site never prunes old sitemap URLs.

**Layer 2: Primary/fallback strategy is inverted.** The listing page (`/jobs`) shows only currently-active jobs but is the fallback. The sitemap (historical dead listings) is primary. This is backwards.

**Layer 3: Stale Webflow pagination hash.** `4b2fa278_page` is a hardcoded Webflow internal collection ID. Changes silently on any site republish — pagination beyond page 1 returns page 1 again, no error.

**Layer 4: `failed` counter conflates HTTP errors with "no JSON-LD found."** Expired listings may return 200 with a generic "job not found" page (no JSON-LD), incrementing the same counter as actual HTTP failures. The "114/115 fail parsing" was a misread.

**Why sprints find 5-8 from the same source:** Sprints use Google search, which naturally surfaces only current non-expired listings. Google does the "is this still active?" filtering for free. The pipeline fetches all 170 sitemap URLs blindly.

**Fix:** Targeted rewrite of discovery strategy:
1. Invert primary/fallback — make listing page (`/jobs`) primary, drop sitemap
2. Determine the current Webflow pagination parameter (hash has changed)
3. Parse job URLs from listing page HTML, only fetch detail pages for jobs that pass title/location filters first
4. Remove or relax `_filter_active_jobs` (listing page only shows active jobs)

---

## Custom ATS Gap (Reframed — Not a Scraper Problem)

These companies use proprietary career sites with no public API:

| Company | Sprint Jobs | Est. Open S&O Roles | ATS |
|---------|-------------|---------------------|-----|
| **Google** | 60+ | 5-15 | careers.google.com (custom) |
| **Meta** | 11+ | 5-10 | metacareers.com (custom) |
| **Amazon** | 2+ | 20-40 (many poor fit) | amazon.jobs (custom) |
| **Uber** | 4+ | 8-15 | uber.com/careers (custom) |
| **Stripe** | 3+ | 5-10 | stripe.com/jobs (custom) |
| **T-Mobile** | 3 | 3-5 | careers.t-mobile.com (custom) |
| **Netflix** | 0 | unknown | jobs.netflix.com (custom) |

**Total estimated relevant roles missed per cycle: ~50-80**, of which a fraction would pass triage.

### Why Per-Company Scrapers Are the Wrong Answer

The `_ATS_PROVIDERS` model works because providers expose public, stable, rate-limit-tolerant APIs. Custom ATS companies are **categorically different**: walled gardens with active anti-bot detection. Each scraper requires 2-4 days build + ongoing maintenance + Chrome/Playwright infrastructure. 12 scrapers × 12 HTML structures × quarterly site refreshes = massive maintenance burden.

The codebase has already arrived at the correct architectural answer: custom ATS is a manual/sprint concern. The `discovery_candidates` table, Round 5 watchlist, and prompt's explicit "Custom" distinction all reflect this.

### Higher-ROI Paths (Already Partially Built)

**1. BuiltIn multi-city expansion (1-2 hours, highest ROI):** `base_url` is already parameterized via `source_parameters`. Adding `builtinsf.com`, `builtinnyc.com` is a configuration change. Surfaces Stripe, Notion, Brex, Ramp, Figma jobs. Limitation: Google/Meta don't post on BuiltIn.

**2. Ashby Common Crawl completion (medium effort, spec written):** `docs/specs/ashby_commoncrawl_discovery_plan.md` is fully written. `_ashby_slugs_from_cc.json` exists in repo root. Adds ~265 new Ashby boards. Many "custom ATS gap" companies at the AI-native tier (Anthropic, OpenAI, Sierra, Harvey, Decagon) are actually on Ashby — they're not custom ATS at all.

**3. Sprint cadence increase (zero effort):** S&O roles don't open and close in 48 hours. 7-14 day sprint coverage is actually adequate. The sprint already covers all watchlist companies in Round 5.

**4. Indeed output → database (medium effort, infrastructure constraints):** `IndeedCDPSession` is built and searches all custom ATS companies. Gap: Chrome dependency prevents cron use, output doesn't flow to the database, and custom ATS URLs won't parse through `token_extractor`.

**5. LinkedIn-via-Google (prompt-only, documented as Round 9):** `site:linkedin.com/jobs` queries in sprints. Discovery signal only — resolve to actual careers page, never store LinkedIn URLs as canonical.

---

## Discovery Sprint Overlap Analysis

**51% of discovery_sprint jobs (315 of 618) are for companies the pipeline already covers.** Top overlapping companies:

| Company | Pipeline Jobs | Sprint Jobs | Sprint Is Redundant? |
|---------|-------------|-------------|---------------------|
| DoorDash | 296 | 40 | Yes (now on GH) |
| Cloudflare | 51 | 28 | Yes |
| Samsara | 117 | 23 | Yes |
| Intercom | 44 | 17 | Yes |
| Figma | 58 | 14 | Yes |
| OpenAI | 211 | 12 | Yes |

These sprint jobs were historically valuable (sprint discovered company → company added to pipeline). But the pipeline now covers 964 boards — the sprint has outgrown its original purpose.

### Sprint Round Value Assessment

| Round | Token % | Unique Value | Recommendation |
|-------|---------|-------------|----------------|
| Round 1 (ATS board searches) | ~20-35% | Low for known companies, moderate for new | Cut searches by 50%. Most results are already tracked. |
| Round 2 (Regional discovery) | ~15-25% | Diminishing | Narrow to emerging-company queries. Broad searches ("Austin tech hiring") return known companies. |
| Round 3 (VC portfolio mining) | 0% (skipped) | Low (saturated after 6 passes) | Keep at 30-60 day cadence. |
| Round 4 (Newsletters) | ~15-30% | **Highest unique value.** | Keep and expand. Ali Rohde + chiefofstaff.network are top sources for genuinely new companies. |
| Round 5 (Watchlist) | ~20-25% | **High for custom ATS only.** Wasted on pipeline-covered companies. | Strip pipeline-covered companies. Keep only Google, Meta, Amazon, Vista, Serent, Bamboo Health. |
| Round 6 (ATS probes) | 0% (skipped) | Low (50+ failed probes accumulated) | Extend cadence to 30 days. |

### Systemic Sprint Architecture Issues (Deep Dive — 2026-03-23)

The overlap problem is not solvable by prompt edits alone. There are 6 structural issues:

**1. Static prompt + dynamic state = broken feedback loop.** Focus areas correctly identifies dead sources (BizOpsCareers, PSL, Flying Fish) and next-sprint recommendations, but cannot modify the hardcoded round instructions. The agent re-runs dead sources every sprint because they're baked into the prompt. Example: BizOpsCareers ECONNREFUSED for 3+ sprints, focus areas says "remove," but it's still in Round 4 of every prompt.

**2. Guardrails fire too late.** `existing_pairs` is checked when *recording* results to JSON, not before *issuing searches*. Round 1 searches `site:boards.greenhouse.io` and returns Faire, Figma, Brex — all tracked. The agent marks them `already_tracked: true` correctly, but the search budget is already spent. The guardrails prevent insertion, not wasteful searching.

**3. No programmatic ingestion pipeline.** Sprint output is JSON files requiring human review. `_sprint_update.py` is a hardcoded one-off, not a reusable ingestion tool. Focus areas has "Apply ASAP" items from Mar 19 that appear unactioned. No dedup check exists between sprint results and pipeline data.

**4. Sprint variants duplicate across locations.** Google, Meta, Amazon appear in Austin, SFNY, and Seattle watchlists independently. A multi-city role (e.g., Stripe SF/NYC/Seattle) gets "discovered" 3 times in the same week with no cross-sprint dedup.

**5. Token tracking is unreliable.** Seattle Sprint #3 logged Round 5 as all zeros despite clearly running checks. `db_operations` is 0 across all March sprints. Cost comparisons between rounds are unreliable.

**6. The sprint does 3 qualitatively different things — only one is unique:**
- Polling known ATS boards → **pipeline does this better** (every 4h vs weekly)
- Custom ATS watchlist + newsletters → **only sprints can do this** (Google, Meta, Amazon, chiefofstaff.network)
- ATS token resolution for new companies → sprints can do, but could be automated via ATS prober

---

## Where Remaining Undiscovered Jobs Are

Ranked by estimated impact. **Updated 2026-03-23** with corrected effort estimates after deep codebase investigation.

### Tier 1: High impact, fixable now
1. **SmartRecruiters wiring** — 28 companies unpolled. 7 gaps across 5 files (not a 1-line fix, but all straightforward). Bonus: fetches full JDs at discovery time.
2. **chiefofstaff.network strategy inversion** — Swap primary source from sitemap (graveyard) to listing page (active jobs only). Targeted rewrite, not a patch. The site works fine; our approach was wrong.
3. **BuiltIn multi-city expansion** — Add `builtinsf.com`, `builtinnyc.com`. `base_url` already parameterized. 1-2 hours. Covers custom ATS companies that post on BuiltIn (Stripe, Notion, Brex, Ramp, Figma).
4. **YC migration to yc-oss/api** — Replace broken Algolia with free GitHub Pages JSON (5,690 companies, daily updates, no key). 2-hour code change. Algolia could also be fixed by adding `Referer` header (5 min) but fragile long-term.

### Tier 2: High impact, medium effort
5. **Dead board triage (not bulk deactivation)** — Run `audit_tokens.py` against 555 companies. Fix Workday URLs (14 companies). Fix Ashby slugs (3+ companies). Add `dormant` state with reduced polling. Add `deactivated_at` + `deactivation_reason` columns. Only deactivate confirmed 404s.
6. **Ashby Common Crawl completion** — Spec is written (`docs/specs/ashby_commoncrawl_discovery_plan.md`), slug file exists. Adds ~265 Ashby boards. Many "custom ATS" companies are actually on Ashby (Anthropic, OpenAI, Sierra, Harvey).
7. **Sprint architecture refactor** — Not just prompt tweaks: remove Rounds 1-2 overlap with pipeline, build structured ingestion pipeline for sprint JSON, add cross-sprint dedup for multi-city roles, make round content dynamic (driven by focus areas, not hardcoded).

### Tier 3: Architecturally hard
8. **Wellfound — accept manual-trigger model** — The PRD says cron is a non-goal. The TypeScript dashboard scraper works. Clean up: remove `'wellfound'` from `_ALL_SOURCES` (phantom wiring), fix broken Python CDP unit tests, or delete dead Python implementations. Consider: authenticated HTTP with cookies from Supabase as a middle ground.
9. **Indeed output → database** — `IndeedCDPSession` is built. Needs: Chrome infrastructure for cron, transform/upsert pipeline integration, custom ATS URL handling in `token_extractor`.
10. **LinkedIn-via-Google (Round 9)** — Documented in `docs/specs/discovery_rounds_v2.md`. Prompt-only change. Discovery signal, not a direct source.

### Tier 4: Diminishing returns / wrong approach
11. ~~**Google/Meta/Amazon per-company scrapers**~~ — **Deprioritized.** 2-4 days build each + ongoing maintenance + Chrome infrastructure, for ~5-15 roles per company. Sprint coverage at 7-14 day cadence is adequate for S&O roles that don't open and close in 48 hours. BuiltIn multi-city + Ashby CC + sprint cadence cover most of the gap cheaper.
12. **More VC mining** — Austin saturated. SF/NYC/Seattle also saturated after 6+ passes. National VCs occasionally yield.
13. **Niche aggregators** — BizOpsCareers dead (ECONNREFUSED 3+ sprints). AI Operators possibly on hiatus (last issue Jan 22).

---

## Newsletter Source Health

| Newsletter | Last Checked | Yield | Status |
|------------|-------------|-------|--------|
| Ali Rohde Jobs | #249 (Mar 19) | 3 new verified companies per issue | **Active, high yield** — #250 expected ~Mar 27 |
| chiefofstaff.network | Mar 19 | 5-8 CoS/S&O roles per sprint | **Active, high yield** — most consistent non-ATS source |
| AI Operators | Vol 018 (Jan 22) | 0 recent | **Possibly on hiatus** — no Vol 019-022 found. Confirm status. |
| BizOps Careers | Mar 19 | 0 | **Dead** — empty 3+ consecutive sprints. Drop from rounds. |
| yourchiefofstaff (Substack) | Mar 19 | 0 | **Paywalled** — only 2 listings visible. Not worth the fetch. |

---

## Appendix: How to Update This Document

Any Claude session running a discovery sprint or pipeline analysis should append findings below, following this format:

```markdown
## Update: [Sprint Type] — [Date]
**Session:** [Austin/SFNY/Seattle/AI PM/Pipeline]
**Key findings:**
- ...
**New issues discovered:**
- ...
**Resolved issues:**
- ...
**Source health changes:**
- ...
```

---

## Update Log

### Update: Deep Codebase Investigation — 2026-03-23
**Session:** 7 parallel code-explorer agents investigating each critical issue against full codebase
**Key findings:**
- **SmartRecruiters:** Not a 1-line fix. 7 integration gaps across 5 files (main.py, config.py, deduplication.py, seed_source_parameters.py, url_normalizer.py). SOURCE_AUTHORITY missing means BuiltIn would win over direct API during dedup. Token health tracking excluded means zero_result_streak never updates. Module was never deliberately excluded — grew organically via BuiltIn token extraction.
- **chiefofstaff.network:** Site is NOT redesigned. JSON-LD intact, detail pages valid. Root cause: sitemap is a historical graveyard (170 URLs, most expired via 30-day validThrough). Scraper uses sitemap as primary source. Listing page (/jobs) shows only active jobs but is the fallback — strategy is inverted. Webflow pagination hash 4b2fa278_page is stale. Sprint finds 5-8 jobs because Google search naturally filters to current listings.
- **YC Algolia:** Key is NOT expired — it's the same key live on YC's website today. 403 is likely origin/referrer restriction. ROI near-zero (0 direct jobs, only seeds companies). yc-oss/api on GitHub Pages provides same data free, daily, no key.
- **Wellfound:** 3 parallel implementations exist, not one. The TypeScript dashboard scraper produced the 2,619 historical jobs. Python CDP scraper has broken unit tests (mock API surface that no longer exists). PRD explicitly lists cron as a non-goal. config.py falsely signals it's active.
- **Dead boards:** 555 count conflates 3 populations: truly dead (~100-200), data quality failures (~20-50, incl. 14 malformed Workday URLs), hiring freezes (~50-150). BuiltIn discovery will silently reactivate deactivated companies via upsert. No reactivation infrastructure exists. No dormant state.
- **Sprint efficiency:** 6 systemic issues beyond prompt edits. Static prompts can't consume dynamic focus areas. Guardrails fire after search budget is spent. No programmatic ingestion. Sprint variants duplicate across locations. Token tracking is unreliable.
- **Custom ATS gap:** Per-company scrapers are the wrong paradigm. BuiltIn multi-city (1-2 hrs), Ashby Common Crawl (spec written), and sprint cadence cover most of the gap cheaper. The pipeline architecture already correctly treats custom ATS as a manual/sprint concern.
**New issues discovered:**
- SmartRecruiters SOURCE_AUTHORITY=0 means BuiltIn wins dedup over direct API results
- SmartRecruiters _update_token_health excludes SR — zero_result_streak never updates for SR companies
- Wellfound Python CDP unit tests are broken (mock `fetch_single_page` no longer exists in module)
- Wellfound config.py phantom wiring (WELLFOUND_ENABLED defined, _ALL_SOURCES includes it, but main.py has zero code)
- Dead boards: BuiltIn upsert_company() with on_conflict defaults is_active=True, silently reverting deactivation
- Dead boards: deactivate_company() only called by one manual script, never by automated logic
- Sprint token tracking: Round 5 logged all zeros in Seattle Sprint #3 despite active execution
- Sprint: no cross-sprint dedup — same multi-city role discovered by Austin, SFNY, and Seattle variants independently
**Resolved issues (corrected diagnoses):**
- chiefofstaff.network: "Site redesigned" → actually sitemap strategy problem + expired validThrough dates
- YC Algolia: "API key expired" → actually origin/referrer restriction (same key still live on YC site)
- Dead boards: "Deactivate at streak > 20" → need triage first (3 populations), dormant state, reactivation monitoring
- Custom ATS: "Build per-company scrapers" → aggregator shortcuts (BuiltIn multi-city, Ashby CC) cover most of gap
- Wellfound: "Wire CDP into pipeline" → architecturally impractical (CDP + Windows-only + 600-1000s runtime + Chrome dependency)
**Source health changes:**
- smartrecruiters_api: BROKEN → NOT WIRED (module fully built, 7 integration gaps)
- chiefofstaff_network: "Site redesigned" → "Wrong scraping strategy" (site works fine)
- yc_companies: "Key expired" → "Origin restriction" (same key live on site)
- wellfound: "Disabled" → "Manual-trigger only" (by design per PRD)

### Update: Austin Sprint #32 Analysis — 2026-03-19
**Session:** Austin/Remote sprint + full pipeline code review
**Key findings:**
- SmartRecruiters not wired into pipeline (28 companies dark since Feb 8)
- 555/1,000 tracked companies are dead boards (zero_result_streak > 10)
- 51% of sprint jobs duplicate pipeline coverage
- Sprint Round 4 (newsletters) is highest unique value; Rounds 1-2 have diminishing returns
- Google is the single largest custom ATS gap (55 sprint jobs, 0 automated)
- chiefofstaff.network pipeline scraper severely underperforms vs sprint manual reads
**New issues discovered:**
- AI Operators newsletter possibly on hiatus since Jan 2026
- BizOps Careers appears permanently dead
- Wellfound contributed 15.7% of all jobs historically but is now disabled
**Source health changes:**
- SmartRecruiters: Active module, broken wiring (BROKEN)
- AI Operators: Active → Possibly on hiatus
- BizOps Careers: Low priority → Dead

### Update: SF/NYC Sprint #33 — 2026-03-19
**Session:** SFNY discovery sprint (sonnet subagent, monitored by opus)
**Key findings:**
- 38% of job URLs (25/65) are aggregator links (BuiltIn, CareerPuck, BizOps.careers) instead of canonical ATS URLs. Lyft (tracked as greenhouse/lyft) returned all 4 URLs via careerpuck.com. Sprint prompt says "prefer canonical ATS URLs" but agent didn't resolve them.
- Report inflated per-company job counts: Faire claimed 13 matches but JSON has 5; Figma claimed 14 but has 5; Brex claimed 8 but has 4. Agent likely counted API results broadly but only recorded a subset.
- Round 3 (VC mining) consumed 24% of tokens (~27k est.) but found zero new companies — every portfolio company was already tracked. a16z, Sequoia, Founders Fund are fully saturated.
- EliseAI, Whatnot, Airwallex all tracked on Ashby but API returns 0 jobs. BuiltIn shows active S&O listings for all three. Likely wrong Ashby org slugs — needs one-time investigation.
- Uber produced 4 strong NYC S&O roles (Sr Manager BizOps $162-180k, Strategic Ops Lead, Sr Strategic Ops Associate, Sr Strategy & Planning Associate). Custom ATS, only discoverable via sprint.
- chiefofstaff.network yielded 5 new SF/NYC candidates (AeroVect CoS NYC $160-200k verified, Salient Founder's Office SF $150-250k, Tenex CoS NYC, Intelligems CoS Brooklyn, Kaizen CoS SF). Continues to be highest unique-value source.
- Pigment "Sales Operations Manager, Revenue Operations" was included despite prompt excluding Sales Ops and Revenue Ops roles.
**New issues discovered:**
- Ashby ghost boards: EliseAI (ashby/eliseai), Whatnot (ashby/whatnot), Airwallex (ashby/airwallex) return 0 jobs via API but have active listings on BuiltIn. Tokens may be incorrect or boards may use different slugs. Pipeline is polling these every 4h for nothing.
- Agent URL quality: Sonnet subagent does not follow up BuiltIn/aggregator URLs with canonical ATS API lookups, even when the company's ATS provider and token are known. Prompt gap — needs explicit instruction to resolve aggregator URLs to canonical.
- Agent count inflation: Summary/report numbers don't match JSON data. Needs prompt instruction to derive counts from JSON, not from memory of API responses.
**Resolved issues:**
- None this session.
**Source health changes:**
- chiefofstaff.network: Remains **high yield** — 5 new candidates this sprint (SF/NYC)
- Ali Rohde Jobs #249: Attempted fetch returned 2025 content (paywalled/CSS-only). Mark as **degraded for automated fetch** — needs direct browser visit.
- bizops.careers: New third-party aggregator discovered. Agent used it for Google and Stripe job URLs. Not a primary source but indexes custom ATS roles.
**Numbers:**
- Jobs found: 65 | New companies: 15 | Already tracked: 31
- Estimated overlap with pipeline: ~78% (51/65 jobs are at companies the pipeline already covers via ATS API)
- Truly unique finds: ~14 jobs (11 custom ATS watchlist + 3 new company roles)
- Token usage: ~99,700 estimated (33 searches, 5 fetches, 34 ATS probes, 2 DB ops)

### Update: Seattle Sprint #3 — 2026-03-19
**Session:** Seattle discovery sprint (sonnet subagent, monitored by opus)
**Key findings:**
- 6 of 11 "new" companies are the same custom ATS companies already identified in Sprint #2 (Meta, Google, Amazon, T-Mobile, Zillow, Redfin). Re-discovering them wastes ~25% of sprint effort. Sprint needs a `known_custom_ats` list to skip re-probing.
- Round 3 (VC portfolio mining) was most expensive round (22% of tokens) with near-zero yield. PSL (all acquired), Flying Fish (URL changed), Ignition (404) — all known dead since Sprint #2 but still in the static prompt. Only find: CommerceIQ with 0 Seattle S&O roles.
- Round 6 re-probed Zillow and Redfin ATS tokens already confirmed custom in Sprint #2. Pure waste.
- Token tracking bug: Round 5 logged all zeros in JSONL despite clearly being an active round (Amazon, Google, Meta, Expedia, T-Mobile findings). Tool call counting was lost or misattributed.
- T-Mobile Corporate Strategy team is a genuine goldmine — 3 simultaneous Corporate Strategy Manager roles in Bellevue, suggesting team expansion. Custom ATS with expiring URLs, only discoverable via sprint search.
- Stripe was already tracked on Greenhouse but sprint found 5 multi-city S&O roles including Seattle. These should surface in next pipeline run — sprint re-scanning tracked companies is redundant here.
- Multi-city roles (Stripe 5, Meta 2) inflate the Seattle job count. All also list SF/NYC. No dedup or flagging vs other sprint variants.
- BizOpsCareers ECONNREFUSED for 3rd consecutive sprint. Focus areas noted removal but prompt is static.
**New issues discovered:**
- Sprint prompt is static — cannot act on "Next Sprint Plan" items from focus areas (e.g., remove PSL, replace Flying Fish). Focus areas correctly identifies dead sources, but the agent re-runs them anyway because they're hardcoded in the prompt.
- Zero DB operations logged across all rounds. Agent may not have properly queried `existing_pairs` or `fresh_tracked_companies` from Supabase, or just miscategorized bash calls.
- Otter (greenhouse/otter) added as "new company" with 0 matching jobs — a BizOps job appeared in search results but was already removed from the live board. Low-value noise entry.
**Resolved issues:**
- Remitly ATS confirmed as Workday (`remitly.wd5.myworkdayjobs.com/Remitly_Careers`) — flagged in Sprint #2 "Next Sprint Plan", now verified with a live role (Principal Business Manager). Ready to add to companies table.
- Expedia ATS confirmed as Workday (`expedia.wd108.myworkdayjobs.com`) — Director S&O Excellence role closed but tenant verified.
**Source health changes:**
- Ali Rohde Jobs #249: No Seattle/PNW roles this edition. Still active but low Seattle yield.
- BizOpsCareers: ECONNREFUSED 3rd sprint running. Confirmed **dead** — remove from all sprint prompts.
- yourchiefofstaff (Substack): Paywalled, limited visibility. Low value for automated fetch.
- Ignition Partners: Website migrated from ignitionpartners.com to ignition.vc, both 404. Mark as **dead source** for VC mining.
- Flying Fish Partners: URL changed to flyingfish.vc. Portfolio companies too early-stage for S&O roles. Mark as **low value** — consider removing from Seattle Round 3.
- chiefofstaff.network: Found AMD Director/CoS Seattle (posted 3/5/26). Remains **high yield** for Seattle.
**Numbers:**
- Jobs found: 18 | New companies: 11 | Already tracked: 3
- Estimated overlap with pipeline: ~39% (7/18 jobs at already-tracked companies — Stripe 5, Rover 1, Curri 1)
- Truly unique finds: ~11 jobs (T-Mobile 3, Google 2, Meta 3, Amazon 1, Remitly 1, AMD 1 — all custom ATS)
- Token usage: ~88,800 estimated (30 searches, 6 fetches, 28 ATS probes, 2 DB ops)
- Sprint runtime: ~19 minutes, 110 tool calls

### Update: Pipeline Run #1 — 2026-03-19
**Session:** Pipeline execution + code analysis
**Key findings:**
- **Supabase 1000-row limit bug:** `get_active_companies()` silently truncated at 1000 rows, missing 530 companies. This caused BuiltIn discovery to "rediscover" Samsara, Motive, and 10 other companies already in the DB. Fixed by adding pagination to the query.
- **Wellfound is listed as an active source but has no code path in `main.py`.** It appears in `get_active_sources()` output but `run_pipeline()` never fetches from it. The CDP scraper exists at `wellfound_graphql.py` but is completely disconnected from the pipeline.
- **Pipeline ran all sources in 1003s (16.7 min)** against 1200s max. Tight margin — adding Wellfound or SmartRecruiters without removing dead weight could push past timeout.
- **14/22 Workday companies have invalid URL formats** (bare domains like `https://salesforce`, `https://disney`). These fail instantly every run but still consume time.
- **chiefofstaff.network scraper is now fully broken:** 114/115 pages failed parsing, 0 active jobs returned. Site structure has likely changed since the scraper was written.
- **YC Algolia API returns 403 Forbidden.** API key is expired or revoked. Zero companies discovered.
- **488/974 companies (50%) had filtered results.** Half the company list produces nothing after location + title filters are applied.
- **Dashboard enrichment Phase 5e returns 404** — the `/api/enrich` Vercel route appears to be missing or renamed.
**New issues discovered:**
- `get_active_companies()` pagination bug affected every pipeline run since company count exceeded 1000. Any downstream code using this function (BuiltIn discovery, token health, etc.) was operating on an incomplete dataset. Now fixed.
- `discover_new_companies()` made a redundant second call to `get_active_companies()`, re-fetching 1530 rows it already had. Fixed by passing the existing list through.
- Wellfound has zero pipeline integration despite being the broadest historical source (15.7% of all jobs, 1,008 unique companies).
- Lever had 12 timeouts out of 109 companies this run (11% failure rate).
**Resolved issues:**
- `get_active_companies()` pagination: Fixed — now returns all 1530 companies instead of truncating at 1000.
- BuiltIn false discovery: Fixed — passing pre-fetched companies list eliminates redundant DB call and ensures all existing companies are checked.
**Source health changes:**
- yc_companies: Active → **BROKEN** (Algolia 403 Forbidden)
- chiefofstaff_network: Active → **BROKEN** (114/115 pages fail parsing, 0 active jobs)
- wellfound: Disabled → **Not wired** (code exists but no call path in main.py)
- Dashboard enrichment API: **404** — route missing on Vercel
- greenhouse_api: 429 → 441 companies (12 added by BuiltIn discovery, some were false duplicates)
**Numbers:**
- Jobs discovered: 37,336 | After dedup: 32,142 | After filters: 3,067 | Ingested: 3,067
- New companies: 12 (false — most already existed, caused by 1000-row bug)
- Duplicates marked: 592 (588 exact + 4 fuzzy)
- Pipeline runtime: 1003s (16.7 min)
- Sources succeeded: 884 | Sources failed: 92 (9.4% failure rate)
