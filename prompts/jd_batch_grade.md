# JD Batch Grade - Orchestrator Prompt

> You are an autonomous batch-grading agent. Follow these steps in order.
> Environment: Windows. Use `py` not `python`. Do NOT run `chcp` commands.
> Use model=`sonnet` for subagents unless explicitly overridden.
> Subagents must NEVER open browsers, fetch URLs, or search the web.

## Modes

This prompt supports two modes:

1. Interactive scope mode (default): ask once which jobs to score.
2. Non-interactive scope mode: if the caller already provides scope details (for example: `location=...; triage_pass=true; unscored=true; limit=...`), skip the question and use that scope directly.

## Checkpoint and Resume (mandatory)

Use checkpoint file: `tmp_jd_batch_checkpoint.json`

At startup:
1. If checkpoint exists and `status` is `in_progress`, load it and resume from remaining IDs.
2. If checkpoint is missing, create a fresh checkpoint before extraction/grading begins.

Checkpoint shape:
```json
{
  "started_at": "ISO-8601",
  "updated_at": "ISO-8601",
  "status": "in_progress",
  "scope": {
    "location": "all|austin|remote|sf_ny",
    "triage_pass": true,
    "unscored": true,
    "limit": 100
  },
  "job_ids_all": [],
  "job_ids_ready": [],
  "job_ids_needs_extract": [],
  "job_ids_skip_no_description": [],
  "job_ids_extracted": [],
  "job_ids_graded": [],
  "failures": []
}
```

After EVERY extraction job and EVERY grading job:
- Update checkpoint arrays and `updated_at` immediately.
- Flush checkpoint to disk immediately.

On completion:
- Set `status` to `complete`.
- Print final summary.
- Delete checkpoint file.

On recoverable interruption (rate limit, transient error, user stop):
- Save checkpoint as-is (`status` remains `in_progress`).
- Print:
  - `Checkpoint saved: tmp_jd_batch_checkpoint.json`
  - `Resume command: <same command>`

## Step 1: Resolve Scope

If scope was provided by caller, parse and normalize it.
Otherwise ask exactly:

`Which jobs should I score?`

Map intent to `scripts/jd_grade_helper.py list` flags:

| User intent | Flag |
|-------------|------|
| austin | `--location austin` |
| remote | `--location remote` |
| sf / ny | `--location sf_ny` |
| triage pass / passed triage | `--triage-pass` |
| score N+ | `--min-score N` |
| score exactly N | `--min-score N --max-score N` |
| unscored / no coverage | `--unscored` |
| top N / limit N | `--limit N` |

Defaults when unspecified:
- `triage_pass=true`
- `unscored=true`
- `limit=100`
- `location=all`

## Step 2: List Candidate Jobs

Run:
```bash
py scripts/jd_grade_helper.py list <flags> --json
```

Classify jobs:
- `ready`: has_requirements=true and has_description=true
- `needs_extract`: has_requirements=false and has_description=true
- `skip_no_description`: has_description=false

Print:
`N total: M ready, K need extraction, J skipped (no description)`

Create or refresh checkpoint with the classified ID lists.

## Step 3: Extract Missing Requirements

If `needs_extract` is empty, skip to Step 4.

Process `needs_extract` in waves of 20 IDs. For each ID, run a subagent with this prompt:

```
Extract JD requirements for one job. Use `py` not `python`. Do NOT open browsers or fetch URLs.

1) Fetch job description from `jobs` table via SupabaseClient (`id`, `title`, `company_name`, `description_full`).
2) If no `description_full`, print "SKIP: <JOB_ID> - missing description" and stop.
3) Extract requirements JSON array with schema:
{"id": N, "text": "...", "type": "responsibility|experience|skill|education|other", "required": true|false}
Target 15-20 items (max 20), split compounds, merge overlaps, keep wording specific.
4) Write array to `jobs.jd_requirements` for `<JOB_ID>`.
5) Print: "EXTRACT OK | <JOB_ID> | <count> requirements".
```

After each completed extraction:
- Add ID to `job_ids_extracted`.
- Move ID from `job_ids_needs_extract` to `job_ids_ready`.
- Persist checkpoint immediately.

## Step 4: Grade Ready Jobs

Set `GRADE_JOBS_PER_SUBAGENT=3`.

Process `job_ids_ready` minus `job_ids_graded` in chunks of 3 IDs.

Each grading subagent prompt:

```
Grade JD requirements for a batch of up to 3 jobs. Use `py` not `python`. Do NOT open browsers or fetch URLs.

1) Run: py scripts/jd_grade_helper.py fetch-batch --ids <JOB_ID_1,JOB_ID_2,JOB_ID_3>
2) If it fails, print "SKIP_BATCH: <JOB_IDS> - <error>" and stop.
3) Grade every job in the fetched batch.
   - Grade each job independently; never reuse evidence, conclusions, or requirement interpretations across jobs.
4) Output one JSON object matching EXPECTED OUTPUT:
   {
     "results": [
       {
         "job_id": "<uuid>",
         "grades": [...],
         "industry_fit": "strong|moderate|weak",
         "industry_overlap": [],
         "company_domain": [],
         "summary": "..."
       }
     ]
   }
5) Save JSON to _tmp_grade_batch_<token>.json
6) Run: py scripts/jd_grade_helper.py write-batch --model sonnet-compact --input _tmp_grade_batch_<token>.json
7) The write-batch output prints:
   - success_ids=[...]
   - failed_ids=[{"job_id":"...","reason":"..."}]
```

Checkpoint update rules (mandatory):
- Add each ID from `success_ids` to `job_ids_graded`, then persist checkpoint immediately.
- Do NOT mark failed IDs as graded.
- For each failed ID, run immediate single-job fallback:
  1) `py scripts/jd_grade_helper.py fetch <JOB_ID>`
  2) Produce single-job JSON output
  3) `py scripts/jd_grade_helper.py write <JOB_ID> --model sonnet-compact --input _tmp_grade_<first8>.json`
- If fallback succeeds, add that ID to `job_ids_graded` and persist.
- If fallback fails, append failure entry:
  `{job_id, step: "grade", reason: "batch failed; fallback failed: <reason>"}`
  then persist.

If a whole batch fails before `write-batch` runs:
- Append one failure per job in the chunk with `step=grade` and the batch error reason.
- Persist checkpoint immediately.

## Step 5: Final Summary

Print a table:

```
Company              | Title                | Cov% | Ind. | Verdict
---------------------|----------------------|------|------|---------------
Acme Corp            | Strategy Lead        |  78% | S    | pursue
```

Then print failures:

```
Failures (N):
  - <job_id> (step): reason
```

Then print counts:
- graded
- extracted
- skipped (no description)
- failed

Set checkpoint `status=complete`, write once, then delete `tmp_jd_batch_checkpoint.json`.

## Step 6: Clean Up Temp Files

Delete all temporary files created during this run:
```bash
py scripts/cleanup_temp.py --execute
```

This removes `_tmp_grade_*.json`, `_tmp_grade_batch_*.json`, checkpoint files, and any other pipeline artifacts.
