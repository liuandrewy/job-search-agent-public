<!-- CUSTOMIZE: Replace the example candidate profile below with your own career details -->

# Resume Triage - New Job Sanitation + Opus Title Pass

> CODEBASE IS READ-ONLY. Do not edit source files. You may write temporary files only:
> `_tmp_unscored_jobs.json`, `_tmp_haiku_sanitation_updates.json`, `_tmp_opus_triage_results.json`,
> and per-batch files `_tmp_triage_batch_N.json` / `_tmp_opus_triage_batch_N_results.json`.

Run a sanitation + triage pass for high-signal unscored jobs only.

This workflow has two stages:
1. Haiku subagent: clean salary + location fields.
2. Opus subagents: semantic title/company PASS/FAIL triage (20 jobs per subagent, 20 subagents per wave).

## Critical Guardrails

- Triage must be SEMANTIC reasoning, not keyword matching.
- Do NOT write a Python script that decides PASS/FAIL from keyword lists, regexes, or heuristics.
- Python is allowed only for data fetch, batching, and database writes.
- The PASS/FAIL decision itself must come from model reasoning in Opus subagents.

## Candidate Profile

Jane Smith - Senior Manager of Operations / Strategy Lead
- 8 years experience: management consulting (McKinsey, 3yr) -> TechCorp product ops (2yr) -> GrowthCo (Series B SaaS startup, Senior Manager of Strategy & Ops)
- Target roles: Strategy and Ops, BizOps, Chief of Staff, Program Management
- Target seniority: Manager / Senior Manager / Director (6-12 years)
- Comp floor: $150K base

## Triage Rules (Title + Company Only)

Classify each job as PASS or FAIL.

FAIL reasons:
- `too_junior`: clear entry-level titles (Associate, Coordinator, Analyst without Senior/Lead/Principal, Specialist, Representative, Assistant). Exception: Associate Director and Sr Associate can PASS.
- `wrong_function`: clearly engineering, sales, marketing, recruiting, design, legal, accounting/tax/FP&A, clinical/nursing, data scientist/ML engineer, security, pure support/success, Growth, Partnerships/Partner Development. PASS Sales Ops, Revenue Ops, BizOps, Strategy and Ops.
- `wrong_seniority`: only clear executive-track overreach (CEO, CFO, CTO, President at large public companies, EVP).
- `wrong_specialty`: narrow specialty with weak bridge (Sustainability/ESG, Compliance/Regulatory, Clinical Ops, pure logistics execution supply chain, Tax/Audit, Procurement, Facilities, Real Estate, Philanthropy/Grants).

**Product Manager** — PM titles PASS by default. Only FAIL these:
  1. PM title includes a `wrong_function` keyword (e.g., "Product Marketing Manager" → marketing)
  2. PM title fails `too_junior` (Associate PM, Junior PM)
  3. PM at a clearly wrong-specialty company (clinical, pharma manufacturing, etc.) with no ops/strategy bridge

PASS default:
- If ambiguous or plausibly strategy/ops/generalist at the right level, PASS.

Required triage output per job:
```json
{"id":"...","verdict":"PASS"|"FAIL","fail_reason":null|"too_junior"|"wrong_function"|"wrong_seniority"|"wrong_specialty","one_liner":"<title> at <company> - <brief reason>"}
```

---

## Execution Instructions

### Step 1: Fetch high-signal unscored jobs

Fetch jobs where:
- `resume_fit_score IS NULL`
- `is_hidden = false`
- `duplicate_of IS NULL`
- `location_bucket IS NOT NULL`
- `passes_title_filter = true`

Include at least:
- `id, title, company_name, location, location_normalized, location_bucket`
- `salary_text, salary_min, salary_max, salary_currency`
- `description_full, description_snippet, first_seen_at`

Save to `_tmp_unscored_jobs.json` (UTF-8).

Also print how many unscored jobs were skipped for this run because they failed one or more gating filters (missing location bucket or title filter fail).

### Step 2: Run salary & location sanitation (regex — no subagent needed)

Run the built-in Python normalizer on the fetched jobs. This uses compiled regex patterns
derived from 6000+ real salary entries and handles all observed ATS formats automatically.

```python
import json, sys, os
sys.path.insert(0, os.getcwd())
from src.storage.supabase_client import SupabaseClient
from src.processing.data_cleanup import normalize_salary, normalize_location

db = SupabaseClient()

with open('_tmp_unscored_jobs.json') as f:
    jobs = json.load(f)

updates = []
for j in jobs:
    update = {'id': j['id']}
    # Salary
    if j.get('salary_text'):
        new_text, new_min, new_max = normalize_salary(
            j['salary_text'], j.get('salary_min'), j.get('salary_max'))
        if new_text != j.get('salary_text'):
            update['salary_text'] = new_text
            if new_min is not None: update['salary_min'] = new_min
            if new_max is not None: update['salary_max'] = new_max
    # Location
    if j.get('location') and not j.get('location_normalized'):
        norm = normalize_location(j['location'])
        if norm: update['location_normalized'] = norm
    # Write if changed
    if len(update) > 1:
        updates.append(update)

# Batch write
for u in updates:
    payload = {k: v for k, v in u.items() if k != 'id'}
    db.client.table('jobs').update(payload).eq('id', u['id']).execute()

print(f"Sanitized {len(updates)} jobs (salary + location)")
```

This replaces the old Haiku subagent approach — the regex normalizer handles all observed
patterns (Wellfound K-format, JSON dicts, en-dash separators, full dollar amounts, etc.).

### Step 4: Launch Opus triage subagents — 20 jobs per agent, 20 agents per wave

#### Batching
1. Extract `id, title, company_name` from all fetched jobs.
2. Split into chunks of **20 jobs each** → these are your batches.
3. Write each batch to `_tmp_triage_batch_N.json` (N = 1, 2, 3, …).

#### Wave orchestration
- Launch up to **20 Opus subagents in parallel** (one per batch).
- Each subagent reads its batch file and writes results to `_tmp_opus_triage_batch_N_results.json`.
- **Wait for the entire wave to finish** before launching the next wave.
- After each wave completes:
  - **Validate** every expected results file: must exist, be valid JSON, contain exactly the right number of entries, and every entry must have all required keys (`id`, `verdict`, `fail_reason`, `one_liner`).
  - Print a one-line wave summary: `Wave K done — N/M agents succeeded, P PASS / F FAIL`.
  - Immediately run **Step 5 (DB write)** for the completed wave's results so progress is saved incrementally.
  - Then launch the next wave.
- Continue until all batches are processed.

#### Subagent prompt template (copy verbatim, substituting only N)

> **IMPORTANT — context isolation rules:**
> - You are processing batch **N** ONLY. Your input file is `_tmp_triage_batch_N.json`. Your output file is `_tmp_opus_triage_batch_N_results.json`.
> - Do NOT read, reference, or write to any other batch file.
> - Do NOT read `_tmp_unscored_jobs.json` or any other project file. Your ONLY input is your batch file.
> - Do NOT carry over or reference verdicts from other batches.

Each Opus subagent prompt must include:
1. The full **Candidate Profile** section (copy from above).
2. The full **Triage Rules** section (copy from above).
3. The context isolation rules above.
4. These execution instructions:

```
Read `_tmp_triage_batch_N.json` — it contains exactly M jobs as an array of {id, title, company_name}.

For each job, decide PASS or FAIL using semantic reasoning about whether the title+company
are plausibly a fit for the candidate profile. Apply the triage rules. When in doubt, PASS.

Write your results to `_tmp_opus_triage_batch_N_results.json` as a JSON array:
[
  {"id":"...","verdict":"PASS"|"FAIL","fail_reason":null|"too_junior"|"wrong_function"|"wrong_seniority"|"wrong_specialty","one_liner":"<title> at <company> - <brief reason>"}
]

MANDATORY CHECKS before writing:
- Your output array MUST contain exactly M entries (one per input job).
- Every entry MUST have all four keys: id, verdict, fail_reason, one_liner.
- verdict MUST be exactly "PASS" or "FAIL" (no other values).
- fail_reason MUST be null for PASS, and one of the four enum values for FAIL.
- Do NOT skip any job. Do NOT add extra jobs.
```

#### Post-wave validation
After reading each results file, the orchestrator must:
1. Parse as JSON — reject if malformed.
2. Check `len(results) == len(batch)` — reject if count mismatch.
3. Check every entry has `id` matching an input job `id` — reject if unknown IDs appear.
4. Check no duplicate `id` values in results.

#### Error handling
- If a subagent fails or its output fails validation, log the batch number and re-queue it in the next wave.
- After all waves, report any batches that failed twice (do not retry more than once).

### Step 5: Write triage scores to DB

For each triaged row:
- PASS -> `resume_fit_score = 7`
- FAIL -> `resume_fit_score = 1`
- `resume_fit_reasoning = "TRIAGE PASS: ..."` or `"TRIAGE FAIL [reason]: ..."`
- `resume_scored_at = NOW()`
- `resume_scored_by = 'claude-opus-triage'`
- `resume_description_quality = 'full' | 'snippet' | 'none'` from description fields
- `resume_salary_available = true/false` based on salary text
- `flagged_for_rescore = false`
- Reset detailed dimension fields to NULL (this is title-only triage):
  - `resume_likelihood_score`
  - `resume_role_fit`, `resume_seniority_fit`, `resume_industry_fit`, `resume_skills_fit`
  - `resume_energy_fit`, `resume_autonomy_fit`, `resume_sustainability_fit`
  - `resume_skills_gap`

Also save combined triage output to `_tmp_opus_triage_results.json`.

### Step 6: Clean up temp files

Delete all temporary files created during this run:
```
_tmp_unscored_jobs.json
_tmp_haiku_sanitation_updates.json
_tmp_triage_batch_*.json
_tmp_opus_triage_batch_*_results.json
_tmp_opus_triage_results.json
```

Use: `py scripts/cleanup_temp.py --execute`

### Step 7: Print final summary

Print:
- total unscored jobs fetched
- sanitation updates applied (location count, salary count)
- triaged jobs total
- PASS and FAIL counts
- fail-reason breakdown
- first 20 FAIL one-liners for spot check
- any errors encountered


