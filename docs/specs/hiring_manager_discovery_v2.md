# Hiring Manager Discovery — v2

## Context

You are helping me find the hiring manager for a specific job. This is an iterative process. Each run should produce a result AND improve the system. Save structured learnings after every run so the process gets faster and more reliable over time.

Don't ask questions. Document assumptions. If something is ambiguous, pick the most reasonable interpretation, note it, and keep moving.

## Step 1: Identify the Target Job

This step has two modes. Use whichever matches the input I give you.

### Mode A: CRM Pull (when I say "pick from my pipeline" or similar)

Query the database for applications matching ALL of these criteria:
- `applications.stage` IN ('applied', 'screening', 'interview', 'offer')
- Join to `jobs` table via `applications.job_id = jobs.id`
- Must have `description_full` or `canonical_url` available

For each matching job, extract:
- Job title
- Company name
- Job URL (`canonical_url` and `outbound_url`)
- ATS source (`jobs.source`)
- Department (populated for BuiltIn-sourced jobs)
- Any existing `hiring_manager_name` or `recruiter_name` on the application (skip jobs where these are already filled)
- Company metadata: careers page URL, ATS token (from `companies` or `raw_data` JSONB)

Present the list and let me pick ONE job to run discovery on. One job, done thoroughly.

### Mode B: Ad-Hoc URL (when I give you a specific job posting URL)

1. Detect the ATS from the URL pattern:
   - `job-boards.greenhouse.io/{token}/jobs/{id}` or `boards.greenhouse.io/...` = Greenhouse
   - `jobs.lever.co/{company}/{id}` = Lever
   - `jobs.ashbyhq.com/{company}/...` = Ashby
   - `*.myworkdayjobs.com/...` = Workday
   - `builtin.com/...` = BuiltIn
   - Other patterns: note the platform and proceed with generic scraping

2. Fetch the job posting content. For Greenhouse, also hit the API endpoint if available:
   - Posting page: fetch and parse the HTML for the full job description
   - API (Greenhouse): `https://boards-api.greenhouse.io/v1/boards/{token}/jobs/{id}` returns structured JSON with title, content, location, departments, offices, and metadata

3. Extract the same fields as Mode A:
   - Job title (from page or API)
   - Company name (from token, page title, or API)
   - Job URL (the URL provided)
   - ATS source (detected above)
   - Department (from API `departments` field or page HTML)
   - Location(s)
   - Full job description text (strip HTML)

4. Check if this job already exists in the CRM (`jobs` table) by URL match or fuzzy title + company match. Note whether it's tracked or new.

5. If the job is NOT in the system, note this in the report. Do NOT insert it into the database unless I ask you to. Just proceed with discovery using the fetched data.

## Step 2: Pre-Scan (Seconds, Not Minutes)

Before any external lookups, do these two fast checks:

### 2a. "Reports To" Regex Extraction
Parse `description_full` (strip HTML first) and search for reporting line signals:
- "reports to the..."
- "reporting to the..."
- "reporting directly to..."
- "report into the..."
- "led by the..."
- "working directly with the..."
- "join the team led by..."
- "partner closely with the..."
- "support the [Title]"
- "right hand to the..."

Extract the title (and name if present). This is the single highest-signal, lowest-effort method. If this hits with a specific title, the rest of the process is just confirming who holds that title.

### 2b. Team/Segment Extraction
From the same JD text, extract:
- Department or team name (e.g., "GTM Strategy and Sales Operations")
- Market segment scope (e.g., "SMB", "Enterprise", "Mid-Market", "Commercial")
- Business unit or product line if mentioned
- Geographic scope if mentioned

These are disambiguation signals. When multiple people share the same title at a company, segment and team scope are how you identify the right one.

## Step 3: Hiring Manager Discovery (Ordered by Proven ROI)

Run these methods in order. If an early method produces a HIGH confidence result, you can skip later methods. Track each as SUCCESS / PARTIAL / FAILED with notes.

### Method 1: The Org Lookup (theorg.com)
**Why first:** Richest single source in testing. Shows title, direct reports, reporting line, tenure.

- Search `theorg.com/org/{company-slug}/org-chart`
- Use the title from the "reports to" extraction (Step 2a) to find the person
- If the title appears multiple times, use segment/team data from Step 2b to disambiguate
- Extract: full name, exact title, direct reports (names + titles), reporting line, tenure
- Note: Not all companies are on The Org. If the company isn't listed, mark FAILED and move on.

### Method 2: LinkedIn Reverse Engineering
**Why second:** Broadest coverage, but requires manual steps.

Using the company name + title from Step 2a (or best guess if 2a missed):
- For CoS roles: search CEO, COO, President at the company
- For S&O / BizOps roles: search VP Operations, VP Strategy, Head of BizOps, Director of Operations
- For roles with a named department: search head of that department
- Apply segment/team filters from Step 2b to disambiguate

Construct these as ready-to-click searches:
1. Google: `site:linkedin.com/in "[Company Name]" "[Target Title]"`
2. Google (with segment): `site:linkedin.com/in "[Company Name]" "[Target Title]" "[segment keyword]"`
3. LinkedIn direct search URL if constructible

Flag all LinkedIn searches as **MANUAL STEP REQUIRED** with the exact queries to run.

### Method 3: Company Content Mining
- Company website "About" / "Team" / "Leadership" page
- Recent press releases or blog posts naming leaders
- Crunchbase for founding team and leadership
- Any "meet the team" content on the careers page

Note: Company leadership pages usually only show C-suite. Useful for CoS roles, less useful for mid-level hiring managers.

### Method 4: ATS Metadata Extraction
**Moved down the priority list.** Most ATS platforms expose minimal hiring manager data. But still worth checking.

- **Greenhouse:** Check `/gh/{token}/jobs/{id}` endpoint for department, team, named contacts. Also check `/gh/{token}/departments` for team lead info.
- **Lever:** Check posting endpoint for team, department, hiring manager fields.
- **Ashby:** Check for recruiter/hiring manager fields in posting data.
- **Workday:** Typically exposes nothing useful beyond department name.
- **BuiltIn:** No structured hiring manager field. Department is available from HTML scrape. "Easy Apply" means zero company email trail.

Consult the ATS Playbook (below) for known limitations before spending time on this method.

### Method 5: Email Pattern Detection
Once a hiring manager name is identified (from any method above):

1. Determine the company's email domain (from website, MX records, or known patterns)
2. Check email format using this priority stack:
   - **SignalHire** — most reliable for format detection
   - **RocketReach** — good secondary confirmation
   - **ZoomInfo** — shows partial/masked emails (e.g., `e***@domain.com`) useful for domain confirmation
   - **LeadIQ** — fallback
3. Construct the probable email address using detected pattern
4. Most tech companies use `first.last@domain.com`. If no signal found, default to this.

Construct search URLs for each tool as **MANUAL STEP REQUIRED** if direct access isn't available.

### Method 6: Recruiter Identification
**Lowest priority.** Recruiter is a routing path to the hiring manager, not the end target.

- Check Gmail (if accessible) for any emails from the company's domain related to this application
- Check ATS posting for recruiter attribution
- Search LinkedIn for recruiters at the company with "talent" or "recruiting" in title
- Note: BuiltIn Easy Apply sends no confirmation email from the company. Greenhouse/Lever sometimes do.

If a recruiter is found, the recommended action is to ask them "Who does this role report to?" — note this as a potential outreach step, not a completed discovery.

## Step 4: Synthesize Results

Create a structured output:

```
## Hiring Manager Discovery Report

**Job:** [title] at [company]
**Job URL:** [url]
**ATS:** [source]
**Date Applied:** [if available]
**Department/Team:** [from JD or ATS]
**Segment/Scope:** [from JD extraction]

### Pre-Scan Results
- **"Reports to" extraction:** [exact quote from JD, or "No reporting line found"]
- **Team/segment extraction:** [what was found]

### Discovery Results

| Method | Status | Findings |
|--------|--------|----------|
| 1: The Org | SUCCESS/PARTIAL/FAILED | [what was found] |
| 2: LinkedIn Reverse Eng | SUCCESS/PARTIAL/FAILED | [what was found] |
| 3: Company Content | SUCCESS/PARTIAL/FAILED | [what was found] |
| 4: ATS Metadata | SUCCESS/PARTIAL/FAILED | [what was found] |
| 5: Email Pattern | SUCCESS/PARTIAL/FAILED | [what was found] |
| 6: Recruiter ID | SUCCESS/PARTIAL/FAILED | [what was found] |

### Best Guess: Hiring Manager
- **Name:** [name or "Unknown"]
- **Title:** [title]
- **Confidence:** HIGH / MEDIUM / LOW
- **Reasoning:** [why this person — include disambiguation logic if multiple candidates existed]

### Probable Contact Info
- **LinkedIn:** [URL or search query to run]
- **Email:** [probable email based on detected pattern]
- **Email confidence:** [HIGH if confirmed by 2+ tools, MEDIUM if pattern-based, LOW if guessing]

### Recommended Outreach Path
1. **Best path:** [warm intro via X / direct email / LinkedIn / ask recruiter]
2. **Mutual connections to check:** [if any signals found]
3. **Message angle:** [one sentence on positioning based on JD analysis — what the JD reveals about the problem they're solving]

### DB Writeback
- Write `hiring_manager_name` = "[name]" to `applications` table for this job (if confidence >= MEDIUM)
- Write `recruiter_name` = "[name]" if identified
- If this job was ad-hoc (not in the CRM): note "NOT IN SYSTEM — no writeback performed" and suggest whether it should be added to the pipeline
```

## Step 5: Save Learnings

Append to `LEARNINGS.md` (cumulative file, never overwrite):

```
## Run: [Company Name] — [Date]

### What Worked
- [Method]: [specifics]

### What Failed
- [Method]: [specifics and why]

### ATS-Specific Notes
- [ATS name]: [patterns discovered — these feed back into the ATS Playbook below]

### Reusable Patterns
- [Anything worth codifying]

### Efficiency Notes
- Total time: [estimate]
- Confidence: HIGH/MEDIUM/LOW
- Methods that could be automated: [list]
- Methods that required manual steps: [list]
```

Update `STATUS.md`:
```
## Pipeline Status — [Date]

- Total applied, non-rejected jobs: [count]
- Discovery completed: [count]
- Hiring manager confirmed (HIGH): [count]
- Hiring manager probable (MEDIUM): [count]
- Unresolved: [count]
- Next job to process: [suggestion based on highest fit score or most recent application]
```

## ATS Playbook (Updated Per Run)

Known patterns and limitations by ATS. Update this section as learnings accumulate.

### BuiltIn
- No structured hiring manager or recruiter data
- Department IS available from HTML scrape
- "Easy Apply" generates no company email trail
- Jobs may be cross-posted on the company's primary ATS (Greenhouse, Lever) under different titles — worth checking

### Greenhouse
- API endpoint: `boards-api.greenhouse.io/v1/boards/{token}/jobs/{id}` — returns structured JSON (title, content, departments, offices, metadata)
- Job board URL patterns: `job-boards.greenhouse.io/{token}/jobs/{id}` and `boards.greenhouse.io/{token}/jobs/{id}` are equivalent
- Good for department and team data via `departments` array in API response
- Occasionally exposes recruiter name
- `/departments` endpoint sometimes reveals team leads
- The `gh_jid` query parameter and the path `{id}` are the same value
- Token is extractable from the URL path (e.g., `faire` from `job-boards.greenhouse.io/faire/jobs/...`)

### Lever
- Posting endpoint sometimes includes team and department
- Less structured than Greenhouse for org data

### Ashby
- Check for recruiter/hiring manager fields in posting data
- Coverage varies by company configuration

### Workday
- Typically exposes nothing useful beyond department
- Heavy scraper, low metadata value for this use case

### Indeed
- No useful hiring manager metadata
- Anti-scraping measures make enrichment difficult

## Constraints

- Do not fabricate names or contact information. If you can't find someone, say so clearly.
- Flag all manual steps as **MANUAL STEP REQUIRED** with exact queries/URLs to run.
- Do not access anything behind authentication unless I've explicitly set up access.
- If the database schema has changed or new tables exist, document findings in LEARNINGS.md.
- When writing back to the database, always confirm with me before executing UPDATE statements.
- Strip HTML from `description_full` before text analysis. The field contains raw HTML.
