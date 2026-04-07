# JD Requirement Match — Implementation Plan

## Context

After resume match scoring identifies high-fit jobs (score >= 7), you want a deeper analysis that extracts every individual requirement from the JD and grades it against your resume. This lets you:
- See exactly where you're strong and where the gaps are before applying
- Filter out jobs with blocker-level gaps
- Compare how Haiku, Sonnet, and Opus evaluate the same requirements

**Two-phase workflow:**
1. **Extract** (once per job, Opus): Extract canonical requirements from the JD → store on `jobs.jd_requirements`
2. **Grade** (per model): Grade that fixed requirement list against your resume → store on `requirement_matches`

This enables true apples-to-apples cross-model comparison since all models grade the same requirements.

**Prompt style:** Template file at `prompts/jd_requirement_match.md`. Dashboard copies a one-liner like `Read prompts/jd_requirement_match.md and execute it. JOB_ID='abc123' MODEL='sonnet'`.

---

## Learnings from Test Run (3 jobs: Fleetio, DoorDash, Pallet)

### Coverage score reveals what resume_fit_score hides
Weighted coverage (strong=1.0, match=0.75, partial=0.4, gap=0) / total:
- **Fleetio**: resume_fit_score=9 but coverage=55% — half the JD is pricing/GTM with no direct experience
- **DoorDash**: resume_fit_score=8, coverage=81% — consistent, strong fit confirmed
- **Pallet**: resume_fit_score=8, coverage=85% — even stronger than the 8 suggests
→ **Dashboard must show resume score vs coverage side-by-side. The delta is the key insight.**

### Gap types are not equal
- **Location/logistics** (Fleetio EST, Pallet SF/NYC) — binary constraint, not positionable
- **Domain expertise** (Fleetio pricing/payments) — real gaps, positionable with narrative
- **Credentials** (DoorDash MBA) — nice-to-have, rarely a dealbreaker
→ **Visually distinguish gap nature on the dashboard.**

### "Required gaps" > total gaps as a metric
- DoorDash: 1 gap but nice-to-have → effectively 0 blocking gaps
- Fleetio: 4 gaps, all required → 4 blocking gaps
→ **Filter and sort by required gap count, not total gap count.**

### Type filter is not useful
- Fleetio: 18/30 are `responsibility` type. Pallet: 14/28. Heavy skew.
→ **Drop type as a filter axis. Keep as a badge/label only.**

### "Partial" is the most actionable grade
- Fleetio has 13 partials — "has the meta-skill, hasn't applied it here"
→ **Group detail view by actionability: Strengths (strong+match), Position Around (partial), Gaps (gap).**

### Extraction count is right
- 26-30 requirements per JD. Compound splitting worked well.

---

## Phase 1: Supabase Migration (DONE)

### 1a. `jd_requirements` column on `jobs` — DONE

```sql
ALTER TABLE jobs ADD COLUMN jd_requirements JSONB;
```

Shape:
```json
[
  {"id": 1, "text": "5+ years in strategy and operations", "type": "experience", "required": true},
  {"id": 2, "text": "MBA or equivalent preferred", "type": "education", "required": false}
]
```

### 1b. `requirement_matches` table — DONE

```sql
CREATE TABLE requirement_matches (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id UUID NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  model TEXT NOT NULL,
  grades JSONB NOT NULL DEFAULT '[]'::jsonb,
  summary TEXT,
  strong_match_count INT NOT NULL DEFAULT 0,
  match_count INT NOT NULL DEFAULT 0,
  partial_count INT NOT NULL DEFAULT 0,
  gap_count INT NOT NULL DEFAULT 0,
  scored_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  prompt_version TEXT NOT NULL DEFAULT 'v1',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE(job_id, model)
);
CREATE INDEX idx_requirement_matches_job_id ON requirement_matches(job_id);
```

Grades JSONB shape:
```json
[
  {"requirement_id": 1, "grade": "strong_match", "evidence": "12 years across Deloitte, Kearney...", "gap_detail": null},
  {"requirement_id": 2, "grade": "gap", "evidence": null, "gap_detail": "No MBA — can position consulting + operator experience"}
]
```

---

## Phase 2: Prompt File

**File:** `prompts/jd_requirement_match.md`

Single file with two modes: `extract` and `grade`.

### Extract mode (run once per job)
- Instruction: `Read prompts/jd_requirement_match.md and run EXTRACT mode. JOB_ID='abc123'`
- Steps:
  1. Fetch job from DB by ID
  2. Read the full `description_full`
  3. Extract every distinct requirement/responsibility/qualification
  4. Split compound requirements
  5. Classify each: type + required flag
  6. Write array to `jobs.jd_requirements` column
  7. Print formatted summary

### Grade mode (run per model)
- Instruction: `Read prompts/jd_requirement_match.md and run GRADE mode. JOB_ID='abc123' MODEL='sonnet'`
- Steps:
  1. Read `career profile.md` + `prompts/candidate_preferences.md`
  2. Fetch job from DB (including `jd_requirements`)
  3. For each requirement in `jd_requirements`, grade against resume
  4. Write grades to `requirement_matches` via upsert on `(job_id, model)`
  5. Print formatted comparison table

### Grading rubric
- **strong_match**: Resume exceeds what's asked
- **match**: Resume clearly satisfies this requirement
- **partial**: Adjacent/related experience but not exact
- **gap**: Resume doesn't demonstrate this; needs positioning
- Evidence: cite specific resume items (company names, years, achievements)
- Gap detail: explain what's missing and suggest positioning angles

---

## Phase 3: TypeScript Types

**File:** `dashboard/src/lib/types.ts` — append:

```typescript
export interface JdRequirement {
  id: number
  text: string
  type: 'responsibility' | 'experience' | 'skill' | 'education' | 'other'
  required: boolean
}

export interface RequirementGrade {
  requirement_id: number
  grade: 'strong_match' | 'match' | 'partial' | 'gap'
  evidence: string | null
  gap_detail: string | null
}

export interface RequirementMatch {
  id: string
  job_id: string
  model: 'haiku' | 'sonnet' | 'opus'
  grades: RequirementGrade[]
  summary: string | null
  strong_match_count: number
  match_count: number
  partial_count: number
  gap_count: number
  scored_at: string
  prompt_version: string
}
```

Also add to `Job` interface: `jd_requirements: JdRequirement[] | null`

---

## Phase 4: Dashboard Page

**Route:** `/jd-match`

### Files to create:
```
dashboard/src/app/jd-match/
  page.tsx                         -- Main page (data fetching, layout, state)
  components/
    job-queue.tsx                   -- Table with coverage score, required gaps, model status
    requirement-detail.tsx          -- Grouped by actionability: Strengths / Position Around / Gaps
    model-comparison.tsx            -- Cross-model comparison table + consensus/disagreement summary
    grade-badge.tsx                 -- Colored badge: strong(emerald) / match(blue) / partial(amber) / gap(red)
    prompt-copy-dialog.tsx          -- Dropdown with Extract + Grade-per-model options
    coverage-score.tsx              -- Coverage % display with resume_fit_score delta
```

### page.tsx — Main Page

Data fetching:
1. Fetch jobs with `resume_fit_score >= 7`, non-hidden, non-duplicate, select light columns + `jd_requirements`
2. Fetch all `requirement_matches` rows, build `matchMap: Record<string, RequirementMatch[]>`
3. Join in memory, compute coverage scores client-side

Layout: Queue table on top → click a job → detail below.

### job-queue.tsx — Queue Table

Columns: Resume Score | Coverage % | Title | Company | Req'd Gaps | Models (H/S/O dots) | Actions

Key changes from original plan:
- **Coverage %** column: computed from grade distribution, color-coded (>80% green, 60-80% amber, <60% red)
- **Req'd Gaps** column: count of gaps on required items only (more useful than total gaps)
- **Score vs Coverage delta**: when coverage is much lower than resume score, show a warning indicator
- Sort by coverage % by default (not resume score)

Coverage formula: `(strong×1.0 + match×0.75 + partial×0.4 + gap×0) / total × 100`

### requirement-detail.tsx — Requirement Breakdown

**Grouped by actionability** (not a flat list):

**Section 1: Strengths** (strong_match + match) — collapsed by default, green header
- Shows count: "19 of 26 requirements met"
- Expandable to see full list with evidence

**Section 2: Position Around** (partial) — expanded by default, amber header
- Each row shows: requirement text, type badge, required flag, evidence, gap_detail
- Gap detail includes positioning angles — this is the most actionable section

**Section 3: Gaps** (gap) — expanded by default, red header
- Each row shows: requirement text, type badge, required flag, gap_detail
- Required gaps get a red left border + "REQUIRED" tag
- Nice-to-have gaps get a muted style

Filter toggles: All / Gaps & Partials / Required Only

When 2+ models have graded, each section shows per-model columns (comparison table within the group).

### model-comparison.tsx — Aggregate Comparison

Summary panel above the detail when 2+ models present:
- Stacked horizontal bar per model (green/blue/amber/red proportions)
- Coverage % per model side-by-side
- "Consensus gaps" — requirements all models agree are gaps
- "Disagreements" — requirements where models differ (yellow highlight, count + list)
- Summary text from each model

### coverage-score.tsx — Score Delta Display

Visual component showing:
- Resume fit score (large number, existing color scale)
- Coverage % (large number, color-coded)
- Delta indicator: if coverage < resume_score×10 by >20pts, show "⚠ Coverage gap" warning

### grade-badge.tsx

```
strong_match → bg-emerald-100 text-emerald-800, label "Strong"
match        → bg-blue-100 text-blue-800, label "Match"
partial      → bg-amber-100 text-amber-800, label "Partial"
gap          → bg-red-100 text-red-800, label "Gap"
```

### prompt-copy-dialog.tsx

Dropdown:
- "Extract Requirements" (disabled + check if already extracted)
- Divider
- "Grade with Haiku" / "Grade with Sonnet" / "Grade with Opus" (check marks on completed)
- Click copies the one-liner to clipboard
- "Copied!" feedback for 3 seconds

---

## Phase 5: Nav Update

**File:** `dashboard/src/components/nav.tsx`

Add `ListChecks` to lucide-react imports. Insert after industry-match:
```typescript
{ href: '/jd-match', label: 'JD Match', icon: ListChecks },
```

---

## Build Order — Agent Swarm Implementation

### Dependency Graph
```
types.ts + nav.tsx  (foundation — no deps, fast, do inline)
     │
     ├── prompts/jd_requirement_match.md    (independent of dashboard)
     │
     ├── grade-badge.tsx                    ─┐
     ├── coverage-score.tsx                  ├── leaf components (only need types)
     ├── prompt-copy-dialog.tsx             ─┘
     │
     ├── job-queue.tsx                      ─┐
     ├── requirement-detail.tsx              ├── content components (need types + leaf interfaces)
     ├── model-comparison.tsx               ─┘
     │
     └── page.tsx                           (orchestrator — imports everything)
```

### Step 0: Foundation (inline, fast)
Write these directly — they're tiny changes that all agents depend on:
- `dashboard/src/lib/types.ts` — append JdRequirement, RequirementGrade, RequirementMatch interfaces; add jd_requirements to Job
- `dashboard/src/components/nav.tsx` — add ListChecks import + nav item

### Step 1: Parallel Swarm (3 agents simultaneously)

**Agent A — Prompt File** (independent of dashboard)
- Write `prompts/jd_requirement_match.md`
- Both extract and grade modes
- Include Python code blocks for DB read/write
- Follow patterns from `prompts/resume_match.md`

**Agent B — Leaf Components** (3 files, no cross-deps)
- `dashboard/src/app/jd-match/components/grade-badge.tsx`
- `dashboard/src/app/jd-match/components/coverage-score.tsx`
- `dashboard/src/app/jd-match/components/prompt-copy-dialog.tsx`
- Agent receives: type definitions, color scheme, ScoringControls pattern

**Agent C — Content Components** (3 files)
- `dashboard/src/app/jd-match/components/job-queue.tsx`
- `dashboard/src/app/jd-match/components/requirement-detail.tsx`
- `dashboard/src/app/jd-match/components/model-comparison.tsx`
- Agent receives: type definitions, leaf component export signatures, tab-all-scored pattern, industry-match query pattern

### Step 2: Assembly (inline, after swarm completes)
- Write `dashboard/src/app/jd-match/page.tsx` — imports all components, data fetching, state management
- Run `cd dashboard && npm run build`
- Fix any type errors or import issues

### Why this split works
- **Agent A** writes Python prompt (zero overlap with dashboard TS)
- **Agent B** writes self-contained leaf components (export a single component each, no imports from other new files)
- **Agent C** writes content components (can be told the leaf component interfaces upfront: `<GradeBadge grade="strong_match" />`, `<CoverageScore coverage={55} resumeScore={9} />`, `<PromptCopyDialog jobId="..." .../>`)
- **page.tsx** is written last inline because it's the integration point — easier to fix imports here than coordinate across agents
- All 3 agents write to different file paths → no merge conflicts

---

## Verification

1. ~~Migration~~ — DONE (3 test jobs already have data)
2. **Prompt**: Test extract + grade cycle on a new job
3. **Dashboard**: `npm run build` passes, `/jd-match` loads, shows 3 test jobs with data
4. **Coverage scores**: Verify Fleetio shows ~55%, DoorDash ~81%, Pallet ~85%
5. **Detail view**: Click Fleetio → see 13 partials in "Position Around" section, 4 gaps in "Gaps" section
6. **End-to-end**: Extract new job → grade with 2 models → refresh → see comparison

---

## Key Files Reference

- `prompts/resume_match.md` — pattern for prompt structure (DB read/write, quality gates, UTF-8)
- `dashboard/src/app/resume-match/components/scoring-controls.tsx` — pattern for copy-CLI dropdown
- `dashboard/src/app/resume-match/components/tab-all-scored.tsx` — pattern for job queue table
- `dashboard/src/components/nav.tsx` — add nav entry
- `dashboard/src/lib/types.ts` — add TypeScript interfaces
- `dashboard/src/lib/supabase.ts` — Supabase client for dashboard queries
