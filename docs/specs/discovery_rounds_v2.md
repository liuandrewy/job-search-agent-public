# Discovery Rounds v2 — Medium-Effort Expansions

## Overview

Three new discovery rounds to add to the sprint prompt, each targeting a high-signal channel that current rounds miss.

---

## Round 7: Funding Event Mining

**Hypothesis:** Companies that just raised (Series B-D) hire S&O roles within 3-6 months of close. Post-raise is the highest-probability window for these roles.

**Searches:**
1. `"series B" OR "series C" Austin tech 2026` — find recently-funded Austin companies
2. `"raised" "million" Austin startup 2026` — catch press releases
3. `site:techcrunch.com Austin OR Texas "series" 2026` — TechCrunch funding coverage
4. `site:crunchbase.com Austin "series B" OR "series C" 2025 2026` — Crunchbase listings
5. `"Austin startup" "funding round" 2026` — local press
6. `site:siliconhillsnews.com funding 2026` — Austin-specific tech news

**Workflow per company found:**
1. Check if already in `companies` table
2. Search `{company name} careers` to find ATS
3. Probe Greenhouse/Lever/Ashby APIs
4. If supported ATS → insert into `companies`
5. If unsupported ATS → insert into `discovery_candidates` with `source_round = 'round_7_funding'`
6. If relevant roles found → insert into `jobs`

**Why this works:** Funding announcements are public, timestamped, and highly correlated with S&O hiring. A company that raised $50M+ almost certainly needs ops leadership.

**Effort:** ~6 new search queries, no code changes (prompt-only).

---

## Round 8: Conference & Event Sponsor Mining

**Hypothesis:** Companies that sponsor tech/startup conferences are actively hiring and have budget. Sponsor lists are public and concentrated.

**Target events:**
1. **SaaStr Annual** — `site:saastr.com sponsors 2025 2026` (SaaS companies, all sizes)
2. **SXSW Interactive** — `SXSW 2026 startup sponsors exhibitors` (Austin-native, huge Austin presence)
3. **Austin Startup Week** — `Austin Startup Week 2025 2026 sponsors` (local)
4. **Capital Factory Demo Day** — `Capital Factory demo day 2025 2026 companies` (Austin accelerator)
5. **Dreamforce** — `Dreamforce 2025 sponsors exhibitors tech` (enterprise SaaS)
6. **Web Summit** — `Web Summit 2025 Austin OR Texas sponsors` (growth-stage tech)

**Workflow:** Same as Round 7 — extract company names, check ATS, probe APIs, insert.

**Why this works:** Conference sponsors skew toward growth-stage companies with revenue, exactly the stage where S&O roles exist. And sponsor lists are stable public pages that don't require authentication.

**Effort:** ~6 new search queries, no code changes (prompt-only).

---

## Round 9: LinkedIn Company Follow-Up

**Hypothesis:** LinkedIn is the largest job board. Even though we can't scrape it directly, Google indexes LinkedIn job postings and company pages. We can use LinkedIn as a discovery signal, then follow up on the company's actual ATS.

**Searches:**
1. `site:linkedin.com/company "Austin" "strategy and operations" OR "bizops" hiring`
2. `site:linkedin.com/jobs "strategy operations" Austin posted:month` (recent postings)
3. `site:linkedin.com/jobs "chief of staff" Austin tech`
4. `site:linkedin.com/jobs "business operations" manager Austin remote`
5. `site:linkedin.com/company "Austin, Texas" "51-200 employees"` (growth-stage company discovery)

**Workflow:**
1. Extract company names from LinkedIn search results (via Google snippets)
2. For each company NOT in our database:
   - Search `{company name} careers` to find their actual ATS
   - Probe Greenhouse/Lever/Ashby APIs
   - Insert into `companies` or `discovery_candidates` as appropriate
3. For specific job listings found:
   - Do NOT use the LinkedIn URL (will break)
   - Find the same job on the company's ATS via API probe or careers page
   - Insert the real ATS URL into `jobs`

**Important:** LinkedIn URLs should never be inserted as `canonical_url`. They're discovery-only — always resolve to the company's actual careers page.

**Why this works:** Google has indexed millions of LinkedIn job postings. The `site:linkedin.com/jobs` query is effectively searching Google's cache, not hitting LinkedIn's anti-bot protection. The company names and job titles in the snippets are enough to drive ATS probes.

**Effort:** ~5 new search queries, no code changes (prompt-only).

---

## Implementation Priority

| Round | Signal Quality | Effort | Recommended |
|-------|---------------|--------|-------------|
| Round 7: Funding Events | High (timed to hiring window) | Low (prompt-only) | Do first |
| Round 9: LinkedIn Follow-Up | Medium (broad but noisy) | Low (prompt-only) | Do second |
| Round 8: Conference Sponsors | Medium (seasonal, batch) | Low (prompt-only) | Do third |

All three are prompt-only changes — no code, no migrations, no API integrations. Add the search queries and workflow instructions to `prompts/discovery_sprint.md` and they'll run on the next sprint.

## Future: Automation Candidates

Once these rounds prove value manually, consider automating:
- **Funding events:** Crunchbase API ($) or periodic Google Alerts for "Austin series B/C"
- **Conference sponsors:** Scrape sponsor pages on a quarterly cadence
- **LinkedIn signals:** Not automatable without LinkedIn API access ($$$)

The `discovery_candidates` table will accumulate data to inform which automations are worth building — look for platforms with 5+ candidates to decide where to add ATS support.
