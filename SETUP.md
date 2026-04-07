# Setup Guide

This guide walks you through setting up your own instance of the Job Search Agent. Follow the steps in order.

**Platform note:** Developed and tested on Windows. Most things work cross-platform, but Chrome CDP paths in `src/utils/chrome_cdp.py` use Windows-specific `%LOCALAPPDATA%` paths -- adjust for Mac/Linux.

---

## What This Tool Does

A job search funnel that discovers thousands of jobs, scores them against your resume, and surfaces the best matches.

```
  Job Boards (Greenhouse, Lever, Ashby, Workable, etc.)
                        |
                   [ DISCOVERY ]
                   Scrape career pages for tracked companies.
                   Each company has an ATS type + board slug in the DB.
                   Output: raw_jobs table
                        |
                   [ DEDUP + NORMALIZE ]
                   Merge cross-source duplicates (same job posted on
                   multiple boards). Normalize titles, salaries, locations.
                   Assign location_bucket (sf_ny, austin, remote, seattle).
                   Output: jobs table (canonical jobs)
                        |
                   [ TITLE FILTER ]
                   Two-pass keyword filter on job titles:
                     Pass 1: Exclude bad functions (engineer, sales, nurse...)
                     Pass 2: Require good keywords (strategy, operations, PM...)
                   ~97% of jobs filtered out here.
                   Output: passes_title_filter = true/false on each job
                        |
                   [ TRIAGE ] — Claude Opus
                   Semantic PASS/FAIL using title + company only.
                   Catches things keywords miss: wrong seniority at
                   specific companies, ambiguous titles, edge cases.
                   Output: resume_fit_score (7=PASS, 1=FAIL), triage_verdict
                        |
                   [ JD GRADING ] — DeepSeek V3.2
                   For PASS jobs with a job description:
                   Extract every requirement from the JD, then grade
                   each one (strong_match / match / partial / gap).
                   Compute a coverage score (0-100%).
                   Output: requirement_matches table, coverage score
                        |
                   [ JUDGE REVIEW ] — Kimi K2.5
                   Blind second opinion on high-coverage jobs.
                   Doesn't see existing grades. Acts as a skeptical
                   senior recruiter. Verdict: strong_fit / good_fit /
                   marginal / poor_fit.
                   Output: judge_reviews table
                        |
                   [ DASHBOARD ]
                   Browse results, sort by coverage/judge verdict,
                   read JD breakdowns, track applications.
                        |
                   [ AUTO-APPLY ] (optional)
                   Automated form filling via Chrome CDP.
                   Pattern matching for boilerplate fields,
                   LLM for complex questions, human review before submit.
                   Output: applications table, CRM pipeline
```

### Key Concepts

- **Companies** are the anchor. You track companies (with their ATS type and career page slug), and the pipeline discovers all their open jobs. Adding a new company = adding one row to the `companies` table.
- **Three independent scoring models** prevent any single model's blind spots from dominating. Triage is fast (filters obvious mismatches cheaply). The grader is thorough (extracts every JD requirement). The judge is skeptical (independent holistic view).
- **Coverage score** is the core metric: "what % of this job's requirements does the candidate meet?" 85% + `strong_fit` judge = worth applying. 50% = probably not.
- **Everything is resumable.** Each stage writes to the DB independently. If grading crashes halfway, restart it -- it skips already-graded jobs.
- **Filters are in the database**, not hardcoded. The `source_parameters` table holds all keyword lists. Change them via `seed_source_parameters.py` -- no code changes needed.

---

## Prerequisites

Before starting, make sure you have:

- **Python 3.11+**
- **Node.js 18+**
- **A Supabase account** -- free tier works fine ([supabase.com](https://supabase.com))
- **API keys** (get these as you go through setup):
  | Service | Used for | Required? |
  |---------|----------|-----------|
  | [Anthropic](https://console.anthropic.com) | Scripts that call the Anthropic API directly | Optional (triage uses Claude Code CLI instead) |
  | [Claude Code CLI](https://docs.anthropic.com/en/docs/claude-code) | Triage + auto-apply (requires Claude Max subscription) | Yes, for triage |
  | [OpenRouter](https://openrouter.ai) | JD grading via DeepSeek V3.2 | Yes, for grading |
  | [NVIDIA NIM](https://build.nvidia.com) | Judge review via Kimi K2.5 | Yes, for judging |
  | [Resend](https://resend.com) | Email notifications | Optional |

---

## Step 1: Clone and Install Dependencies

```bash
git clone https://github.com/YOUR_USERNAME/job-search-agent.git
cd job-search-agent

# Python
pip install -r requirements.txt
playwright install  # needed for anti-bot enrichment + auto-apply

# Dashboard
cd dashboard && npm install && cd ..

# Claude Code CLI (needed for triage + auto-apply)
# Requires a Claude Max subscription for triage to work.
npm install -g @anthropic-ai/claude-code
claude auth login
```

---

## Step 2: Supabase Setup

### Create a project

1. Go to [supabase.com/dashboard](https://supabase.com/dashboard) and create a new project
2. Note these credentials (you'll need them in Step 3):
   - **Project URL**: Settings > API > Project URL
   - **Service Key**: Settings > API > `service_role` key (this is the secret one, not the anon key)
   - **Anon Key**: Settings > API > `anon` key (public, used by the dashboard)
   - **Access Token**: [supabase.com/dashboard/account/tokens](https://supabase.com/dashboard/account/tokens) -- generate a personal access token (used for running migrations)

### Create the schema

Go to your Supabase project's **SQL Editor** and paste the contents of `data/schema.sql`. Execute it.

This creates all tables, indexes, views, and triggers. The file is large (~500 lines) -- if the SQL Editor times out, split it into chunks: tables first, then indexes, then views/triggers.

### Import seed data

**Companies** (pre-mapped companies with ATS info):
- Go to **Table Editor** > `companies` > **Import data** > upload `data/companies.csv`
  - If FK columns like `canonical_company_id` cause import errors, set those to NULL
- Alternative: use `psql` or the Supabase CLI for command-line import

The included companies were curated for strategy/ops roles, but the ATS mappings (Greenhouse slugs, Lever board URLs, Ashby tokens, etc.) are universal. They work as a starting point for any job function -- the title filters (Step 5) control what roles you actually see.

**Source parameters** (filter config) -- do this *after* Step 5 (customization), since you'll want your own filters first.

---

## Step 3: Environment Variables

```bash
cp .env.example .env
cp dashboard/.env.local.example dashboard/.env.local
```

### `.env` (Python pipeline)

| Variable | Where to get it | Used for |
|----------|----------------|----------|
| `SUPABASE_URL` | Step 2 | Everything |
| `SUPABASE_SERVICE_KEY` | Step 2 | Everything |
| `SUPABASE_ACCESS_TOKEN` | Step 2 | Running migrations |
| `ANTHROPIC_API_KEY` | [console.anthropic.com](https://console.anthropic.com) | Scripts that call the Anthropic API directly |
| `OPENROUTER_API_KEY` | [openrouter.ai](https://openrouter.ai) | JD grading (DeepSeek V3.2 via OpenRouter) |
| `KIMI_API_KEY` | [build.nvidia.com](https://build.nvidia.com) -- search "Kimi K2.5", get a key from the NVIDIA NIM playground | Judge review (Kimi K2.5) |
| `KIMI_BASE_URL` | Default: `https://integrate.api.nvidia.com/v1` | Kimi endpoint (change if using Moonshot directly: `https://api.moonshot.cn/v1`) |
| `KIMI_MODEL` | Default: `moonshotai/kimi-k2.5` | Kimi model identifier |
| `RESEND_API_KEY` | [resend.com](https://resend.com) | Email notifications (optional) |
| `RESEND_FROM` | Your verified Resend domain | Sender address for emails (optional) |
| `DASHBOARD_URL` | Your Vercel deployment or `http://localhost:3000` | API-based enrichment |

### `dashboard/.env.local` (Next.js dashboard)

| Variable | Value |
|----------|-------|
| `NEXT_PUBLIC_SUPABASE_URL` | Same as `SUPABASE_URL` above |
| `NEXT_PUBLIC_SUPABASE_ANON_KEY` | Your anon key from Step 2 |

The example file also has `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `NEXTAUTH_URL` -- these are only needed for Gmail sync (CRM email tracking). The `LLM_*` variables are deprecated and can be left blank.

---

## Step 4: Dashboard Setup

```bash
cd dashboard
npm install       # if not already done in Step 1
npm run dev       # local development server at http://localhost:3000
```

To deploy to Vercel:
1. Push your repo to GitHub
2. Import the project in [Vercel](https://vercel.com) -- set the root directory to `dashboard/`
3. Add `NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_ANON_KEY` as environment variables
4. Deploy

---

## Step 5: Customize for Your Profile

**This is the most important step.** The pipeline is built around a specific candidate profile. You need to replace it with yours. There are seven files to update:

### 5a. Title Filters and Discovery Keywords

**File:** `scripts/seed_source_parameters.py`

Edit the `SEED_DATA` section. Key categories:

- **`title_exclude_substrings`**: Keywords that disqualify a job title (e.g., "engineer", "sales"). Remove any that match your target roles.
- **`title_include_primary`**: Keywords a title MUST contain (e.g., "strategy", "operations"). Replace with your role keywords.
- **`title_context_excludes`**: Combo rules (e.g., "operations" + "retail" = exclude). Adjust for your domain.
- **`so_track_keywords` / `pm_track_keywords`**: Search terms used during discovery. Replace with keywords for your target roles.

After editing, seed the database:
```bash
python scripts/seed_source_parameters.py
```

### 5b. Your Resume

**File:** `career profile.md` (project root)

Replace this with your own resume/career summary. The JD grading step reads this file at runtime -- if you skip this, jobs will be scored against someone else's profile.

### 5c. Candidate Preferences

**File:** `prompts/candidate_preferences.md`

Replace with your work style preferences, compensation expectations, and location constraints. Also read by the grading prompt at runtime.

### 5d. Triage Prompts (two places)

There are **two separate triage prompts** that must both be updated:

1. **`prompts/resume_triage.md`** -- Used when running triage via the Claude Code CLI (recommended). Update the **Candidate Profile** section (experience, target roles, seniority, comp floor) and the **Triage Rules**. Leave the execution instructions as-is.

2. **`scripts/triage_and_grade.py`** -- Contains its own inline prompt (`TRIAGE_SYSTEM` variable, around line 51). If you use the wrapper script instead of the CLI approach, update the candidate profile and FAIL rules here too. The two prompts are NOT synced.

### 5e. JD Grading Prompt

**File:** `prompts/jd_requirement_match.md`

Update the industry fit rules and requirement grading criteria. The candidate profile itself is loaded from `career profile.md` (5b), so you don't need to duplicate it here.

### 5f. Answer Profile (for auto-apply)

**File:** `src/apply/answer_profile.py`

If using auto-apply, update personal details: name, email, phone, address, work history, education, etc.

### 5g. Job Profile

**File:** `scripts/seed_job_profile.py`

Edit the `PROFILE` dict with your target roles, location preferences, background summary, and exclusion criteria. Then seed it:
```bash
python scripts/seed_job_profile.py
```

---

## Step 6: Run the Pipeline

### Discovery

```bash
python src/main.py
```

Scrapes career pages for all companies in your DB. First run takes **20-40 minutes** for ~4,000 companies. The pipeline has a 20-minute timeout with graceful degradation -- if it hits the limit, it saves progress and you can run it again. Subsequent runs are faster since they skip unchanged jobs.

### Triage

Classifies each job as PASS or FAIL using semantic reasoning on title + company.

**Recommended** -- via Claude Code CLI (requires Claude Max subscription):
```bash
claude --model opus "Read prompts/resume_triage.md and execute every instruction in it."
```

**Alternative** -- wrapper script (simpler, single-threaded):
```bash
python scripts/triage_and_grade.py --triage-only
```

### JD Grading

Extracts requirements from job descriptions and grades each one:
```bash
python scripts/deepseek_parallel_extract_grade.py --limit 500 --concurrency 5
```

### Judge Review

Blind second opinion on high-coverage jobs:
```bash
python scripts/kimi_judge.py --unscored --concurrency 1
```

---

## Step 7: Chrome CDP (for Auto-Apply)

The auto-apply system uses a dedicated Chrome profile for browser automation via the Chrome DevTools Protocol.

1. **Create the Chrome profile:**
   ```bash
   python -c "from src.utils.chrome_cdp import ensure_chrome_cdp; ensure_chrome_cdp()"
   ```
2. **Log into job portals** (LinkedIn, etc.) in this Chrome profile
3. **Customize the workflow** in `.claude/skills/auto-apply-orchestrator/SKILL.md`
4. **Run** via Claude Code -- the auto-apply orchestrator runs as a Claude Code skill

This step is optional. The scoring pipeline works without it.

---

## Project Structure

```
src/
  main.py              # Pipeline entry point (discovery)
  config.py            # All env vars and constants
  storage/             # Supabase client
  discovery/           # Job board scrapers (Greenhouse, Lever, Ashby, etc.)
  processing/          # Filters, dedup, data cleanup
  enrichment/          # JD fetching, anti-bot enrichment
  apply/               # Auto-apply system (answer profile, form fill)
  utils/               # Chrome CDP, logging, URL normalization

scripts/
  triage_and_grade.py                   # Triage wrapper
  deepseek_parallel_extract_grade.py    # JD requirement grading
  kimi_judge.py                         # Blind judge review
  seed_source_parameters.py             # Filter config seeder
  seed_job_profile.py                   # Target role criteria seeder

prompts/
  resume_triage.md          # Triage prompt (Claude Code CLI)
  jd_requirement_match.md   # JD grading prompt
  candidate_preferences.md  # Work style preferences

career profile.md           # Your resume (read by grading prompt)

dashboard/                  # Next.js dashboard (Vercel-deployable)

data/
  schema.sql                # Full DB schema
  companies.csv             # Pre-mapped companies with ATS info
  source_parameters.csv     # Default filter config (reference -- use seed script)
```

---

## Troubleshooting

- **Pipeline times out:** The 20-minute limit is intentional. Run it again -- it picks up where it left off.
- **Rate limits from ATS providers:** The pipeline logs warnings. Wait a few minutes and retry, or reduce concurrency.
- **SQL Editor times out on schema.sql:** Split the file into smaller chunks (tables, then indexes, then views/triggers).
- **Supabase import errors on companies.csv:** FK columns like `canonical_company_id` can cause issues -- set those to NULL during import.
- **Triage not working:** Make sure you have the Claude Code CLI installed and authenticated (`claude auth login`). Triage uses the CLI, not the API key.

---

## Further Reading

- `CLAUDE.md` -- full development guide with architecture details, debugging tips, and database schema reference
- `docs/specs/` -- design specs for individual features
- `docs/jd_requirement_match_handoff.md` -- deep dive on the JD grading system
