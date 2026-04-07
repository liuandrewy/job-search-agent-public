# LLM Benchmark Suite — Implementation Spec

## Goal

Compare output quality across models (Claude Opus, Claude Sonnet, Gemini Flash, Gemini Pro) on the 4 LLM tasks that matter most in this project.

## Tasks to Benchmark

| # | Task | Current Model | Prompt Source | Output Type |
|---|------|---------------|---------------|-------------|
| 1 | Resume-to-job scoring | Claude Opus (manual) + Gemini 3 Flash (API) | `dashboard/src/app/api/resume-match/run/route.ts` lines 29-149 | Structured JSON (1-10 scores, reasoning, dimensions) |
| 2 | Job assessment | Gemini 2.0 Flash | `dashboard/src/app/api/jobs/assess/route.ts` lines 12-33 | Semi-structured text (%, pros, cons, angle, bottom line) |
| 3 | Cover letter generation | Gemini 2.0 Flash | `dashboard/src/app/api/auto-apply/cover-letter/route.ts` lines 5-17 | Free text (3 paragraphs, 150-250 words) |
| 4 | Preference extraction | Gemini 2.0 Flash | `dashboard/src/app/api/feedback/route.ts` lines 12-28 | Structured JSON (liked, disliked, preference_updates, score_opinion) |

## Architecture

```
scripts/benchmark/
├── __init__.py
├── providers.py              # Multi-model LLM abstraction
├── create_benchmark_set.py   # Pull stratified job sample from DB
├── run_scoring.py            # Task 1: Resume scoring harness
├── run_assessment.py         # Task 2: Job assessment harness
├── run_cover_letters.py      # Task 3: Cover letter harness
├── run_pref_extraction.py    # Task 4: Preference extraction harness
├── compare.py                # Generate comparison reports
└── gold/
    └── preference_cases.json # Gold-standard preference extraction test cases
```

```
benchmarks/                   # Output directory (gitignored)
├── benchmark_jobs.json       # The 50-job benchmark set
├── career_profile.md         # Snapshot of career profile used
├── results/
│   ├── scoring_claude-opus.json
│   ├── scoring_gemini-flash.json
│   ├── assessment_claude-opus.json
│   └── ...
└── reports/
    ├── scoring_comparison.md
    ├── assessment_comparison.md
    └── overall_summary.md
```

## File Specs

### 1. `providers.py` — Multi-Model LLM Client

**Dependencies:** `openai` (already installed), `anthropic` (needs `pip install anthropic`)

**Interface:**
```python
class LLMProvider:
    name: str           # e.g. "claude-opus", "gemini-flash"
    model_id: str       # e.g. "claude-opus-4-6", "gemini-2.0-flash"

    def complete(self, system: str, user: str, json_mode: bool = False,
                 temperature: float = 0.3, max_tokens: int = 2048) -> LLMResult

class LLMResult:
    content: str
    usage: dict         # {prompt_tokens, completion_tokens, total_tokens}
    latency_ms: int
    model: str
```

**Providers to support:**
- `ClaudeProvider` — uses `anthropic` SDK directly
  - Models: `claude-opus-4-6`, `claude-sonnet-4-5-20250929`
- `GeminiProvider` — uses `openai` SDK with Gemini's OpenAI-compatible endpoint
  - Models: `gemini-2.0-flash`, `gemini-2.5-pro-preview-06-05`
- `OpenAIProvider` — uses `openai` SDK
  - Models: `gpt-4o`, `gpt-4o-mini`

**Environment variables:**
- `ANTHROPIC_API_KEY` — for Claude
- `LLM_API_KEY` — for Gemini (existing, Google AI Studio key)
- `OPENAI_API_KEY` — for OpenAI (optional)

**Factory function:**
```python
def get_provider(name: str) -> LLMProvider
# name: "claude-opus", "claude-sonnet", "gemini-flash", "gemini-pro", "gpt-4o", "gpt-4o-mini"
```

### 2. `create_benchmark_set.py` — Benchmark Set Creator

**What it does:**
1. Connects to Supabase
2. Pulls jobs that have `description_full` and `resume_fit_score IS NOT NULL` (already scored by Claude manual)
3. Stratified sampling: ~10 per score bucket (1-2, 3-4, 5-6, 7-8, 9-10) = 50 jobs
4. Also records the existing Claude manual scores as the "reference" scores
5. Saves to `benchmarks/benchmark_jobs.json`
6. Copies `career profile.md` to `benchmarks/career_profile.md`
7. Loads job_profile (background, target_criteria, exclusion_criteria, feedback_preferences) from DB

**Output format (`benchmark_jobs.json`):**
```json
{
  "created_at": "ISO-8601",
  "career_profile": "...",
  "job_profile": { "background": "...", "target_criteria": "...", ... },
  "feedback_preferences": "...",
  "jobs": [
    {
      "id": "uuid",
      "title": "...",
      "company_name": "...",
      "location": "...",
      "description_full": "...",
      "salary_text": "...",
      "department": "...",
      "search_track": "strategy_ops",
      "source": "greenhouse_api",
      "reference_scores": {
        "resume_fit_score": 8,
        "resume_likelihood_score": 6,
        "resume_role_fit": 9,
        "resume_seniority_fit": 8,
        "resume_industry_fit": 7,
        "resume_skills_fit": 7,
        "resume_fit_reasoning": "...",
        "resume_scored_by": "claude-opus"
      }
    }
  ]
}
```

### 3. `run_scoring.py` — Resume Scoring Harness

**What it does:**
1. Loads `benchmarks/benchmark_jobs.json`
2. For each specified model, scores all 50 jobs using the EXACT same system prompt from `route.ts`
3. Rate-limit aware: sleep between calls, retry on 429
4. Saves results per model to `benchmarks/results/scoring_{model}.json`

**CLI:**
```
python -m scripts.benchmark.run_scoring --models claude-opus,gemini-flash [--jobs benchmarks/benchmark_jobs.json]
```

**System prompt:** Extracted verbatim from `dashboard/src/app/api/resume-match/run/route.ts` lines 29-149 (the `SCORING_SYSTEM_PROMPT` constant). Stored as a constant in the script.

**User prompt builder:** Same logic as `buildUserPrompt()` in route.ts — career profile + feedback preferences + job details.

**Output format (`scoring_{model}.json`):**
```json
{
  "model": "claude-opus",
  "model_id": "claude-opus-4-6",
  "scored_at": "ISO-8601",
  "total_jobs": 50,
  "total_latency_ms": 120000,
  "total_tokens": { "prompt": 500000, "completion": 50000 },
  "results": [
    {
      "job_id": "uuid",
      "resume_fit_score": 8,
      "resume_likelihood_score": 6,
      "resume_role_fit": 9,
      "resume_seniority_fit": 8,
      "resume_industry_fit": 7,
      "resume_skills_fit": 7,
      "resume_fit_reasoning": "...",
      "resume_skills_gap": ["..."],
      "resume_description_quality": "full",
      "resume_seniority_match": "match",
      "resume_salary_available": false,
      "latency_ms": 2400,
      "tokens": { "prompt": 10000, "completion": 1000 }
    }
  ]
}
```

### 4. `run_assessment.py` — Job Assessment Harness

**What it does:**
1. Loads benchmark jobs, picks 20 with highest reference scores (most likely to apply to)
2. For each model, generates assessment using ASSESS_SYSTEM_PROMPT from `route.ts`
3. Saves to `benchmarks/results/assessment_{model}.json`

**CLI:**
```
python -m scripts.benchmark.run_assessment --models claude-opus,gemini-flash [--count 20]
```

**Output format:**
```json
{
  "model": "claude-opus",
  "results": [
    {
      "job_id": "uuid",
      "title": "...",
      "company": "...",
      "assessment": "**Interview Chances: 15-25%**\n\n**What Works...",
      "latency_ms": 1800,
      "tokens": { ... }
    }
  ]
}
```

### 5. `run_cover_letters.py` — Cover Letter Harness

**What it does:**
1. Loads benchmark jobs, picks 10 highest-scored
2. For each model, generates cover letter using COVER_LETTER_PROMPT from `route.ts`
3. Saves to `benchmarks/results/cover_letter_{model}.json`

**CLI:**
```
python -m scripts.benchmark.run_cover_letters --models claude-opus,gemini-flash [--count 10]
```

### 6. `run_pref_extraction.py` — Preference Extraction Harness

**What it does:**
1. Loads gold-standard test cases from `scripts/benchmark/gold/preference_cases.json`
2. Each test case has: job_context, conversation messages, expected extracted preferences
3. For each model, runs extraction using EXTRACTION_PROMPT from `route.ts`
4. Compares output against gold standard
5. Saves to `benchmarks/results/pref_extraction_{model}.json`

**Gold standard format (`preference_cases.json`):**
```json
[
  {
    "id": "case_1",
    "description": "User thinks score is too high for a sales ops role",
    "job_context": { "title": "Sales Operations Manager", "company_name": "Acme", "resume_fit_score": 6 },
    "messages": [
      { "role": "user", "content": "This score seems high, it's basically a sales ops role" },
      { "role": "assistant", "content": "You're right — the title says 'Operations Manager' but the description is heavily sales-focused. The score should probably be lower. What specifically concerns you?" },
      { "role": "user", "content": "I don't want sales ops roles, they should always be low" }
    ],
    "expected": {
      "score_opinion": "too_high",
      "disliked": ["sales ops focus"],
      "preference_updates": ["Score sales ops roles lower (3 or below)"]
    }
  }
]
```

10 test cases covering: score too high, score too low, score accurate, industry preference, seniority preference, role type preference, mixed feedback, vague feedback, contradictory feedback, strong enthusiasm.

**CLI:**
```
python -m scripts.benchmark.run_pref_extraction --models claude-opus,gemini-flash
```

### 7. `compare.py` — Comparison Report Generator

**What it does:**
1. Loads all result files for a given task
2. Computes metrics per task type
3. Generates markdown report to `benchmarks/reports/`

**CLI:**
```
python -m scripts.benchmark.compare --task scoring    # or assessment, cover_letter, pref_extraction, all
```

**Scoring metrics:**
- **Rank correlation** (Spearman) vs reference scores — do models agree on ordering?
- **Mean absolute error** vs reference scores — how far off on average?
- **Score distribution** — histogram of 1-2/3-4/5-6/7-8/9-10 per model
- **Calibration** — does the model use the full range or cluster?
- **Dimension consistency** — does overall score roughly average dimensions? Flag where overall deviates >2 from dimension average
- **Reasoning quality flags** — count of reasoning strings <50 chars (too short) or >500 chars (too long)
- **Skills gap quality** — count of empty gaps, count of generic gaps ("could be stronger")
- **Big disagreements** — jobs where models differ by >2 points (table with both reasonings)
- **Cost** — total tokens and estimated $ per model

**Assessment metrics:**
- **Interview chance calibration** — average % given, spread
- **Specificity** — average word count, count of bullet points
- **Structural compliance** — does output contain all 5 required sections?

**Cover letter metrics:**
- **Word count** — within 150-250 range?
- **Specificity** — mentions company name? References specific JD requirements?
- **Structure** — exactly 3 paragraphs?
- **No-boilerplate check** — starts with "I am writing to express"?

**Preference extraction metrics:**
- **Precision/recall** on `score_opinion` — exact match rate
- **Preference overlap** — Jaccard similarity between extracted and gold-standard preferences
- **Hallucination rate** — preferences extracted that have no basis in the conversation

**Report format:** Markdown with tables, one file per task + one overall summary.

## Execution Order

1. `pip install anthropic` (one-time)
2. `python -m scripts.benchmark.create_benchmark_set` — creates benchmark_jobs.json
3. `python -m scripts.benchmark.run_scoring --models claude-opus,claude-sonnet,gemini-flash,gemini-pro` — ~15 min
4. `python -m scripts.benchmark.run_assessment --models claude-opus,claude-sonnet,gemini-flash,gemini-pro`
5. `python -m scripts.benchmark.run_cover_letters --models claude-opus,claude-sonnet,gemini-flash,gemini-pro`
6. `python -m scripts.benchmark.run_pref_extraction --models claude-opus,claude-sonnet,gemini-flash,gemini-pro`
7. `python -m scripts.benchmark.compare --task all`

## Environment Variables Needed

```env
ANTHROPIC_API_KEY=sk-ant-...      # For Claude models
LLM_API_KEY=...                    # For Gemini models (existing Google AI Studio key)
OPENAI_API_KEY=sk-...              # For GPT models (optional)
NEXT_PUBLIC_SUPABASE_URL=...       # Existing
SUPABASE_SERVICE_KEY=...           # Existing
```
