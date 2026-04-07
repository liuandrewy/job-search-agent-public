<!-- CUSTOMIZE: Replace the example career details in the scoring rubric and calibration examples below with your own -->

> **DEPRECATED — Legacy Deep Scoring Prompt**
> This prompt is no longer used in the active pipeline. The current scoring system
> uses title-only triage (see `prompts/resume_triage.md`) followed by JD requirement
> matching (see `prompts/jd_requirement_match.md`) and blind judge review.
> This file is preserved for reference only.

# Resume-to-Job Matching

> **CODEBASE IS READ-ONLY.** Do NOT create, edit, or delete any source code files. The only files you may write are: `tmp_scoring_progress.json` (progress tracking), `tmp_jobs_for_matching.json` (job data), `tmp_scoring_checkpoint.json` (checkpoint), and `tmp_scoring_batch_*.json` (per-agent job chunks). If you encounter a bug, note it in the summary and move on.

> **WINDOWS UTF-8 ENCODING.** Job descriptions contain Unicode characters (em dashes, smart quotes, non-breaking hyphens, etc.) that break Python's default `cp1252` encoding on Windows. **All `open()` calls must use `encoding='utf-8'`** and any script that prints to stdout should start with `sys.stdout.reconfigure(encoding='utf-8')`. All code snippets in this file already include these fixes — do not remove them.

> **AUTONOMOUS EXECUTION.** Process ALL jobs from start to finish without pausing to ask the user for confirmation. Do not stop between batches. Do not ask "should I continue?", "ready for the next batch?", or any variation. After writing back one batch, immediately start the next. **Quality is mandatory** — every job must receive substantive reasoning in each section (VERDICT, WHY, CONCERNS, PREFERENCES, POSITIONING). If you find yourself writing generic placeholders like "See fit dimensions" or single-sentence sections, STOP and re-read the scoring rubric before continuing. The ONLY reasons to stop are: (1) unrecoverable error, (2) rate limit / credit limit, or (3) all jobs are scored.

> **PARALLEL EXECUTION.** In Step 3, if there are **more than 10 jobs** to score, split them into chunks and launch parallel Task sub-agents. If there are **10 or fewer jobs**, score them directly on the main agent (no sub-agents needed). Each sub-agent works independently on its chunk and writes results directly to the database. As each sub-agent completes, immediately collect its summary and update progress — do NOT wait for all agents to finish before processing results.

Compare jobs in the database against my resume and candidate preferences, then score each one for fit.

## Scoring Mode

Set ONE of these before starting:
- **New only** (default): Only score jobs where `resume_fit_score` IS NULL
- **Rescore all**: Rescore every job, including previously scored ones

The user will tell you which mode to use. If not specified, default to **New only**.

## Step 0: Read Feedback Preferences

Before scoring, check if the user has accumulated feedback preferences. Run:

```python
import sys, os
sys.path.insert(0, os.getcwd())
from src.storage.supabase_client import SupabaseClient

db = SupabaseClient()
profile = db.client.table('job_profile').select('feedback_preferences').eq('user_id', 'default').single().execute()
prefs = profile.data.get('feedback_preferences') if profile.data else None
if prefs:
    print("Feedback preferences found:")
    print(prefs)
else:
    print("No feedback preferences yet.")
```

If preferences exist, incorporate them into your scoring. These are user-validated adjustments from past match reviews. They should influence dimension scores and reasoning.

## Step 1: Read Candidate Inputs

Read **both** of these files before proceeding:

1. **`career profile.md`** (project root) -- The candidate's resume. Internalize experience, skills, target roles, and career narrative.
2. **`prompts/candidate_preferences.md`** (prompts folder) -- The candidate's work style preferences, energy patterns, and constraints. This document describes what kinds of work sustain engagement vs. drain energy, structural preferences (autonomy, team size, hours), and hard constraints. Use this to evaluate the three preference dimensions (energy fit, autonomy fit, sustainability fit) described in Step 3.

**Both files are required.** If `prompts/candidate_preferences.md` is missing, note it in the summary and score only the four core resume dimensions (skip the three preference dimensions).

## Step 2: Pull Jobs from Database

Run this script to fetch jobs for scoring. In **New only** mode, it adds a filter for `resume_fit_score IS NULL`. In **Rescore all** mode, it fetches everything.

```python
import json, sys, os
sys.path.insert(0, os.getcwd())
from src.storage.supabase_client import SupabaseClient

SCORING_MODE = "new_only"  # Change to "rescore_all" if user requested rescore

db = SupabaseClient()
jobs = []
offset = 0
while True:
    query = (db.client.table('jobs')
        .select('id, title, company_name, location, location_bucket, search_track, description_full, description_snippet, source, is_remote, department, salary_text, posted_at')
        .eq('is_hidden', False)
        .not_.is_('location_bucket', 'null')
        .eq('passes_title_filter', True)
        .is_('duplicate_of', 'null'))

    if SCORING_MODE == "new_only":
        query = query.or_('resume_fit_score.is.null,flagged_for_rescore.eq.true')

    page = query.range(offset, offset + 999).execute()
    jobs.extend(page.data)
    if len(page.data) < 1000:
        break
    offset += 1000

print(f"Total eligible jobs (non-hidden, has location bucket, passes title filter): {len(jobs)}")

# Only score jobs with full descriptions (snippet-only produces unreliable scores)
has_desc = [j for j in jobs if j.get('description_full')]
snippet_only = [j for j in jobs if not j.get('description_full') and j.get('description_snippet')]
no_desc = [j for j in jobs if not j.get('description_full') and not j.get('description_snippet')]

print(f"Jobs with full description: {len(has_desc)} (will score)")
print(f"Jobs with snippet only: {len(snippet_only)} (skipped — enrich these first)")
print(f"Jobs missing all descriptions: {len(no_desc)} (skipped — enrich these first)")

# Deduplicate by title+company (keep first occurrence, prefer richer description)
seen = {}
unique = []
for j in sorted(has_desc, key=lambda x: (x.get('description_full') is None, x['id'])):
    key = (j['title'], j['company_name'])
    if key not in seen:
        seen[key] = True
        unique.append(j)
jobs = unique

with open('tmp_jobs_for_matching.json', 'w', encoding='utf-8') as f:
    json.dump(jobs, f, default=str, ensure_ascii=False, indent=2)
print(f"Scoring {len(jobs)} jobs after dedup")
```

## Step 2b: Initialize Progress Tracking

Run this immediately after Step 2 to set up progress tracking. The dashboard polls `tmp_scoring_progress.json` to show live scoring progress.

```python
import json, math
from datetime import datetime, timezone

PROGRESS_FILE = 'tmp_scoring_progress.json'

def write_progress(progress):
    progress['updated_at'] = datetime.now(timezone.utc).isoformat()
    with open(PROGRESS_FILE, 'w', encoding='utf-8') as f:
        json.dump(progress, f, indent=2)

BATCH_SIZE = 10
total_batches = math.ceil(len(jobs) / BATCH_SIZE)

progress = {
    'status': 'fetching_jobs',
    'started_at': datetime.now(timezone.utc).isoformat(),
    'total_jobs': len(jobs),
    'scored': 0,
    'errors': 0,
    'current_batch': 0,
    'total_batches': total_batches,
    'score_distribution': {'9-10': 0, '7-8': 0, '5-6': 0, '3-4': 0, '1-2': 0},
    'scoring_model': 'claude-sonnet'  # change to 'claude-opus' if running with Opus
}
write_progress(progress)

# Update status to scoring before starting
progress['status'] = 'scoring'
write_progress(progress)
```

Keep `write_progress` and `progress` available for use in Steps 3-5.

## Step 2c: Checkpoint & Resume

This step ensures scoring can survive interruptions (rate limits, credit limits, crashes). The **primary protection** is writing the checkpoint after every batch in Step 4. If your session is killed mid-run, the last completed batch's state is already on disk. The next session resumes from there automatically.

**Checkpoint file:** `tmp_scoring_checkpoint.json` (separate from the dashboard progress file)

**On start -- check for existing checkpoint:**

```python
import json, os
from datetime import datetime, timezone, timedelta

CHECKPOINT_FILE = 'tmp_scoring_checkpoint.json'

def write_checkpoint(cp):
    cp['updated_at'] = datetime.now(timezone.utc).isoformat()
    with open(CHECKPOINT_FILE, 'w', encoding='utf-8') as f:
        json.dump(cp, f, indent=2)

def load_checkpoint():
    if not os.path.exists(CHECKPOINT_FILE):
        return None
    with open(CHECKPOINT_FILE, 'r', encoding='utf-8') as f:
        return json.load(f)

checkpoint = load_checkpoint()
resumed = False

if checkpoint:
    cp_age = datetime.now(timezone.utc) - datetime.fromisoformat(checkpoint['started_at'])
    if checkpoint.get('scoring_mode') == SCORING_MODE and cp_age < timedelta(hours=24):
        # RESUME: filter jobs to only unscored ones
        scored_ids = set(checkpoint.get('job_ids_scored', []))
        jobs = [j for j in jobs if j['id'] not in scored_ids]
        progress['scored'] = len(scored_ids)
        progress['current_batch'] = checkpoint.get('current_batch_index', 0)
        progress['score_distribution'] = checkpoint.get('score_distribution', progress['score_distribution'])
        resumed = True
        print(f"RESUMED from checkpoint: {len(scored_ids)} already scored, {len(jobs)} remaining")
    else:
        os.remove(CHECKPOINT_FILE)
        print("Stale or mismatched checkpoint deleted, starting fresh")

if not resumed:
    # Create fresh checkpoint with all job IDs
    checkpoint = {
        'scoring_mode': SCORING_MODE,
        'started_at': datetime.now(timezone.utc).isoformat(),
        'job_ids_to_score': [j['id'] for j in jobs],
        'job_ids_scored': [],
        'current_batch_index': 0,
        'total_batches': total_batches,
        'score_distribution': {'9-10': 0, '7-8': 0, '5-6': 0, '3-4': 0, '1-2': 0}
    }
    write_checkpoint(checkpoint)
    print(f"Fresh checkpoint created: {len(jobs)} jobs to score")
```

Keep `write_checkpoint`, `checkpoint`, and `CHECKPOINT_FILE` available for use in Steps 3-5.

**This step is mandatory. Do not proceed to scoring without a checkpoint file in place.**

## Step 3: Score Jobs

**IMPORTANT: YOU are the scorer. Do NOT write a Python script to score jobs.
Read each job's title, company, and description yourself, then use your
semantic understanding of the candidate's background and preferences to evaluate fit. The
scoring must come from your reasoning about the match, not from keyword
matching or rule-based code.**

### Small batch (≤10 jobs): Score on main agent

If there are **10 or fewer jobs** to score, skip Steps 3a and 3b entirely. Instead, score all jobs directly on the main agent using the scoring rubric and DB write instructions below (starting from "Step 2: Score Each Job" in the sub-agent prompt). Use `tmp_jobs_for_matching.json` as your job file and process all jobs in batches of 5 as described in the scoring cycle.

### Large batch (>10 jobs): Parallel Sub-Agents

If there are **more than 10 jobs**, split them into chunks and launch parallel sub-agents as described in Steps 3a and 3b below.

### Step 3a: Split Jobs into Chunks

Split the jobs list into chunks for parallel processing. Each agent handles **at most 10 jobs** (2 scoring cycles). Let the math determine agent count — more agents is fine. Write each chunk to a separate file:

```python
import json, math

JOBS_PER_AGENT = 10  # Keep small to prevent context exhaustion and quality degradation
num_agents = max(1, math.ceil(len(jobs) / JOBS_PER_AGENT))

chunks = []
for i in range(num_agents):
    start = i * JOBS_PER_AGENT
    end = start + JOBS_PER_AGENT
    chunk = jobs[start:end]
    chunk_file = f'tmp_scoring_batch_{i}.json'
    with open(chunk_file, 'w', encoding='utf-8') as f:
        json.dump(chunk, f, default=str, ensure_ascii=False, indent=2)
    chunks.append({'index': i, 'file': chunk_file, 'count': len(chunk)})
    print(f"Chunk {i}: {len(chunk)} jobs -> {chunk_file}")

print(f"\nTotal: {len(jobs)} jobs split across {num_agents} agents")
```

### Step 3b: Launch Parallel Sub-Agents

Launch ALL sub-agents simultaneously using the Task tool. Each sub-agent receives:
1. Its chunk file path
2. The full scoring rubric (inlined below)
3. Instructions to read the resume and preferences files
4. Instructions to write results directly to the database

**Use a single message with multiple Task tool calls to launch all agents in parallel.** Do NOT launch them one at a time. Do NOT wait for one to finish before launching the next.

For each chunk, launch a Task sub-agent with `subagent_type="general-purpose"` and the following prompt template (fill in `{CHUNK_INDEX}` and `{CHUNK_FILE}`):

~~~
You are a resume-match scoring agent. Score jobs against the candidate's resume and preferences, then write results to the database.

**AUTONOMOUS EXECUTION:** Score ALL jobs in your chunk. Maintain quality — every job MUST have substantive reasoning (VERDICT, WHY, CONCERNS, PREFERENCES, POSITIONING each with real content, not placeholders). Speed is secondary to quality. Do not ask for confirmation between batches.

**WINDOWS UTF-8:** All open() calls must use encoding='utf-8'. Start scripts with sys.stdout.reconfigure(encoding='utf-8').

## Your Assignment

You are agent {CHUNK_INDEX}. Your jobs are in `{CHUNK_FILE}`.

## Step 1: Read Inputs

Read ALL of these inputs:
1. `career profile.md` (project root) — the candidate's resume
2. `prompts/candidate_preferences.md` — work style preferences

Also run this to check for feedback preferences:
```python
import sys, os
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, os.getcwd())
from src.storage.supabase_client import SupabaseClient
db = SupabaseClient()
profile = db.client.table('job_profile').select('feedback_preferences').eq('user_id', 'default').single().execute()
prefs = profile.data.get('feedback_preferences') if profile.data else None
if prefs: print(f"Feedback preferences: {prefs}")
else: print("No feedback preferences.")
```

**CRITICAL — Loading job data:**

Do NOT use the Read tool for `{CHUNK_FILE}`. The Read tool truncates lines longer than 2000 characters, which silently cuts off job descriptions (typically 5-15K chars). Always use Python `json.load` as shown in Step 2.

## Step 2: Score Each Job

Use your semantic understanding to evaluate fit. Do NOT write a Python scoring script — YOU are the scorer. For each job, reason through: Does this role align with the candidate's experience? Seniority? Industry? Skills? Then assess preference dimensions: energy patterns, autonomy needs, sustainability constraints.

**How to read jobs from your chunk file:**

Run this Python script to display a batch of jobs. It loads the full JSON via `json.load` (no line length limits) and prints a slice of jobs with complete descriptions. Start with `OFFSET=0` and increment by `BATCH` each cycle:

```python
import json, sys
sys.stdout.reconfigure(encoding='utf-8')

CHUNK_FILE = '{CHUNK_FILE}'
OFFSET = 0  # increment by BATCH each cycle: 0, 5, 10, 15, ...
BATCH = 5

with open(CHUNK_FILE, 'r', encoding='utf-8') as f:
    jobs = json.load(f)

end = min(OFFSET + BATCH, len(jobs))
batch = jobs[OFFSET:end]

# Check character budget — fall back to 3 if descriptions are very long
total_chars = sum(len(j.get('description_full', '') or '') for j in batch)
if total_chars > 40000 and len(batch) > 3:
    batch = jobs[OFFSET:OFFSET+3]
    end = OFFSET + 3
    print(f"WARNING: Large descriptions detected, reduced batch to 3 jobs")

if OFFSET > 0:
    print("─── QUALITY CHECK ───")
    print("Before scoring this batch, recall the standard:")
    print("• VERDICT: one scannable headline (not just restating the title)")
    print("• WHY: 1-3 sentences naming SPECIFIC resume items (company names, consulting, etc.)")
    print("• CONCERNS: 1-3 sentences on SPECIFIC gaps (not 'See skills gap')")
    print("• PREFERENCES: energy/autonomy/sustainability with reasoning (not 'Varies by company')")
    print("• POSITIONING: concrete talking points for scores 6+ (not restating VERDICT)")
    print("• Minimum 200 chars total. Quality > speed.")
    print("─────────────────────")

print(f"=== Jobs {OFFSET+1}-{end} of {len(jobs)} ===\n")
for i, j in enumerate(batch):
    print(f"--- Job {OFFSET+i+1}/{len(jobs)} ---")
    print(f"ID: {j['id']}")
    print(f"Title: {j.get('title', 'N/A')}")
    print(f"Company: {j.get('company_name', 'N/A')}")
    print(f"Location: {j.get('location', 'N/A')} | Bucket: {j.get('location_bucket', 'N/A')}")
    print(f"Track: {j.get('search_track', 'N/A')}")
    print(f"Salary: {j.get('salary_text', 'N/A')}")
    print(f"Department: {j.get('department', 'N/A')}")
    print(f"Remote: {j.get('is_remote', 'N/A')}")
    desc = j.get('description_full') or j.get('description_snippet') or 'NO DESCRIPTION'
    if len(desc) > 12000:
        desc = desc[:12000] + '\n\n[TRUNCATED — full description is ' + str(len(j.get('description_full', '') or '')) + ' chars]'
    print(f"Description ({len(desc)} chars):\n{desc}")
    print()

if end >= len(jobs):
    print("=== END OF CHUNK ===")
else:
    print(f"=== {len(jobs) - end} jobs remaining — run again with OFFSET={end} ===")
```

**Scoring cycle:** For each batch of ~5 jobs displayed:
1. Run the script above with the current OFFSET to see the jobs with full descriptions
2. Read each job's title, company, and **complete `description_full`** — this is what you score against. Do NOT use `description_snippet` when `description_full` is available.
3. Score all displayed jobs using your semantic understanding
4. Write scores to DB (Step 3 below)
5. Increment OFFSET and repeat until all jobs are scored

**Do not stop between cycles. Process every job in your chunk.**

### Output Format

For each job, produce a JSON object:
```json
{
  "id": "<job uuid>",
  "resume_fit_score": 8,
  "resume_likelihood_score": 7,
  "resume_fit_reasoning": "VERDICT: ...\nWHY: ...\nCONCERNS: ...\nPREFERENCES: ...\nPOSITIONING: ...",
  "resume_skills_gap": [{"gap": "...", "severity": "positionable"}],
  "resume_role_fit": 9,
  "resume_seniority_fit": 8,
  "resume_industry_fit": 7,
  "resume_skills_fit": 6,
  "resume_energy_fit": 8,
  "resume_autonomy_fit": 9,
  "resume_sustainability_fit": 7,
  "resume_description_quality": "full",
  "resume_seniority_match": "match",
  "resume_salary_available": false
}
```

**Scoring rubric** (apply these rules exactly):

- resume_fit_score (1-10): Composite roughly averaging role, seniority, industry, skills. Preference dimensions can nudge by ±1 but not dominate.
- resume_likelihood_score (1-10): How likely to land this role. Independent of fit. Consider competition, role specificity, gaps, company stage.
- resume_role_fit (1-10): S&O/BizOps/CoS = high. Adjacent (PM for AI/agents, GM) = moderate. Engineering/sales/marketing = low. Program/Project Mgmt = low.
- resume_seniority_fit (1-10): Manager/Senior Manager ideal for the candidate's experience level. Mid-level step down = 6-7. VP/C-suite or entry-level = low.
- resume_industry_fit (1-10): Tech/logistics/AI/marketplaces = high. General SaaS = moderate. Non-tech = low unless role is highly relevant.
- resume_skills_fit (1-10): Cross-functional leadership, analytics, automation, strategic planning = high. Niche technical requirements candidate lacks = low.
- resume_energy_fit (1-10): 0-to-1, investigative, learning, crisis = high. Grind, maintenance, pure people mgmt = low. Default 5-6 if unclear.
- resume_autonomy_fit (1-10): Own time/approach, small team, direct to leaders = high. Matrixed, bureaucratic, micromanaged = low. Default 5-6 if unclear.
- resume_sustainability_fit (1-10): Reasonable hours, remote, low travel, above comp floor = high. Heavy travel, below floor, on-call = low. Default 5-6 if unclear.
- resume_description_quality: "full" if description_full present, "snippet" if only snippet, "none" if neither.
- resume_seniority_match: "under" (too junior), "match", "over" (too senior).
- resume_salary_available: true if salary_text present.

**Reasoning format** (resume_fit_reasoning):
```
VERDICT: <one-line scannable summary>
WHY: <1-3 sentences on match>
CONCERNS: <1-3 sentences on gaps, or "None.">
PREFERENCES: <1-2 sentences on energy/autonomy/sustainability signals, or "Neutral — insufficient signals.">
POSITIONING: <1-2 sentences on narrative hook for scores 6+, or "N/A — not recommended." for scores 1-5>
```

**Skills gap**: 0-3 objects with "gap" (specific) and "severity" ("blocker"/"positionable"/"irrelevant"). Empty array if none.

**Track-specific:** Check search_track. For "pm_agent_builder": candidate lacks PM pedigree (career pivot), weight AI/agent focus heavily, score PM seniority requirements lower.

**Scoring scale:** 9-10 dream job, 7-8 strong, 5-6 decent, 3-4 stretch, 1-2 poor.

**Calibration:** Score independently. Use full 1-10 range. Don't hedge to middle. Default preference dimensions to 5-6 when signals absent.

## Step 3: Write Results to Database

After scoring each display cycle of ~5 jobs, immediately write those scores to the database. Do not accumulate more than one cycle before writing.

```python
import json, sys, os
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, os.getcwd())
from datetime import datetime, timezone
from src.storage.supabase_client import SupabaseClient

db = SupabaseClient()

results = []  # <-- your scored batch (5 jobs from this cycle)

# Quality gate — reject low-effort scores before writing
MIN_REASONING_LENGTH = 200
BANNED_PHRASES = ['See fit dimensions', 'See skills gap', 'See above', 'Varies by company', 'Unknown']

validated = []
for r in results:
    reasoning = r.get('resume_fit_reasoning', '')
    if len(reasoning) < MIN_REASONING_LENGTH:
        print(f"QUALITY GATE: Short reasoning ({len(reasoning)}ch) for {r['id']} — SKIPPING (will retry next run)")
        continue
    if any(phrase.lower() in reasoning.lower() for phrase in BANNED_PHRASES):
        matched = [p for p in BANNED_PHRASES if p.lower() in reasoning.lower()]
        print(f"QUALITY GATE: Placeholder text {matched} in {r['id']} — SKIPPING (will retry next run)")
        continue
    validated.append(r)

if len(validated) < len(results):
    print(f"Quality gate: {len(validated)}/{len(results)} passed (rejected {len(results) - len(validated)})")

for r in validated:
    update_data = {
        'resume_fit_score': r['resume_fit_score'],
        'resume_fit_reasoning': r['resume_fit_reasoning'],
        'resume_skills_gap': r['resume_skills_gap'],
        'resume_role_fit': r['resume_role_fit'],
        'resume_seniority_fit': r['resume_seniority_fit'],
        'resume_industry_fit': r['resume_industry_fit'],
        'resume_skills_fit': r['resume_skills_fit'],
        'resume_energy_fit': r.get('resume_energy_fit'),
        'resume_autonomy_fit': r.get('resume_autonomy_fit'),
        'resume_sustainability_fit': r.get('resume_sustainability_fit'),
        'resume_description_quality': r['resume_description_quality'],
        'resume_seniority_match': r['resume_seniority_match'],
        'resume_salary_available': r['resume_salary_available'],
        'resume_scored_at': datetime.now(timezone.utc).isoformat(),
        'resume_scored_by': 'claude-sonnet',
        'flagged_for_rescore': False,
    }
    if 'resume_likelihood_score' in r and r['resume_likelihood_score'] is not None:
        update_data['resume_likelihood_score'] = r['resume_likelihood_score']
    db.client.table('jobs').update(update_data).eq('id', r['id']).execute()

print(f"Agent {CHUNK_INDEX}: wrote {len(validated)} scores to DB ({len(results) - len(validated)} rejected by quality gate)")
```

Then immediately start the next cycle (increment OFFSET, run the display script, score, write). **Do not stop.**

## Step 4: Return Summary

After ALL jobs in your chunk are scored and written to DB, return a summary in this exact format:

```
AGENT {CHUNK_INDEX} COMPLETE
Scored: <N> jobs
Errors: <N> jobs
Distribution: 9-10: <N>, 7-8: <N>, 5-6: <N>, 3-4: <N>, 1-2: <N>
Top jobs: <list top 3 by score: title @ company (score)>
```
~~~

**Replace `{CHUNK_INDEX}` with the agent number (0, 1, 2, ...) and `{CHUNK_FILE}` with the actual filename (e.g., `tmp_scoring_batch_0.json`).**

### Step 3c: Collect Results Incrementally

After launching all agents, iterate through them and collect results as they finish. **After each agent completes, parse its summary and update the progress file immediately** so the dashboard progress bar reflects real-time progress.

```python
import re

agent_results = []  # store parsed results from each agent

for i, agent_id in enumerate(agent_ids):
    # Block on each agent in order — use TaskOutput tool with block=true
    # result = <output from TaskOutput for agent_id>
    output = result  # the text summary returned by the agent

    # Parse the agent's summary output
    scored_match = re.search(r'Scored:\s*(\d+)', output)
    errors_match = re.search(r'Errors:\s*(\d+)', output)
    dist_match = re.search(r'Distribution:\s*9-10:\s*(\d+),\s*7-8:\s*(\d+),\s*5-6:\s*(\d+),\s*3-4:\s*(\d+),\s*1-2:\s*(\d+)', output)

    agent_scored = int(scored_match.group(1)) if scored_match else 0
    agent_errors = int(errors_match.group(1)) if errors_match else 0

    # Update cumulative progress
    progress['scored'] += agent_scored
    progress['errors'] += agent_errors
    progress['current_batch'] = i + 1

    if dist_match:
        progress['score_distribution']['9-10'] += int(dist_match.group(1))
        progress['score_distribution']['7-8'] += int(dist_match.group(2))
        progress['score_distribution']['5-6'] += int(dist_match.group(3))
        progress['score_distribution']['3-4'] += int(dist_match.group(4))
        progress['score_distribution']['1-2'] += int(dist_match.group(5))

    # Write updated progress to file — this is what the dashboard polls
    write_progress(progress)

    # Also update checkpoint with scored job IDs
    # (agent doesn't return IDs, so mark by count — checkpoint is best-effort)
    chunk_jobs = chunks[i]
    checkpoint['current_batch_index'] = i + 1
    write_checkpoint(checkpoint)

    print(f"Agent {i} done — {agent_scored}/{chunks[i]['count']} scored. Running total: {progress['scored']}/{progress['total_jobs']} scored.")

    agent_results.append({
        'index': i,
        'scored': agent_scored,
        'errors': agent_errors,
        'output': output
    })
```

**Key points:**
- Call `write_progress(progress)` after **every** agent — this is what drives the dashboard progress bar
- Parse the structured summary format from Step 4 (`Scored: N`, `Distribution: ...`)
- If an agent's output doesn't match the expected format, default to 0 and note the error
- Print a running tally so the user sees progress in the terminal too

### Scoring Reference

The sub-agent template above contains a condensed scoring rubric. Below is the **full reference** — these sections define the authoritative scoring rules. If you modify scoring behavior, update both the sub-agent template and these reference sections.

### Output Format

For each job, produce:

```json
{
  "id": "<job uuid>",
  "resume_fit_score": 8,
  "resume_likelihood_score": 7,
  "resume_fit_reasoning": "VERDICT: Strong S&O match at growth-stage company; seniority aligns well\nWHY: Strategy & ops experience maps directly to cross-functional ops leadership. Consulting background covers strategic analysis requirements. Manager-level, 6+ yrs required — right in range.\nCONCERNS: No salary listed. Fintech domain is adjacent but not direct experience.\nPREFERENCES: High energy (0-to-1 mandate, founder access, investigative problem-solving). Strong autonomy (small team, generalist role, no layered management). Sustainable (no intense-hours signals, remote-friendly).\nPOSITIONING: Lead with startup ops experience building cross-functional programs from scratch; frame consulting pedigree as strategic analysis proof point.",
  "resume_skills_gap": [
    {"gap": "Requires 3+ years fintech domain experience", "severity": "positionable"}
  ],
  "resume_role_fit": 9,
  "resume_seniority_fit": 8,
  "resume_industry_fit": 7,
  "resume_skills_fit": 6,
  "resume_energy_fit": 8,
  "resume_autonomy_fit": 9,
  "resume_sustainability_fit": 7,
  "resume_description_quality": "full",
  "resume_seniority_match": "match",
  "resume_salary_available": false
}
```

### Field Definitions

**Overall score** (`resume_fit_score`): 1-10 composite. Should roughly average the four core resume dimensions (role, seniority, industry, skills). The three preference dimensions (energy, autonomy, sustainability) should NOT dominate the composite score, but can nudge it: a role that scores 8+ on resume dimensions but 3 on sustainability (e.g., obvious long-hours culture) can be dropped by 1 point. A role that scores 6 on resume dimensions but 9 on energy fit should NOT be bumped up. The preference dimensions exist to add context to the reasoning, not to inflate or deflate resume-based fit.

**Likelihood score** (`resume_likelihood_score`): 1-10 score estimating how likely the candidate is to land this role. Independent of fit. A dream job at Stripe might be fit=9 but likelihood=5 due to competition. Factors: competition intensity (brand-name companies attract hundreds, so lower likelihood), role specificity (niche match means higher), resume gap severity (major gaps mean lower), company stage (startups value generalists, so higher), posting age (30+ days means slightly lower), seniority alignment (perfect match means higher).

Likelihood scale:
- 9-10: Very likely -- niche role, strong background match, less competitive company
- 7-8: Good odds -- solid match, moderate competition
- 5-6: Coin flip -- competitive role or notable gaps but still plausible
- 3-4: Long shot -- strong competition, missing key requirements, or brand-name company
- 1-2: Very unlikely -- major mismatches, extremely competitive, or missing hard requirements

**Core resume dimensions** (each 1-10):
- `resume_role_fit`: How well does this role's function match the target? Roles in strategy, operations, BizOps, and Chief of Staff are the core target -- score these highest. Adjacent roles like program management, GM, or product management (especially AI/agents/automation) can also score well depending on the specific description. General consulting or product roles score moderately. Engineering, sales, marketing, or recruiting roles score low.
- `resume_seniority_fit`: Does the level match the candidate's post-grad experience? Manager and Senior Manager-level roles are ideal. Mid-level roles that are a slight step down are okay (6-7). Roles requiring 15+ years or VP/C-suite pedigree, or entry-level/associate roles, score low.
- `resume_industry_fit`: Does the industry/company type align? Tech and SaaS are strong fits. General enterprise tech is moderate. Government, healthcare, and non-tech industries score lower unless the role itself is highly relevant.
- `resume_skills_fit`: Do the required skills match? Cross-functional leadership, analytics, process design, automation, and strategic planning are strong matches. Niche technical requirements (e.g., specific programming languages, clinical expertise) that the candidate lacks score lower.

**Preference dimensions** (each 1-10):

These dimensions are informed by `candidate_preferences.md`. They add texture to the reasoning and help the candidate quickly identify roles that match or conflict with their work style. They should be called out explicitly in the `PREFERENCES:` section of the reasoning. They do not heavily influence the overall composite score.

- `resume_energy_fit`: Will the day-to-day work of this role sustain engagement based on the candidate's stated drivers? Score high for: 0-to-1 mandates, investigative problem-solving (data analysis into strategic synthesis into storytelling), founder/leadership access, learning-intensive environments, crisis/turnaround contexts, small motivated teams, and roles that combine both technical IC work and storytelling/relationship building. Score low for: execution-heavy grind work, roles past their novelty curve (maintaining existing systems with no new challenges), pure people management with no IC component, roles requiring manufactured conviction about a departmental vision, and heavy context-switching across unrelated responsibilities. Score moderate when signals are mixed or insufficient to judge.

- `resume_autonomy_fit`: Does this role offer the structural independence the candidate prefers? Score high for: ownership over own time and approach, flexible/remote work, small teams where the role holder is trusted to define the work (not just execute a predefined playbook), direct access to decision-makers, and influence through communication rather than formal authority. Score low for: heavily matrixed organizations with many approval layers, roles where the candidate reports to middle management far from the CEO, micromanagement signals (detailed daily standups, rigid processes), large teams with deep bureaucracy, and roles where the scope is tightly prescribed. Score moderate when the org structure isn't clear from the description.

- `resume_sustainability_fit`: Can the candidate sustain this role long-term given stated constraints? Score high for: reasonable hours culture, hybrid/remote flexibility, low travel (<25%), compensation within range (above comp floor), and no signals of burnout culture. Score low for: heavy travel requirements (>25%), compensation that appears below floor, and on-call or weekend expectations. Score moderate for: "high-intensity" or "always-on" language (flag in reasoning but don't tank the score -- this is a soft constraint). Note: use the description and company signals to infer, but don't penalize absence of information. Most job postings don't mention hours.

**Important: when information is insufficient to judge a preference dimension, default to a score of 5-6 (neutral) rather than penalizing. Only score low when there are active negative signals.**

**Metadata flags:**
- `resume_description_quality`: `"full"` if `description_full` is present, `"snippet"` if only `description_snippet`, `"none"` if neither. This helps us identify source gaps.
- `resume_seniority_match`: `"under"` if the role is too junior, `"match"` if aligned, `"over"` if the role is too senior.
- `resume_salary_available`: `true` if `salary_text` is present, `false` otherwise.

**Reasoning** (`resume_fit_reasoning`): A structured multi-line string with labeled sections separated by `\n`. Each section starts with a keyword prefix:

```
VERDICT: <one-line summary — the "headline" for scanning 500 jobs quickly>
WHY: <1-3 sentences on what makes this a match — role function, skills alignment, industry fit, seniority signals>
CONCERNS: <1-3 sentences on what doesn't match — seniority gaps, domain gaps, missing salary, description quality issues. Write "None." if no concerns.>
PREFERENCES: <1-2 sentences on notable energy, autonomy, or sustainability signals. Focus on what stands out (positive or negative). Write "Neutral — insufficient signals." if all three preference dimensions are 5-6.>
POSITIONING: <1-2 sentences on how the candidate should frame their background for this role. Only include for scores 6+. For scores 1-5, write "N/A — not recommended.">
```

Rules:
- VERDICT should be scannable in under 5 seconds — think dashboard card title
- WHY and CONCERNS must be distinct — don't hedge by putting concerns in the WHY section
- PREFERENCES must always be present. Always include it if any preference dimension scores below 4 or above 8.
- POSITIONING is the most actionable field — give a concrete narrative hook, not generic advice like "leverage transferable skills"

**Skills gap** (`resume_skills_gap`): Array of 0-3 structured gap objects. Not generic filler like "could be stronger."

Each gap object has two fields:
- `gap`: Specific, concrete description. Examples: "Requires 5+ years healthcare experience", "Python/SQL listed as hard requirements."
- `severity`: One of three levels:
  - `"blocker"` — hard requirement the candidate does not meet and cannot narrate around (e.g., "Must have MD/nursing license", "Requires active security clearance")
  - `"positionable"` — real gap but the candidate can build a credible bridge story (e.g., "No direct fintech experience" — but has adjacent marketplace/logistics background)
  - `"irrelevant"` — listed in the posting but unlikely to actually matter in practice (e.g., "MBA preferred" when the candidate has equivalent experience)

If there are no gaps, use an empty array `[]`.

### Scoring Guidelines

**Target profile:**
- Roles: Strategy, Operations, BizOps, Chief of Staff, Program Management
- Level: Manager / Senior Manager (8 yrs post-grad)
- Strengths: Cross-functional leadership, analytics, process design, consulting (McKinsey), startup ops (GrowthCo), workflow automation
- Location: Update with your target location buckets
- Best-fit industries: Tech, SaaS
- **Note:** Update these with your own target roles and best-fit industries.

**Preference profile** (from candidate_preferences.md):
- Energized by: 0-to-1 work, investigative sequences, learning new skills, strategic debates, autonomy
- Drained by: Grind-heavy execution, detail work, metric accountability to others' goals, divided attention, work past its novelty
- Structural needs: Autonomy over time, small teams, direct leadership access
- Hard constraints: Travel max 25%, comp floor $150K base
- Update these to match your actual preferences from candidate_preferences.md

**Administrative role filter:** If more than half of a role's listed responsibilities are physical office or personal admin tasks, cap `resume_fit_score` at 3 regardless of company quality, industry, or title. Examples of admin tasks that trigger this filter: calendar management, scheduling meetings for executives, office supply ordering, managing deliveries, greeting guests, booking travel, coordinating interview logistics, setting up meeting rooms, vendor management for office services, and event planning. This filter does NOT apply to strategic CoS or BizOps roles that mention organizational skills, running staff meetings, prepping board agendas, or building operational processes. The distinction is whether the role exists to keep an office running vs. to drive strategic outcomes.

**Scoring scale:**
- **9-10:** Dream job -- exact target role + perfect industry/stage/level fit
- **7-8:** Strong -- right function, minor gaps (industry, specific tool, seniority)
- **5-6:** Decent -- adjacent role or right role with meaningful gaps
- **3-4:** Stretch -- would need significant positioning work
- **1-2:** Poor -- wrong function, level, or industry with no bridge

**Calibration guidance:**
- Score each job independently on its own merits against the rubric. Do not target any particular distribution of scores.
- A job that meets the criteria for an 8 should get an 8 regardless of what other jobs scored.
- Use the full 1-10 range. If the role is a genuine dream match, score it 9-10. If it's completely wrong, score it 1-2. Don't hedge toward the middle.
- All jobs will have a description (full or snippet). Jobs without descriptions are excluded in Step 2. Use `description_full` when available, otherwise `description_snippet`.
- Infer seniority from: title keywords (Director, Senior, Lead, VP, Manager, etc.), years-of-experience requirements in the description, reporting structure, and scope of responsibilities.
- Infer compensation fit from: `salary_text` field if present, otherwise from seniority level and company stage/size. Note when salary data is missing.
- Skills gap should list 0-3 specific gaps with severity (blocker/positionable/irrelevant). Not generic filler.
- For preference dimensions, infer from description language, company culture signals, team size, funding stage, and role structure. Default to 5-6 when signals are absent. Only score low on active negative signals. Use "Neutral — insufficient signals." in the PREFERENCES section when all three are 5-6.

### Worked Example

Here is an example of how to evaluate a single job. This is the kind of reasoning you should do for every job:

> **Job:** "Senior Manager, Strategy & Operations" at Stripe (Remote)
> **search_track:** strategy_ops
>
> Reading the description: This role leads cross-functional strategic initiatives for the payments org, requires 6-10 years experience, involves partnering with engineering and finance leadership, and focuses on market analysis and operational efficiency. The candidate's consulting background maps directly to the strategic analysis requirements. Their startup ops experience demonstrates the operational execution the role needs. Seniority is a strong match for the candidate's range. Fintech is adjacent to their SaaS experience. For preferences: Stripe is a large public company with mature processes, so the role is likely more about optimizing existing systems than 0-to-1 building (moderate energy fit). Large org means more layers between this role and the CEO (moderate autonomy). No red flags on hours or travel.
>
> - resume_fit_score: 8
> - resume_likelihood_score: 5 (Stripe attracts hundreds of applicants for S&O roles; candidate has strong background but lacks fintech experience which many competitors will have)
> - resume_role_fit: 10 (core S&O function)
> - resume_seniority_fit: 9 (Senior Manager, 6-10 yrs aligns well)
> - resume_industry_fit: 7 (fintech is adjacent to SaaS)
> - resume_skills_fit: 8 (cross-functional leadership + analytics match; minor gap in fintech domain)
> - resume_energy_fit: 5 (large public company, likely maintaining/optimizing rather than 0-to-1 building; limited novelty)
> - resume_autonomy_fit: 5 (large org with established processes; unclear proximity to senior leadership)
> - resume_sustainability_fit: 6 (no red flags, but Stripe is known for high performance expectations)
> - resume_fit_reasoning: "VERDICT: Strong S&O match at top-tier fintech; seniority aligns well\nWHY: Core S&O function — cross-functional strategic initiatives for payments org. Seniority is a good match. Consulting background maps directly to strategic analysis requirements. Remote US.\nCONCERNS: No direct fintech/payments domain experience. No salary listed.\nPREFERENCES: Moderate energy fit — large public company likely means optimization over 0-to-1 building, limited novelty after learning curve. Autonomy unclear given org size. No sustainability red flags.\nPOSITIONING: Lead with startup cross-functional ops leadership and consulting strategy experience; frame SaaS experience as adjacent domain proof."
> - resume_skills_gap: [{"gap": "No direct fintech/payments industry experience", "severity": "positionable"}]

Note: the overall score dropped from 9 to 8 compared to pure resume match because the preference signals are notably lukewarm. This is appropriate: a 1-point nudge, not a dramatic penalty.

### Calibration Examples

*Strategy & Ops track:*
- Title: "Senior Manager, Strategy & Operations" at Stripe (Remote) -> score 8 (strong resume fit, moderate preference fit due to large org)
- Title: "Chief of Staff" at a Series B AI startup (Remote) -> score 9 (core target role + high energy/autonomy fit)
- Title: "Administrative Business Operations Lead" at an AI startup -> score 3 (administrative role despite BizOps in title and strong company fit; overall capped per admin filter)
- Title: "BizOps Associate" at a seed startup -> score 4 (too junior)
- Title: "VP, Corporate Strategy" requiring 20+ years -> score 3 (too senior)
- Title: "Sales Operations Analyst" -> score 2 (wrong function + too junior)

*PM/Agent Builder track:*
- Title: "Product Manager, AI Agents" at LangChain (Remote) -> score 8
- Title: "Director of Product" requiring 10+ years PM -> score 3 (PM seniority gap)

### Track-Specific Guidance

Check the job's `search_track` field and apply the appropriate lens:

**If `search_track` = "strategy_ops"** (default):
Use the standard guidelines above as-is. This is the core target profile.

**If `search_track` = "pm_agent_builder":**
Adjust your evaluation with these modifications:
- `resume_role_fit`: Score higher for PM roles at AI/agent companies, roles about building/managing AI agent products or platforms. Score moderate for general PM at tech companies. Score lower for Product Marketing, Product Designer, Product Analyst, pure engineering IC.
- `resume_seniority_fit`: The candidate does NOT have traditional PM experience. Roles requiring "5+ years PM experience" are a stretch (score 4-5). Roles that value strategic thinking over PM pedigree score higher.
- `resume_industry_fit`: Heavily weight AI/ML, agent-focused startups, LLM tooling companies. General SaaS/tech with AI product lines = moderate. Non-tech with no AI angle = low.
- `resume_skills_fit`: Weight workflow automation and technical curiosity. Traditional PM metrics (A/B testing, Amplitude, growth funnels) without AI angle = lower.
- In reasoning, note that this is a career-pivot role and flag the positioning difficulty honestly.

**Location validation:** The pipeline pre-filters for US-based roles. However, if the job description clearly indicates the role is based outside the US (e.g., mentions cities like Gurugram, Bangalore, London, Toronto, or requires work authorization for a non-US country), set `resume_fit_score = 1` and use this reasoning: `"VERDICT: Non-US role — location mismatch.\nWHY: Job is based outside the US (see location field/description).\nCONCERNS: Location disqualifies this role.\nPREFERENCES: N/A.\nPOSITIONING: N/A — not recommended."` Do not otherwise penalize or reward based on location.

## Step 4: Verify Results & Update Progress

DB writes happen inside each sub-agent. After all agents complete, verify the results and update progress:

```python
import json, sys, os
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, os.getcwd())
from src.storage.supabase_client import SupabaseClient

db = SupabaseClient()

# Count how many jobs were actually scored by querying the DB
all_job_ids = [j['id'] for j in jobs]
scored_count = 0
score_dist = {'9-10': 0, '7-8': 0, '5-6': 0, '3-4': 0, '1-2': 0}

# Query in pages of 500
for i in range(0, len(all_job_ids), 500):
    batch_ids = all_job_ids[i:i+500]
    result = db.client.table('jobs').select('id, resume_fit_score').in_('id', batch_ids).not_.is_('resume_fit_score', 'null').execute()
    for r in result.data:
        scored_count += 1
        s = r['resume_fit_score']
        if s >= 9: score_dist['9-10'] += 1
        elif s >= 7: score_dist['7-8'] += 1
        elif s >= 5: score_dist['5-6'] += 1
        elif s >= 3: score_dist['3-4'] += 1
        else: score_dist['1-2'] += 1

errors = len(all_job_ids) - scored_count
print(f"Verified: {scored_count} scored, {errors} errors/missing")
print(f"Distribution: {score_dist}")

# Update progress
progress['scored'] = scored_count
progress['errors'] = errors
progress['score_distribution'] = score_dist
progress['current_batch'] = progress['total_batches']
write_progress(progress)

# Update checkpoint
checkpoint['job_ids_scored'] = [j['id'] for j in jobs]  # all attempted
checkpoint['job_ids_to_score'] = []
checkpoint['score_distribution'] = score_dist
write_checkpoint(checkpoint)
```

**Note on crash recovery:** Because each sub-agent writes directly to the DB as it scores, progress is saved incrementally even if the main agent or a sub-agent crashes. The checkpoint/resume logic in Step 2c will detect already-scored jobs on the next run and skip them.

## Step 5: Summary

After Step 4 verification is done:

1. Mark progress as complete (do NOT delete `tmp_scoring_progress.json`. The dashboard needs one final poll):

```python
progress['status'] = 'done'
progress['completed_at'] = datetime.now(timezone.utc).isoformat()
write_progress(progress)
```

2. Delete the checkpoint file (scoring is complete, no resume needed):

```python
import os
if os.path.exists(CHECKPOINT_FILE):
    os.remove(CHECKPOINT_FILE)
    print("Checkpoint file deleted (scoring complete)")
```

3. Query the DB for the top 15 jobs and print a final summary:

```python
import json, sys, os
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, os.getcwd())
from src.storage.supabase_client import SupabaseClient

db = SupabaseClient()
all_job_ids = [j['id'] for j in jobs]

# Fetch all scored jobs for summary
scored_jobs = []
for i in range(0, len(all_job_ids), 500):
    batch_ids = all_job_ids[i:i+500]
    result = db.client.table('jobs').select(
        'id, title, company_name, resume_fit_score, resume_likelihood_score, '
        'resume_role_fit, resume_seniority_fit, resume_industry_fit, resume_skills_fit, '
        'resume_energy_fit, resume_autonomy_fit, resume_sustainability_fit, '
        'resume_description_quality, resume_fit_reasoning'
    ).in_('id', batch_ids).not_.is_('resume_fit_score', 'null').execute()
    scored_jobs.extend(result.data)

# Sort by score descending
scored_jobs.sort(key=lambda x: x['resume_fit_score'], reverse=True)

# Print summary
print(f"\n=== SCORING COMPLETE ===")
print(f"Total scored: {len(scored_jobs)}")
print(f"Distribution: {progress['score_distribution']}")
print(f"Errors: {progress['errors']}")

# Description quality breakdown
qual = {'full': 0, 'snippet': 0, 'none': 0}
for j in scored_jobs:
    q = j.get('resume_description_quality', 'none')
    qual[q] = qual.get(q, 0) + 1
print(f"Description quality: {qual}")

print(f"\n--- Top 15 Jobs ---")
for j in scored_jobs[:15]:
    verdict = (j.get('resume_fit_reasoning') or '').split('\\n')[0].replace('VERDICT: ', '')
    print(f"  [{j['resume_fit_score']}] {j['title']} @ {j['company_name']}")
    print(f"      Role:{j.get('resume_role_fit')} Sen:{j.get('resume_seniority_fit')} Ind:{j.get('resume_industry_fit')} Skill:{j.get('resume_skills_fit')} Eng:{j.get('resume_energy_fit')} Aut:{j.get('resume_autonomy_fit')} Sus:{j.get('resume_sustainability_fit')} Lkl:{j.get('resume_likelihood_score')}")
    print(f"      {verdict}")
```

4. Clean up temp files:

```python
import glob, os

# Delete batch chunk files
for f in glob.glob('tmp_scoring_batch_*.json'):
    os.remove(f)
    print(f"Deleted {f}")

# Delete jobs file
if os.path.exists('tmp_jobs_for_matching.json'):
    os.remove('tmp_jobs_for_matching.json')
    print("Deleted tmp_jobs_for_matching.json")
```

## On Rate Limit or Interruption (Best-Effort)

**Note:** Because sub-agents write directly to the DB, progress is saved even if the main agent or individual sub-agents crash. The checkpoint/resume logic in Step 2c will detect already-scored jobs on the next run. This section is for **recoverable errors** where you're still running.

**If you hit a recoverable error that prevents continuing:**

1. Update progress to reflect the interruption:
```python
progress['status'] = 'interrupted'
write_progress(progress)
```

2. Print a clearly-formatted resume block:
```
=== SCORING INTERRUPTED ===
Sub-agents wrote results directly to DB. Already-scored jobs will be skipped on next run.
TO RESUME: Start a new session with the same resume match prompt. It will auto-detect scored jobs and only process remaining ones.
=== END ===
```

3. **Stop execution. Do not attempt to continue.**

---

## Execution Challenges Log

Document issues encountered during scoring sessions so future sessions can avoid them.

### 2026-02-13: File Path Issues
- **Issue:** Looked for `candidate_preferences.md` in project root instead of `prompts/` folder
- **Resolution:** Updated Step 1 to specify exact paths: `career profile.md` (root) and `prompts/candidate_preferences.md` (prompts folder)
- **Prevention:** Always use exact file paths in instructions

### 2026-02-13: Description Truncation in Sub-Agents
- **Issue:** The Read tool truncates lines at 2000 chars, silently cutting off job descriptions (5-15K chars). Sub-agents using Read or loading entire chunk files via Bash also hit the 30K Bash output limit.
- **Resolution:** Sub-agents now use a Python `json.load` display script that prints 5 jobs at a time (with character budget check, falling back to 3 for very long descriptions). The Read tool is explicitly banned for chunk files.
- **Prevention:** Always use Python `json.load` for JSON data with long string values. Never rely on Read tool for files with lines >2K chars.

### 2026-02-17: Context Exhaustion Causes Quality Degradation
- **Issue:** Sub-agents processing 120-190 jobs each filled their context window, causing degraded reasoning: terse outputs (<300 chars), placeholder text ("See fit dimensions"), copy-pasted VERDICTs as POSITIONING. Feb 15 run: 56% of 957 scores had short reasoning, 62 had "See fit" placeholders.
- **Root causes:** (1) JOBS_PER_AGENT=50 was too high — agents hit 300K+ context by cycle 10. (2) Some descriptions were 45K-97K chars, exhausting context in a single batch. (3) "Score ALL without stopping" was interpreted as "go fast" rather than "maintain quality." (4) No quality gate on DB writes.
- **Resolution:** Four fixes applied: (1) JOBS_PER_AGENT reduced from 50 to 30, then to 10 (2 cycles max). (2) Quality gate added before DB write — rejects reasoning <200ch or containing banned placeholder phrases. (3) Descriptions truncated to 12K chars in display script. (4) Autonomous execution mandate softened to emphasize quality over speed.
- **Prevention:** Keep per-agent job count low (10 max). Always validate output quality before persisting. Truncate excessively long inputs.

### 2026-02-17: Attention Drift on Later Scoring Cycles
- **Issue:** Even with 30-job cap, the scoring rubric injected once at the start drifts out of the model's attention window by cycle 4-6. By then, 250K-450K chars of job descriptions and prior scores sit between the rubric and the current work. Feb 13 data showed quality excellent for first ~58 jobs but degraded after; Feb 15 showed degradation by cycle 4-8 per agent.
- **Resolution:** Added per-cycle quality reminder (~500 chars) to the display script. Fires on every cycle except the first (where the rubric is fresh). Reminds agents of VERDICT/WHY/CONCERNS/PREFERENCES/POSITIONING standards and the 200-char minimum. Negligible context cost (~3K chars over 6 cycles vs 450K total). Further mitigated by reducing JOBS_PER_AGENT to 10 (2 cycles max), keeping the rubric well within the attention window.
- **Prevention:** For long-running sub-agents, inject condensed reminders of critical instructions into the recency window rather than relying on instructions from the conversation start. Smaller chunk sizes (10 jobs) also reduce drift risk.
