# PRD: AI Agent PM Discovery Prompt

## Problem

The existing discovery prompts (`discovery_sprint.md`, `discovery_sprint_austin.md`, `discovery_sprint_sfny.md`) are optimized for Strategy & Operations roles. The `pm_agent_builder` search track exists in the DB and gets 2 search queries bolted onto the S&O prompt, but it's an afterthought — not a real discovery engine.

The current DB has ~50 PM-track jobs scored 5-8, almost entirely from S&O sprint side-effects. A dedicated prompt would systematically surface the AI PM market.

## Goal

Create a standalone discovery prompt (`prompts/discovery_sprint_ai_pm.md`) that Opus runs independently of S&O sprints to discover AI Agent PM roles across all locations.

## Target Candidate Narrative

Andrew's angle is **not** traditional PM pedigree. It's:
- S&O/CoS background at an AI-native logistics company (aifleet)
- Built analytics/automation functions, shipped dashboards, designed algorithms with CTO
- Consulting foundation (Kearney, Deloitte) in digital transformation
- Comfort operating in ambiguity at early-stage companies

The prompt should prioritize roles that value **scrappy operator-builders** over PM craft veterans. Think: founding PM at a Series A AI company, Forward Deployed PM, Agent PM at a logistics/vertical AI startup — not "Staff PM, Core Platform" at a late-stage company that requires 8+ years of PM experience.

## Role Scope

### Include (Primary — highest signal)
- **Agent-specific PM roles at AI companies:** "Agent Product Manager", "PM - Agents", "AI Agent PM", "Agent Platform PM"
- **Forward Deployed PM / Solutions PM at AI companies:** Client-facing roles deploying AI agents at customer sites
- **Founding/early PM at AI startups:** First PM hire, "0-to-1" product roles at Series A-C AI companies
- **AI Operations PM / Automation PM:** Building internal AI agent capabilities
- **PM roles at logistics/supply-chain AI companies:** Direct industry fit from aifleet

### Include (Secondary — lower signal but worth surfacing)
- **General PM at AI-native companies** where the core product involves agents/LLMs, even if title doesn't say "Agent" (e.g., PM at Anthropic, Sierra, Harvey)
- **PM at AI-enabled companies** building agent features (Zapier AI, Cloudflare AI Agents, Okta for AI Agents)
- **Technical PM / AI PM** at early-stage companies valuing operator backgrounds

### Exclude
- Product Marketing Manager, Product Designer, Product Analyst, Growth PM
- Engineering IC, ML Engineer, Data Scientist, Research Scientist
- DevOps, MLOps, Platform Engineer
- Associate PM, Junior PM, APM programs
- VP Product, CPO, SVP (too senior)
- PM roles at non-tech/non-AI companies
- PM roles requiring 8+ years dedicated PM experience (mismatch with Andrew's operator background)

## Seniority Band

Mid through Senior: Senior PM, Staff PM, Principal PM, PM (no modifier), Director of Product at early-stage companies. Exclude Associate/Junior PM and VP+/C-suite.

## Location

All locations in one prompt. Assign `location_bucket`:
- `'austin_remote'` — Austin, Remote (US), Texas
- `'sf_ny'` — San Francisco, NYC (in-office or hybrid)

SF will naturally dominate since that's where AI companies cluster. That's fine.

## Discovery Rounds

### Round 1: Direct AI PM Job Searches (~20 queries)

Targeted searches for AI agent PM roles specifically.

**Agent-specific:**
1. `"agent product manager" OR "AI agent PM" hiring 2025 2026`
2. `"product manager" "AI agent" OR "AI agents" (Austin OR Remote OR "San Francisco" OR "New York") -engineer -designer`
3. `"product manager" (LLM OR "large language model" OR "agent platform" OR "agentic") -engineer -MLOps`
4. `"forward deployed product manager" OR "forward deployed PM" AI`
5. `"founding product manager" AI OR "artificial intelligence" startup`

**AI company PM (broader):**
6. `site:greenhouse.io "product manager" "AI" OR "agent" OR "LLM"`
7. `site:lever.co "product manager" "AI" OR "agent" OR "LLM"`
8. `site:ashbyhq.com "product manager" "AI" OR "agent" OR "LLM"`
9. `"product manager" (Anthropic OR OpenAI OR Sierra OR Decagon OR Harvey OR Cresta) hiring`
10. `"AI product manager" (Austin OR Remote OR "San Francisco" OR "New York" OR "NYC") hiring 2025 2026`

**Automation / AI Ops:**
11. `"AI operations" product manager OR program manager (Austin OR Remote OR "San Francisco" OR "NYC")`
12. `"automation" product manager AI (Austin OR Remote OR "San Francisco" OR "NYC") -marketing`

**Logistics / Vertical AI:**
13. `"product manager" (logistics OR "supply chain" OR fleet OR freight) AI OR "artificial intelligence" -engineer`
14. `"product manager" (insurance OR healthcare OR legal) "AI agent" OR "AI-powered" -engineer`

**LinkedIn/Glassdoor:**
15. `site:linkedin.com/jobs "agent product manager" OR "AI product manager"`
16. `site:linkedin.com/jobs "product manager" "AI agent" (Austin OR "San Francisco" OR "New York" OR Remote)`
17. `site:glassdoor.com/job-listing "product manager" "AI agent"`

**Startup-specific:**
18. `site:workatastartup.com "product manager" AI`
19. `site:wellfound.com "product manager" AI agent`
20. `"product manager" "series A" OR "series B" AI agent startup hiring`

### Round 2: AI Company Discovery (New companies building AI agents)

Focus: find companies building AI agents, then check their careers pages for PM roles.

**Funding round scanning:**
1. `AI agent startup funding 2025 2026`
2. `"series A" OR "series B" "AI agent" startup 2025 2026`
3. `"raised" "million" "AI agent" OR "agentic" startup 2025 2026`
4. `TechCrunch "AI agent" startup funding 2025 2026`

**AI company directories:**
5. `AI agent companies hiring 2025 2026`
6. `top AI agent startups list 2025 2026`
7. `"AI agent" company landscape OR ecosystem map 2025 2026`
8. `Y Combinator AI agent companies 2025 2026`

**Product launches:**
9. Search Product Hunt for recently launched AI agent products (last 3 months)
10. `"launched" "AI agent" product 2025 2026 startup`

For each company found: search `{company name} careers` or `{company name} jobs`, probe ATS APIs.

### Round 3: AI-Focused VC Portfolio Mining

Mine portfolios of VCs known to invest in AI/agents.

**AI-heavy VCs:**
1. `a16z AI portfolio companies` OR `site:a16z.com/portfolio` filter for AI
2. `Sequoia Capital AI portfolio companies`
3. `Benchmark AI portfolio` (backed Sierra, Anthropic early)
4. `Lightspeed Venture Partners AI portfolio`
5. `Index Ventures AI portfolio companies`
6. `Founders Fund AI portfolio companies`
7. `Accel AI portfolio companies` (backed Decagon, others)
8. `Bain Capital Ventures AI portfolio` (backed Decagon)
9. `Greylock Partners AI portfolio`

**Logistics-focused VCs (given aifleet background):**
10. `Lux Capital portfolio companies AI logistics`
11. `Eclipse Ventures portfolio AI robotics logistics`
12. `8VC portfolio AI logistics supply chain`

For each portfolio company: check if in DB, probe ATS, check for PM roles.

### Round 4: AI PM Community & Newsletter Sources

**Newsletters:**
1. Check AI Operators newsletter (latest issue) — 29 AI BizOps/PM roles per issue
2. Check Lenny's Newsletter job board for AI PM roles
3. Check ai-jobs.net or similar AI-specific job aggregators
4. Search for "AI product manager" jobs on Otta

**Communities:**
5. `AI Engineer Summit jobs board 2025 2026`
6. Search for AI PM job boards, Slack communities, Discord servers
7. `"we're hiring" "product manager" AI agent site:twitter.com OR site:x.com`

**Conference sponsors (companies spending on AI = likely hiring):**
8. `NeurIPS 2025 sponsors exhibitors`
9. `AI Engineer Summit 2025 sponsors companies`

### Round 5: AI PM Watchlist

Always check these companies every sprint. Search for PM roles at each.

**Tier 1 — Highest Priority (Active PM hiring, top scores in DB):**

| Company | ATS | Notes |
|---------|-----|-------|
| Sierra | Ashby (sierra) | 6 PM roles (score 7-8), Agent Dev + Platform + SDK + Lifecycle |
| Anthropic | Ashby (anthropic) | 5 PM roles, Claude Code PM is dream role |
| OpenAI | Ashby (openai) | Finance Transformation PM scored 7 |
| Decagon | Ashby (decagon) | 3 Agent PM roles (SF + NYC) |
| Harvey | Ashby (harvey) | PM Agents + Staff PM Integrations |
| Cresta | Ashby (cresta) | Forward Deployed PM AI Agent (Remote $170-280K) |
| Pallet | Ashby (pallet) | Founding Agent PM (logistics AI! Perfect fit) |
| LangChain | Ashby (langchain) | PM LangSmith (NYC) |

**Tier 2 — Strong Signal:**

| Company | ATS | Notes |
|---------|-----|-------|
| Scale AI | Ashby (scaleai) | AI PM + Gen AI Platform PM |
| Intercom | Greenhouse (intercom) | Forward Deployed PM |
| Cloudflare | Greenhouse (cloudflare) | AI Agents Platform PM (Austin hybrid!) |
| Zapier | Greenhouse (zapier) | Sr PM AI Capabilities |
| FleetWorks | Ashby (fleetworks) | Sr PM (logistics AI, SF) |
| webAI | Ashby (webai) | 3 PM roles in Austin! |
| Samsara | Greenhouse (samsara) | Principal PM Agent Platform |
| Block | Greenhouse (block) | PM Automation (SF) |
| Fireworks AI | Ashby (fireworksai) | Forward Deployed PM |
| Replit | Custom | Sr PM (AI dev tools) |

**Tier 3 — Logistics / Vertical AI (Industry Fit):**

| Company | ATS | Notes |
|---------|-----|-------|
| GoMotive | Greenhouse (gomotive) | AI Ops PM (Remote, scored 7) |
| Tribe AI | Lever (tribe-ai) | Forward Deployed PM Lead |
| Liberate | Ashby (liberate) | AI PM (insurance AI agents) |
| EliseAI | Ashby (eliseai) | Founding Sr PM Healthcare |
| Standard Bots | Ashby (standardbots) | PM (robotics, NYC) |
| Handoff | Lever (handoff) | PM (construction AI, Austin!) |
| Adaptive Security | Ashby (adaptivesecurity) | PM (cybersecurity AI, NYC) |

### Round 6: Probe Unresolved + ATS Migration Check

Skip if last AI PM sprint was <14 days ago. Check:
- Companies from Tier 2/3 watchlist that are on custom ATS (Replit, etc.)
- Any AI companies from previous sprints with unresolved ATS

## Database Insertion

Same mechanics as existing S&O prompts with one key difference:

- **All jobs from this prompt get `search_track = 'pm_agent_builder'`**
- `source = 'discovery_sprint'` (same CHECK constraint)
- `location_bucket` assigned per location rules

Everything else identical: URL normalization, verification, company insertion, discovery_candidates for unsupported ATS.

## Scoring Guidance

The resume match prompt already handles scoring. But this prompt should flag roles in the report that match the "scrappy builder" narrative:
- Founding PM / first PM hire
- "0-to-1" in role description
- Company explicitly building AI agents (not just using AI)
- Logistics/supply-chain/transportation domain overlap
- Values operator/consulting background over PM pedigree
- Early-stage (Series A-C, <200 employees)

## Report Template

Same structure as S&O sprints, written to `reports/discovery_sprint_{date}_ai_pm.md`:
1. Sprint Summary
2. Highlight Roles (top 10-15 with the "builder" narrative angle)
3. New Companies Added
4. Discovery Candidates
5. AI PM Market Observations (new section: trends, emerging companies, ATS patterns)
6. Recommendations

## Post-Sprint

1. Update `reports/discovery_focus_areas_ai_pm.md` (separate from S&O focus areas)
2. Run enrichment: `py -m scripts.backfill_descriptions`

## Non-Goals

- This prompt does NOT replace or modify the existing S&O discovery prompts
- This prompt does NOT change the pipeline code, filters, or scoring
- This prompt does NOT modify the `search_track` definitions in `filters.py`

## Implementation

Single deliverable: `prompts/discovery_sprint_ai_pm.md`

Uses the same codebase read-only constraint, same DB insertion patterns, same anti-hallucination URL rules as existing prompts.
