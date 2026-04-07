# JD Requirement Match (Compact v3c)
#
# Goal: Same scoring behavior as v2, but fewer tokens per run.
# Use this when scoring at scale (e.g., 500 roles).
#
# NOTE: This is a compact prompt. It intentionally omits verbose reporting and repeated explanations.
#
# --- Hard constraints ---
# CODEBASE IS READ-ONLY. Do NOT create/edit/delete repo source files. Only write to the database.
# WINDOWS UTF-8: Always use UTF-8 for file reads/prints. Always call:
#   sys.stdout.reconfigure(encoding='utf-8')
#   open(..., encoding='utf-8')
#
# Modes:
# - EXTRACT: parse JD -> jobs.jd_requirements (JSONB)
# - GRADE: grade requirements -> requirement_matches (upsert on job_id,model)
#
# Invoke:
# - EXTRACT: Read prompts/jd_requirement_match_compact.md and run EXTRACT mode. JOB_ID='<uuid>'
# - GRADE:   Read prompts/jd_requirement_match_compact.md and run GRADE mode. JOB_ID='<uuid>' MODEL='<model>'

---

## Shared Setup (DB)

```python
import sys, os, json
from datetime import datetime, timezone
from collections import Counter

sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, os.getcwd())
from src.storage.supabase_client import SupabaseClient

db = SupabaseClient()
PROMPT_VERSION = 'v3c'
```

---

## EXTRACT Mode

### 1) Fetch job

```python
JOB_ID = '<replace>'

job = db.client.table('jobs').select(
  'id,title,company_name,location,description_full,jd_requirements'
).eq('id', JOB_ID).single().execute().data

if not job:
  print(f'ERROR: No job found: {JOB_ID}')
  raise SystemExit(1)
if not job.get('description_full'):
  print(f'ERROR: No description_full for {JOB_ID} (enrich first).')
  raise SystemExit(1)
print(f"Job: {job['title']} at {job['company_name']} ({job.get('location')})")
if job.get('jd_requirements'):
  print(f"WARNING: Overwriting existing jd_requirements ({len(job['jd_requirements'])}).")
```

### 2) Extract requirements (minimal rules)

You MUST:
- Extract all distinct requirements/responsibilities/qualifications (typical 20-35; if <15, you missed things).
- Split compound bullets into separate items.
- Keep wording specific (do not generalize tools/skills).
- Deduplicate near-identical items.
- Assign `type`: `responsibility|experience|skill|education|other`.
- Assign `required`: default `true` unless explicitly preferred/nice-to-have.

Output shape:
```json
[
  {"id": 1, "text": "...", "type": "responsibility", "required": true},
  {"id": 2, "text": "...", "type": "skill", "required": false}
]
```

### 3) Write to DB

```python
# requirements = [...]
if isinstance(requirements, str):
  requirements = json.loads(requirements)
if not isinstance(requirements, list):
  raise ValueError('requirements must be a JSON array (list), not a string/object')
db.client.table('jobs').update({'jd_requirements': requirements}).eq('id', JOB_ID).execute()
print(f'EXTRACT OK: wrote {len(requirements)} requirements to jobs.jd_requirements')
```

---

## GRADE Mode

### 0) Read candidate inputs

You MUST read:
1) `career profile.md` (resume facts)
2) `prompts/candidate_preferences.md` (constraints/energy signals)

If either file is missing, stop with an error.

### 1) Fetch job + requirements

```python
JOB_ID = '<replace>'
MODEL = '<replace>'  # label only; MUST be truthful (e.g., 'sonnet' if actually Sonnet)

job = db.client.table('jobs').select(
  'id,title,company_name,location,description_full,jd_requirements'
).eq('id', JOB_ID).single().execute().data

if not job:
  print(f'ERROR: No job found: {JOB_ID}')
  raise SystemExit(1)
requirements = job.get('jd_requirements')
if isinstance(requirements, str):
  try:
    requirements = json.loads(requirements)
  except json.JSONDecodeError:
    requirements = None
if not isinstance(requirements, list) or not requirements:
  print(f'ERROR: No jd_requirements for {JOB_ID}; run EXTRACT first.')
  raise SystemExit(1)

print(f"Job: {job['title']} at {job['company_name']}")
print(f"Requirements: {len(requirements)} | Model: {MODEL}")
```

### 2) Grade rubric (compressed)

For EACH requirement, output:
```json
{"requirement_id": 1, "grade": "match", "evidence": "...", "gap_detail": null}
```

Grades:
- `strong_match`: clearly exceeds.
- `match`: clearly satisfies (direct evidence).
- `partial`: adjacent/transferable, not direct.
- `gap`: not demonstrated.

Rules:
- Be strict: do NOT inflate adjacent experience into `match`.
- Evidence MUST cite resume specifics (company/role/years/outcomes). No fluff.
- `evidence` and `gap_detail` are ONE sentence max each.
- `gap_detail` is required for `partial` and `gap`.
- People management cap: candidate has ~1 year direct people management (9 dispatchers). Requirements for 2+ years people management => `partial` at best.
- Required gaps matter: call out when a `gap`/`partial` maps to a required item.

### 3) Industry fit (compressed, critical rules)

Candidate sectors are ONLY:
- logistics/trucking
- management consulting

AI-native is NOT an industry. Classify companies by real domain.

Compute:
- `company_domain`: list of sectors for the company.
- `industry_overlap`: overlap/adjacent candidate sectors.
- `industry_fit`: `strong` / `moderate` / `weak` (informational only, no score adjustment)

### 4) Compute coverage + summary (compact)

Coverage formula:
- `raw = (strong*1.0 + match*0.75 + partial*0.4) / total * 100`
- `coverage = clamp(0..100, round(raw))`

Summary format (exact 5 bullets):
```
- **Fit:** [strong/solid/mixed/weak] at [XX]% coverage
- **Industry:** [industry_fit] - [one sentence overlap/no overlap]
- **Top strengths:** [1-2]
- **Key gaps:** [1-2, flag if required] or "None"
- **Verdict:** [pursue aggressively / pursue with positioning / consider carefully / likely skip]
```

### 5) Write to DB (upsert)

```python
# grades = [...]

grade_counts = Counter(g['grade'] for g in grades)
strong_match_count = grade_counts.get('strong_match', 0)
match_count = grade_counts.get('match', 0)
partial_count = grade_counts.get('partial', 0)
gap_count = grade_counts.get('gap', 0)
total = len(grades)

raw = ((strong_match_count * 1.0) + (match_count * 0.75) + (partial_count * 0.4) + (gap_count * 0.0)) / total * 100
coverage = max(0, min(100, round(raw)))

db.client.table('requirement_matches').upsert({
  'job_id': JOB_ID,
  'model': MODEL,
  'grades': grades,
  'summary': summary_text,
  'strong_match_count': strong_match_count,
  'match_count': match_count,
  'partial_count': partial_count,
  'gap_count': gap_count,
  'industry_fit': industry_fit,
  'industry_overlap': industry_overlap,
  'company_domain': company_domain,
  'scored_at': datetime.now(timezone.utc).isoformat(),
  'prompt_version': PROMPT_VERSION,
}, on_conflict='job_id,model').execute()

print(f'GRADE OK: coverage={coverage}% raw={raw:.1f}% model={MODEL}')
```

---

## Quality checklist (short)

- EXTRACT: `len(requirements) >= 15`, compounds split, no dupes.
- GRADE: 1 grade per requirement_id, strict evidence, required gaps flagged, industry fields filled.
