<!-- CUSTOMIZE: Replace the example calibration details and candidate-specific grading rules below with your own career details -->

# JD Requirement Match

> **CODEBASE IS READ-ONLY.** Do NOT create, edit, or delete any source code files. The only files you may write are temporary JSON files for debugging. If you encounter a bug, note it in the summary and move on.

> **WINDOWS UTF-8 ENCODING.** Job descriptions contain Unicode characters (em dashes, smart quotes, non-breaking hyphens, etc.) that break Python's default `cp1252` encoding on Windows. **All `open()` calls must use `encoding='utf-8'`** and any script that prints to stdout should start with `sys.stdout.reconfigure(encoding='utf-8')`. All code snippets in this file already include these fixes — do not remove them.

> **AUTONOMOUS EXECUTION.** Run the requested mode from start to finish without pausing to ask the user for confirmation. Do not stop to ask "should I continue?" or any variation. The ONLY reasons to stop are: (1) unrecoverable error, (2) rate limit / credit limit, or (3) the work is complete.

This prompt extracts requirements from job descriptions and grades them against the candidate's resume. It has two modes: **EXTRACT** (parse JD into structured requirements) and **GRADE** (evaluate each requirement against resume).

---

## How to Invoke

**EXTRACT mode** (run once per job — extracts requirements from the JD):
```
Read prompts/jd_requirement_match.md and run EXTRACT mode. JOB_ID='<uuid>'
```

**GRADE mode** (run per model — grades extracted requirements against resume):
```
Read prompts/jd_requirement_match.md and run GRADE mode. JOB_ID='<uuid>' MODEL='sonnet'
```

The MODEL parameter should be the model name as-is (e.g., `'sonnet'`, `'opus'`, `'haiku'`). This value is recorded in the database for cross-model comparison.

---

## DB Access Pattern

All database operations use the project's SupabaseClient. Every script block begins with:

```python
import sys, os, json
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, os.getcwd())
from src.storage.supabase_client import SupabaseClient

db = SupabaseClient()
```

---

## EXTRACT Mode

Extract every distinct requirement, responsibility, and qualification from a job description and store them as structured JSONB on the `jobs` table.

### Step 1: Fetch the Job

```python
import sys, os, json
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, os.getcwd())
from src.storage.supabase_client import SupabaseClient

db = SupabaseClient()

JOB_ID = '<replace with actual job ID>'

result = db.client.table('jobs').select(
    'id, title, company_name, location, description_full, jd_requirements'
).eq('id', JOB_ID).single().execute()

job = result.data
if not job:
    print(f"ERROR: No job found with ID {JOB_ID}")
    sys.exit(1)

if not job.get('description_full'):
    print(f"ERROR: Job {JOB_ID} has no description_full. Run enrichment first.")
    sys.exit(1)

print(f"Job: {job['title']} at {job['company_name']}")
print(f"Location: {job['location']}")
print(f"Description length: {len(job['description_full'])} chars")

if job.get('jd_requirements'):
    print(f"\nWARNING: This job already has {len(job['jd_requirements'])} extracted requirements.")
    print("Re-extracting will overwrite them. Proceeding...")
```

### Step 2: Read the Full Description

Read `job['description_full']` in its entirety. This is the source material for extraction.

### Step 3: Extract Requirements

Analyze the full job description and extract every distinct requirement, responsibility, and qualification. Follow these rules:

**Extraction rules:**
1. **Be selective, not exhaustive.** Capture requirements that would meaningfully DIFFERENTIATE candidates. Ask: "Would two otherwise-qualified candidates score differently on this item?" If no, drop it. Target 14-18 items. Merge overlapping bullets. Cap at 20 — if you have more, merge until at or below 20.
2. **Split only when parts would grade differently.** "5+ years in strategy AND experience in financial modeling" → split (different skills). "Bias toward action and willingness to get hands dirty" → do NOT split (both boilerplate, drop both). Do not split just because text contains "and", "or", or semicolons.
3. **Preserve specificity.** Keep requirement text close to original wording. Do not over-generalize. "Experience with Salesforce and HubSpot" stays as-is; do not abstract to "CRM experience."
4. **Deduplicate.** If the same requirement appears in both "Responsibilities" and "Qualifications" sections, keep one copy — prefer the more specific wording.
5. **Drop generic soft skills aggressively.** These ALWAYS grade as match and add zero signal. Drop them all:
   - "bias toward action", "moves with urgency", "moves deliberately and with speed"
   - "strong communication skills", "excellent written and verbal communication"
   - "team player", "collaborative", "works well with others"
   - "ownership mentality", "takes initiative", "self-starter"
   - "works well in ambiguity", "comfortable with uncertainty", "thrives in fast-paced environments"
   - "willingness to get hands dirty", "rolls up sleeves"
   - "openness to feedback", "growth mindset", "intellectually curious"
   - "desire for responsibility", "passionate about [mission]"
   - "attention to detail", "organized", "reliable"
   - "commitment to DEI", "values diversity", non-discrimination statements
   **Exception:** Keep a soft skill ONLY if it has a specific, measurable threshold (e.g., "8+ years of cross-functional leadership" — the years make it a hard filter).
6. **Merge overlapping requirements aggressively.** If two bullets test the same underlying skill/experience and a grader would give them the same grade, they MUST be merged. Common overlaps:
   - "4+ years management experience" + "led and motivated a team" → merge into year-threshold version
   - "Set regional growth targets" + "Own business outcomes for a region" → same thing, keep one
   - "Strong communication" + "communicate with executives" → merge into the specific one
7. **Cap at 20 requirements.** This is strict. If you exceed 20, merge further — you are not merging aggressively enough.
8. **Preserve hard constraints explicitly.** Keep travel %, in-office cadence, work authorization, clearance, relocation, and geography requirements as separate items (usually `type="other"`).
9. **Drop legal/compliance boilerplate sections entirely.** Most JDs end with EEO statements, non-discrimination policies, accommodation notices, or DEI commitments. These are NOT hiring criteria. Do not extract from sections marked "Our Commitment to Diversity", "Equal Opportunity Employer", "Statement of Non-Discrimination", "Notice to Applicants", etc.
10. **Bachelor's degree: drop for senior roles.** If the role requires 8+ years of experience, a bachelor's degree is universal and adds no signal. Drop it. Keep MBA/Masters if listed as preferred.

**Classification — `type` field:**
- `responsibility` — What the person will do day-to-day (action verbs: "lead", "build", "manage", "own")
- `experience` — Years of experience or prior domain/role requirements ("5+ years in...", "background in...")
- `skill` — Specific tools, methods, or capabilities ("SQL proficiency", "financial modeling", "cross-functional communication")
- `education` — Degrees, certifications, or formal credentials ("MBA", "PMP", "Bachelor's degree")
- `other` — Location requirements, travel, clearance, or anything that doesn't fit above

**Classification — `required` field:**
- `true` — Explicitly required or stated as a core qualification. Default to `true` if ambiguous.
- `false` — Explicitly marked as preferred, nice-to-have, bonus, or "ideally"

**Output shape** — an array of objects, each with a sequential `id` starting at 1:
```json
[
  {"id": 1, "text": "5+ years in strategy and operations", "type": "experience", "required": true},
  {"id": 2, "text": "MBA or equivalent preferred", "type": "education", "required": false},
  {"id": 3, "text": "Own the quarterly business review process end-to-end", "type": "responsibility", "required": true}
]
```

### Step 4: Write to Database

```python
import sys, os, json
from datetime import datetime, timezone
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, os.getcwd())
from src.storage.supabase_client import SupabaseClient

db = SupabaseClient()

# requirements = <the extracted array from Step 3>

db.client.table('jobs').update({
    'jd_requirements': requirements
}).eq('id', JOB_ID).execute()

print(f"\nWrote {len(requirements)} requirements to jobs.jd_requirements for {JOB_ID}")
```

### Step 5: Print Summary

After writing, print a formatted summary:

```
=== EXTRACT COMPLETE ===
Job: [title] at [company_name]
Total requirements extracted: [N]

By type:
  responsibility: [n]
  experience:     [n]
  skill:          [n]
  education:      [n]
  other:          [n]

Required vs Optional:
  Required:  [n]
  Optional:  [n]

Sample requirements:
  1. [text] (type, required)
  2. [text] (type, required)
  3. [text] (type, optional)
  ...first 5 items...
```

---

## GRADE Mode

Grade each extracted requirement against the candidate's resume and preferences. Writes results to the `requirement_matches` table.

### Step 1: Read Candidate Inputs

Read **both** of these files before proceeding:

1. **`career profile.md`** (project root) — The candidate's resume. Internalize experience, skills, target roles, and career narrative.
2. **`prompts/candidate_preferences.md`** (prompts folder) — The candidate's work style preferences, energy patterns, and constraints.

**Both files are required.** If either is missing, print an error and stop.

### Step 2: Fetch Job and Requirements

```python
import sys, os, json
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, os.getcwd())
from src.storage.supabase_client import SupabaseClient

db = SupabaseClient()

JOB_ID = '<replace with actual job ID>'
MODEL = '<replace with model name>'  # e.g., 'sonnet', 'opus', 'haiku'

result = db.client.table('jobs').select(
    'id, title, company_name, location, description_full, jd_requirements'
).eq('id', JOB_ID).single().execute()

job = result.data
if not job:
    print(f"ERROR: No job found with ID {JOB_ID}")
    sys.exit(1)

requirements = job.get('jd_requirements')
if not requirements:
    print(f"ERROR: Job {JOB_ID} has no extracted requirements.")
    print("Run EXTRACT mode first: Read prompts/jd_requirement_match.md and run EXTRACT mode. JOB_ID='" + JOB_ID + "'")
    sys.exit(1)

print(f"Job: {job['title']} at {job['company_name']}")
print(f"Requirements to grade: {len(requirements)}")
print(f"Model: {MODEL}")
```

### Step 3: Grade Each Requirement

For each requirement in `jd_requirements`, evaluate against the candidate's resume using this rubric:

**Grading rubric:**

| Grade | Meaning | When to use | NOT this |
|-------|---------|-------------|----------|
| `strong_match` | Resume **exceeds** what's asked | Candidate has deeper/broader experience than required. Multiple independent data points confirm this. A hiring manager would say "overqualified for this specific ask." | NOT "has done something vaguely similar" — that's `partial`. NOT "has adjacent experience" — that's `partial`. |
| `match` | Resume **clearly satisfies** this | Candidate has actually done this or an extremely close equivalent. Evidence is direct and unambiguous. | NOT "could probably do this" — that's `partial`. NOT "has the meta-skill that transfers" — that's `partial`. |
| `partial` | **Adjacent/related** experience, not exact | Candidate has the meta-skill or a related version, but hasn't applied it in this exact context. **This is the default when evidence is not crystal clear.** When in doubt between `match` and `partial`, choose `partial`. | |
| `gap` | Resume **doesn't demonstrate** this | No relevant experience found. Don't stretch or infer — if the resume doesn't mention it, it's a gap. | NOT "could learn it" — that's still a gap. |

**Calibration note:** A well-calibrated grading of a typical candidate yields roughly: 10-20% strong_match, 25-35% match, 25-35% partial, 15-25% gap. If your output has >40% strong_match, you are almost certainly being too generous — stop and re-examine each strong_match.

**Calibration examples (study these before grading):**

- **"5+ years of people management experience"** → `partial`. Resume shows 1.5 years managing a team of 6 at GrowthCo. Real management but short of 5 years. WHY NOT match: 1.5 years is not 5 years.
- **"Experience with Salesforce or HubSpot CRM"** → `gap`. Resume mentions no CRM platform. WHY NOT partial: No CRM experience at all.
- **"Cross-functional project management with 3+ stakeholder groups"** → `strong_match`. At GrowthCo: product, sales, engineering, finance. At McKinsey: client teams, IT, business, execs. Multiple roles, companies. WHY strong_match: Two independent companies, 4+ groups each.
- **"Experience in a fast-paced startup environment"** → `match`. 3 years at GrowthCo across two roles. WHY NOT strong_match: One startup satisfies but doesn't exceed.

**Grading rules:**
1. **Think before grading.** Write 1-2 sentences of reasoning for every grade, referencing specific resume facts. The `reasoning` field comes BEFORE the `grade` field in the output. No reasoning = invalid.
2. **Be honest, not generous.** A `match` requires clear, direct evidence. Do not inflate adjacent experience to `match` — that's what `partial` is for. When in doubt, downgrade.
3. **Explain gaps constructively.** For `gap` and `partial` grades, explain what's missing AND suggest positioning angles where possible.
4. **Consider the `required` flag.** A `gap` on a required item is much more significant than a `gap` on an optional item. Call this out in gap_detail.
5. **Grade responsibilities against demonstrated outcomes.** "Own the QBR process" is a `match` if the resume shows building/owning similar review processes, even if not called "QBR."
6. **Skip evidence for strong_match and match** — set `evidence` to `null`. Only write `evidence` for `partial` grades (to explain positioning). For `gap` grades, only write `gap_detail`. One sentence max per field.
7. **People management: limited.** The candidate has ~1.5 years of direct people management (team of 6 at GrowthCo). Do not inflate this. Requirements asking for 3+ years of people management should be graded `partial` at best.
8. **Location requirements:** If the role requires physical presence (in-office, hybrid) in a city that is NOT the candidate's home city, grade as `gap`. Update this rule with your actual location.
9. **No invented evidence.** Use only facts present in `career profile.md`, `candidate_preferences.md`, and the JD. If evidence is uncertain, downgrade to `partial` or `gap`.
10. **One grade per requirement ID.** Grade every `requirement_id` exactly once, with no duplicates or omissions.
11. **Self-review.** After grading all requirements, review your strong_match grades. For each, ask: "Does the resume provide MULTIPLE INDEPENDENT data points that EXCEED this?" If not, downgrade. If strong_match is >40% of total, re-examine.

**Output shape for each grade:**

For `strong_match` and `match` grades — reasoning required, evidence is null:
```json
{
  "requirement_id": 1,
  "reasoning": "At GrowthCo, led cross-functional programs spanning 4 teams over 2+ years. At McKinsey, managed multi-stakeholder client engagements. Multiple independent data points.",
  "grade": "strong_match",
  "evidence": null,
  "gap_detail": null
}
```

For `partial` grades — reasoning required, evidence explains positioning, gap_detail required:
```json
{
  "requirement_id": 5,
  "reasoning": "Built pricing models at McKinsey for consulting clients but never owned product/GTM pricing directly.",
  "grade": "partial",
  "evidence": "Built pricing models in consulting but no direct product/GTM pricing experience.",
  "gap_detail": "Position consulting pricing analysis as natural extension to product pricing."
}
```

For `gap` grades — reasoning required, gap_detail explains the gap:
```json
{
  "requirement_id": 8,
  "reasoning": "Resume contains no mention of payments, fintech, or financial services experience.",
  "grade": "gap",
  "evidence": null,
  "gap_detail": "No payments/fintech domain experience — genuine blocker if required."
}
```

### Step 3.5: Assess Industry Fit

After grading all requirements, evaluate how well the candidate's industry background aligns with the company's domain. This is separate from the requirement checklist — it captures the "does this person get our world?" signal that recruiters weight heavily during screening.

**Identify two things:**

1. **`company_domain`** — The industries/verticals the company operates in. Derive from the JD and company name (e.g., `["last-mile delivery", "marketplace logistics"]` for DoorDash, `["real estate", "proptech", "property management"]` for EliseAI).

2. **`industry_overlap`** — The industries/verticals from the candidate's resume that overlap with or are adjacent to the company's domain. Only include genuinely relevant experience (e.g., `["trucking/logistics", "supply chain", "marketplace ops"]` for a logistics company). Empty array `[]` if no overlap.

**Then assign `industry_fit`:**

| Value | Adjustment | Meaning |
|-------|-----------|---------|
| `strong` | Same broad sector. Match at the sector level, not the sub-vertical. Trucking, last-mile delivery, freight, and supply chain are ALL logistics. SaaS CRM and SaaS HR are both SaaS. Don't split hairs between sub-verticals within the same sector. |
| `moderate` | Adjacent sector with clear transferable context — e.g., consulting for enterprise clients when applying to enterprise SaaS, or fintech experience for a payments company. |
| `weak` | No meaningful sector overlap. The candidate's career history is in unrelated industries. A recruiter scanning the resume would see no domain thread connecting to this company. |

**Critical rule — "AI-native" is not an industry:**
A company that uses AI as a tool within another industry belongs to that industry, not to "AI." Only classify a company as being in the "AI industry" if its core product IS AI infrastructure, models, or developer tools (e.g., OpenAI, Anthropic, NVIDIA). Do not treat "both companies use AI" as industry overlap — that's like saying "both companies use Excel" is a sector match.

The candidate's industry experience is: **SaaS and management consulting.** Brief stints at other companies were too short to count as industry experience. Update this with your actual industry background.

**Be factual:** Base the judgment on actual career history, not potential. "Could learn the industry" is not industry fit — it's a gap.

### Step 4: Compute Counts and Coverage

```python
from collections import Counter

grade_counts = Counter(g['grade'] for g in grades)

strong_match_count = grade_counts.get('strong_match', 0)
match_count = grade_counts.get('match', 0)
partial_count = grade_counts.get('partial', 0)
gap_count = grade_counts.get('gap', 0)
total = len(grades)

# Coverage score: weighted percentage (no industry adjustment)
raw_coverage = (
    (strong_match_count * 1.0) +
    (match_count * 0.75) +
    (partial_count * 0.4) +
    (gap_count * 0.0)
) / total * 100

coverage = max(0, min(100, round(raw_coverage)))

print(f"\nCoverage: {coverage}%")
print(f"  Industry fit: {industry_fit}")
print(f"  Company domain: {company_domain}")
print(f"  Resume overlap: {industry_overlap}")
print(f"  Strong Match: {strong_match_count}")
print(f"  Match:        {match_count}")
print(f"  Partial:      {partial_count}")
print(f"  Gap:          {gap_count}")
```

### Step 5: Build Summary Text

Write a bullet-point summary using exactly this structure:

```
- **Fit:** [strong/solid/mixed/weak] at [XX]% coverage
- **Industry:** [industry_fit] — [one sentence: what overlaps and what doesn't]
- **Top strengths:** [1-2 strongest match areas in plain language]
- **Key gaps:** [1-2 biggest concerns, flag if required] — or "None" if no required gaps
- **Verdict:** [pursue aggressively / pursue with positioning / consider carefully / likely skip]
```

Example:
```
- **Fit:** Solid at 78% coverage
- **Industry:** weak — no real estate/proptech thread; resume reads as generalist to this recruiter
- **Top strengths:** Cross-functional program management, data-driven decision making
- **Key gaps:** Fintech domain knowledge (required), payments infrastructure (required)
- **Verdict:** Pursue with targeted positioning on domain gaps
```

### Step 6: Write to Database

```python
import sys, os, json
from datetime import datetime, timezone
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, os.getcwd())
from src.storage.supabase_client import SupabaseClient

db = SupabaseClient()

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
    'prompt_version': 'v2'
}, on_conflict='job_id,model').execute()

print(f"\nWrote grades to requirement_matches for job={JOB_ID}, model={MODEL}")
```

### Step 7: Print Formatted Results

Print a comparison table grouped by actionability. This is the primary output the user reads.

```
=== GRADE COMPLETE ===
Job: [title] at [company_name]
Model: [MODEL]
Coverage: [XX]% (raw [YY]% + [±Z]% industry)
Industry fit: [industry_fit] | Domain: [company_domain] | Overlap: [industry_overlap]

--- STRENGTHS (strong_match + match): [N] of [total] ---
  [req_id]. [requirement text]
     Grade: strong_match | Evidence: [evidence]
  [req_id]. [requirement text]
     Grade: match | Evidence: [evidence]
  ...

--- POSITION AROUND (partial): [N] of [total] ---
  [req_id]. [requirement text] [REQUIRED]
     Grade: partial
     Evidence: [evidence]
     Gap detail: [gap_detail]
  ...

--- GAPS: [N] of [total] ---
  [req_id]. [requirement text] [REQUIRED] *** REQUIRED GAP ***
     Grade: gap
     Gap detail: [gap_detail]
  [req_id]. [requirement text] (nice-to-have)
     Grade: gap
     Gap detail: [gap_detail]
  ...

--- SUMMARY ---
[summary_text]

Required gaps: [count of gaps where requirement.required == true]
Optional gaps: [count of gaps where requirement.required == false]
```

When printing gaps, highlight required gaps prominently (e.g., `*** REQUIRED GAP ***` marker). These are the items most likely to block candidacy.

To match requirement IDs back to their `required` flag, look up each graded requirement_id in the original `jd_requirements` array:

```python
req_lookup = {r['id']: r for r in requirements}

for g in grades:
    req = req_lookup[g['requirement_id']]
    is_required = req['required']
    # Use is_required to format output
```

---

## Quality Checklist

Before finishing either mode, verify:

**EXTRACT mode:**
- [ ] 14-18 requirements extracted, never exceeding 20 (if over 20, merge until at or below)
- [ ] No generic soft skills (bias toward action, communication, team player, ambiguity, etc.)
- [ ] No legal/EEO/DEI boilerplate from disclaimer sections
- [ ] No bachelor's degree for senior roles (8+ years experience)
- [ ] Overlapping requirements merged (e.g., "4+ years management" + "led a team" = one item)
- [ ] Each item has a sequential `id`, meaningful `text`, valid `type`, and `required` flag
- [ ] Every item would plausibly differentiate two qualified candidates
- [ ] Written to `jobs.jd_requirements` successfully

**GRADE mode:**
- [ ] Every requirement in `jd_requirements` has a corresponding grade
- [ ] Grades cover each `requirement_id` exactly once (no duplicates, no missing IDs)
- [ ] `strong_match` and `match` grades have `evidence` set to `null`
- [ ] `partial` grades have `evidence` explaining positioning and `gap_detail` with suggestions
- [ ] `gap` grades have `gap_detail` explaining the gap
- [ ] Industry fit assessed: `industry_fit`, `industry_overlap`, `company_domain` all populated
- [ ] Coverage score is computed with industry adjustment and printed
- [ ] Summary text captures strengths, gaps, industry, and recommendation
- [ ] Written to `requirement_matches` table successfully (including industry fields)
- [ ] Formatted output groups by actionability (Strengths / Position Around / Gaps)
- [ ] No evidence or gap_detail text invents facts absent from resume/preferences/JD
