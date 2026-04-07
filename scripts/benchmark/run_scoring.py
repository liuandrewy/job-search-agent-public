"""Resume-to-job scoring benchmark harness.

Runs the exact production scoring prompt across multiple LLM providers
and saves per-model results for comparison.

Usage:
    python -m scripts.benchmark.run_scoring --models claude-opus,gemini-flash
    python -m scripts.benchmark.run_scoring --models claude-sonnet --limit 10
    python -m scripts.benchmark.run_scoring --models claude-opus --jobs benchmarks/benchmark_jobs.json
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# Allow imports from project root
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from scripts.benchmark.providers import get_provider, list_available

# ---------------------------------------------------------------------------
# Scoring system prompt — copied verbatim from
# dashboard/src/app/api/resume-match/run/route.ts lines 29-149
# CUSTOMIZE: Replace the career-specific calibration examples and rubric
# details below with your own career details
# ---------------------------------------------------------------------------

SCORING_SYSTEM_PROMPT = """You are a resume-to-job matching engine. Score each job for fit against the candidate profile provided in the user message.

IMPORTANT: Read the candidate's full resume carefully. Use specific details from their experience to reason about fit — don't just match keywords. Think about whether the candidate's actual background would make them competitive for this role.

Return ONLY valid JSON with this exact structure:
{
  "resume_fit_score": 7,
  "resume_fit_reasoning": "One concise paragraph covering role fit, seniority, key strength/concern, description quality.",
  "resume_skills_gap": ["Specific gap 1", "Specific gap 2"],
  "resume_role_fit": 8,
  "resume_seniority_fit": 7,
  "resume_industry_fit": 6,
  "resume_skills_fit": 7,
  "resume_likelihood_score": 6,
  "resume_description_quality": "full",
  "resume_seniority_match": "match",
  "resume_salary_available": false
}

SCORING RUBRIC:

Overall score (resume_fit_score): 1-10 composite. Should roughly average the four dimension scores, but use judgment — a fatal mismatch in one dimension (e.g. seniority way off) can drag the overall below the average.

Dimension scores (each 1-10):
- resume_role_fit: How well does this role's function match the target? Roles in strategy, operations, BizOps, and Chief of Staff are the core target — score these highest. Adjacent roles like program management or GM can also score well depending on the specific description. General consulting or product roles score moderately. Engineering, sales, marketing, or recruiting roles score low.
- resume_seniority_fit: Does the level match the candidate's experience? Manager and Senior Manager-level roles are ideal. Mid-level roles that are a slight step down are okay (6-7). Roles requiring 15+ years or VP/C-suite pedigree, or entry-level/associate roles, score low.
- resume_industry_fit: Does the industry/company type align? Tech and SaaS are strong fits. General enterprise tech is moderate. Government, healthcare, and non-tech industries score lower unless the role itself is highly relevant.
- resume_skills_fit: Do the required skills match? Cross-functional leadership, analytics, process design, and strategic planning are strong matches. Niche technical requirements (e.g., specific programming languages, clinical expertise) that the candidate lacks score lower.

LIKELIHOOD RUBRIC (resume_likelihood_score): 1-10 score estimating how likely the candidate is to land this role. This is independent of fit — a dream job at Stripe might be fit=9 but likelihood=5 due to competition.

Factors to consider:
- Competition intensity: Brand-name companies (FAANG, Stripe, Airbnb) attract hundreds of applicants → lower likelihood. Smaller/less-known companies → higher likelihood.
- Role specificity: Highly specific roles matching the candidate's exact background → higher likelihood. Generic roles that many people qualify for → lower likelihood.
- Resume gap severity: Minor gaps (industry) are fine. Major gaps (missing hard requirements like "5+ years healthcare") significantly lower likelihood.
- Company stage: Early-stage startups value generalists (higher likelihood). Large enterprises have rigid screening (lower likelihood).
- Posting age: Roles posted 30+ days ago may already be in late stages → slightly lower likelihood.
- Seniority alignment: Perfect seniority match → higher likelihood. Reaching up or down → lower likelihood.

Likelihood scale:
- 9-10: Very likely — niche role, strong background match, less competitive company
- 7-8: Good odds — solid match, moderate competition
- 5-6: Coin flip — competitive role or notable gaps but still plausible
- 3-4: Long shot — strong competition, missing key requirements, or brand-name company
- 1-2: Very unlikely — major mismatches, extremely competitive, or missing hard requirements

Metadata:
- resume_description_quality: "full" if description_full is present, "snippet" if only description_snippet, "none" if neither
- resume_seniority_match: "under" if the role is too junior, "match" if aligned, "over" if the role is too senior
- resume_salary_available: true if salary_text is present, false otherwise

Reasoning (resume_fit_reasoning): One concise paragraph covering:
1. Role fit — why this function matches or doesn't
2. Seniority assessment — what level signals you see
3. Key strength or concern
4. Note if description is limited or salary is missing

Skills gap (resume_skills_gap): 0-3 specific, concrete gaps. Not generic filler. Examples: "Requires 5+ years healthcare experience", "Must have Series A fundraising track record", "Python/SQL listed as hard requirements."


Scoring scale:
- 9-10: Dream job — exact target role + perfect industry/stage/level fit
- 7-8: Strong — right function, minor gaps (industry, specific tool, seniority)
- 5-6: Decent — adjacent role or right role with meaningful gaps
- 3-4: Stretch — would need significant positioning work
- 1-2: Poor — wrong function, level, or industry with no bridge

CALIBRATION GUIDANCE:
- Score each job independently on its own merits against the rubric. Do not target any particular distribution of scores.
- A job that meets the criteria for an 8 should get an 8 regardless of what other jobs scored.
- Use the full 1-10 range. If the role is a genuine dream match, score it 9-10. If it's completely wrong, score it 1-2. Don't hedge toward the middle.
- All jobs will have a description (full or snippet). Use description_full when available, otherwise description_snippet.
- Infer seniority from: title keywords (Director, Senior, Lead, VP, Manager, etc.), years-of-experience requirements in the description, reporting structure, and scope of responsibilities.
- Infer compensation fit from: salary_text field if present, otherwise from seniority level and company stage/size. Note when salary data is missing.
- Skills gap should list 0-3 specific gaps (not generic filler).

WORKED EXAMPLE — this is how you should reason through each job:

Job: "Senior Manager, Strategy & Operations" at Stripe (Remote)
search_track: strategy_ops

Reasoning process: This role leads cross-functional strategic initiatives for the payments org, requires 6-10 years experience, involves partnering with engineering and finance leadership, and focuses on market analysis and operational efficiency. The candidate's consulting background maps directly to the strategic analysis requirements. Their startup ops experience demonstrates the operational execution the role needs. Seniority is a strong match for the candidate's range. Fintech is adjacent to their SaaS experience.

Output:
- resume_fit_score: 9
- resume_role_fit: 10 (core S&O function)
- resume_seniority_fit: 9 (Senior Manager, 6-10 yrs aligns well)
- resume_industry_fit: 7 (fintech is adjacent to SaaS)
- resume_skills_fit: 8 (cross-functional leadership + analytics match; minor gap in fintech domain)
- resume_fit_reasoning: "Excellent match. Core S&O function at a top-tier fintech. Seniority aligns well. Cross-functional leadership and analytics map directly. Remote US."
- resume_skills_gap: ["No direct fintech/payments industry experience"]

CALIBRATION EXAMPLES (fit / likelihood):

Strategy & Ops track:
- "Senior Manager, Strategy & Operations" at Stripe (Remote) → fit=9, likelihood=5 (dream role but extremely competitive)
- "BizOps Manager" at a Series B startup → fit=8, likelihood=8 (strong match, less competition)
- "BizOps Associate" at a seed startup → fit=4, likelihood=3 (too junior + overqualified)
- "VP, Corporate Strategy" requiring 20+ years → fit=3, likelihood=2 (too senior + missing pedigree)
- "Sales Operations Analyst" → fit=2, likelihood=2 (wrong function + too junior)

TRACK-SPECIFIC GUIDANCE:

Check the job's search_track field and apply the appropriate lens:

If search_track = "strategy_ops" (default):
Use the standard rubric above as-is. This is the core target profile.

If search_track = "pm_agent_builder":
Adjust your evaluation with these modifications:
- resume_role_fit: Score higher for PM roles at AI/agent companies, roles about building/managing AI agent products or platforms. Score moderate for general PM at tech companies. Score lower for Product Marketing, Product Designer, Product Analyst, pure engineering IC.
- resume_seniority_fit: The candidate does NOT have traditional PM experience. Roles requiring "5+ years PM experience" are a stretch (score 4-5). Roles that value strategic thinking over PM pedigree score higher.
- resume_industry_fit: Heavily weight AI/ML, agent-focused startups, LLM tooling companies. General SaaS/tech with AI product lines = moderate. Non-tech with no AI angle = low.
- resume_skills_fit: Weight workflow automation and technical curiosity. Traditional PM metrics (A/B testing, Amplitude, growth funnels) without AI angle = lower.
- In reasoning, note that this is a career-pivot role and flag the positioning difficulty honestly.

LOCATION NOTE: Location is pre-filtered by the pipeline. Do not penalize or reward based on location. All jobs you see have already passed the location filter."""


# ---------------------------------------------------------------------------
# User prompt builder — mirrors dashboard API logic
# ---------------------------------------------------------------------------

def build_user_prompt(
    job: dict,
    career_profile: str,
    job_profile: dict,
    feedback_prefs: str | None,
) -> str:
    """Build the user prompt for scoring a single job.

    Mirrors the logic in dashboard/src/app/api/resume-match/run/route.ts.
    """
    description = job.get('description_full') or job.get('description_snippet') or ''
    desc_truncated = description[:12000] + '...' if len(description) > 12000 else description

    prompt = f"CANDIDATE RESUME:\n{career_profile}\n\n"

    if feedback_prefs:
        prompt += f"FEEDBACK PREFERENCES (from past match reviews — incorporate these):\n{feedback_prefs}\n\n"

    prompt += f"""JOB TO SCORE:
Title: {job['title']}
Company: {job['company_name']}
Location: {job.get('location', 'Not specified')}
Salary: {job.get('salary_text', 'Not listed')}
Department: {job.get('department', 'Not specified')}
Search Track: {job.get('search_track', 'strategy_ops')}
Source: {job.get('source', '')}
Description:
{desc_truncated}"""
    return prompt


# ---------------------------------------------------------------------------
# JSON parsing + validation
# ---------------------------------------------------------------------------

REQUIRED_FIELDS = {
    'resume_fit_score', 'resume_fit_reasoning', 'resume_skills_gap',
    'resume_role_fit', 'resume_seniority_fit', 'resume_industry_fit',
    'resume_skills_fit', 'resume_likelihood_score',
    'resume_description_quality', 'resume_seniority_match',
    'resume_salary_available',
}


def parse_score_response(raw: str) -> dict:
    """Parse and validate a scoring JSON response.

    Strips markdown fences if present, then validates the required fields.
    Raises ValueError on parse failure or invalid resume_fit_score.
    """
    text = raw.strip()
    # Strip markdown code fences
    if text.startswith('```'):
        # Remove opening fence (```json or ```)
        first_newline = text.index('\n')
        text = text[first_newline + 1:]
    if text.endswith('```'):
        text = text[:-3].rstrip()

    data = json.loads(text)

    # Validate resume_fit_score is 1-10
    score = data.get('resume_fit_score')
    if not isinstance(score, (int, float)) or not (1 <= score <= 10):
        raise ValueError(f"resume_fit_score must be 1-10, got: {score}")

    return data


# ---------------------------------------------------------------------------
# Scoring loop
# ---------------------------------------------------------------------------

def score_jobs(
    model_name: str,
    jobs: list[dict],
    career_profile: str,
    job_profile: dict,
    feedback_prefs: str | None,
) -> dict:
    """Score all jobs with a single model and return the results dict."""
    provider = get_provider(model_name)
    print(f"\n{'='*60}")
    print(f"Scoring with {model_name} (model_id: {provider.model_id})")
    print(f"{'='*60}")

    results = []
    total_latency_ms = 0
    total_tokens = {'prompt': 0, 'completion': 0, 'total': 0}
    success_count = 0
    error_count = 0

    for i, job in enumerate(jobs, 1):
        title = job.get('title', 'Unknown')
        company = job.get('company_name', 'Unknown')
        job_id = job.get('id', '')

        user_prompt = build_user_prompt(job, career_profile, job_profile, feedback_prefs)

        result_entry = {
            'job_id': job_id,
            'title': title,
            'company_name': company,
            'status': 'error',
        }

        # Try up to 2 times (initial + 1 retry on parse error)
        for attempt in range(2):
            try:
                llm_result = provider.complete(
                    system=SCORING_SYSTEM_PROMPT,
                    user=user_prompt,
                    json_mode=True,
                    temperature=0.3,
                )

                parsed = parse_score_response(llm_result.content)

                result_entry.update({
                    'status': 'scored',
                    'resume_fit_score': parsed.get('resume_fit_score'),
                    'resume_likelihood_score': parsed.get('resume_likelihood_score'),
                    'resume_role_fit': parsed.get('resume_role_fit'),
                    'resume_seniority_fit': parsed.get('resume_seniority_fit'),
                    'resume_industry_fit': parsed.get('resume_industry_fit'),
                    'resume_skills_fit': parsed.get('resume_skills_fit'),
                    'resume_fit_reasoning': parsed.get('resume_fit_reasoning'),
                    'resume_skills_gap': parsed.get('resume_skills_gap'),
                    'resume_description_quality': parsed.get('resume_description_quality'),
                    'resume_seniority_match': parsed.get('resume_seniority_match'),
                    'resume_salary_available': parsed.get('resume_salary_available'),
                    'latency_ms': llm_result.latency_ms,
                    'tokens': llm_result.usage,
                })

                total_latency_ms += llm_result.latency_ms
                total_tokens['prompt'] += llm_result.usage.get('prompt_tokens', 0)
                total_tokens['completion'] += llm_result.usage.get('completion_tokens', 0)
                total_tokens['total'] += llm_result.usage.get('total_tokens', 0)
                success_count += 1

                score = parsed.get('resume_fit_score', '?')
                latency_s = llm_result.latency_ms / 1000
                print(f"  [{model_name}] Scoring job {i}/{len(jobs)}: \"{title}\" at {company}... score={score} ({latency_s:.1f}s)")
                break  # success, no retry needed

            except Exception as e:
                if attempt == 0:
                    print(f"  [{model_name}] Job {i}/{len(jobs)}: \"{title}\" at {company}... parse error, retrying: {e}")
                    time.sleep(1)  # brief pause before retry
                else:
                    error_msg = str(e)
                    result_entry['error'] = error_msg
                    error_count += 1
                    print(f"  [{model_name}] Job {i}/{len(jobs)}: \"{title}\" at {company}... ERROR: {error_msg}")

        results.append(result_entry)

        # Sleep between calls to avoid rate limits
        if i < len(jobs):
            time.sleep(0.5)

    output = {
        'model_name': model_name,
        'model_id': provider.model_id,
        'scored_at': datetime.now(timezone.utc).isoformat(),
        'total_jobs': len(jobs),
        'successful': success_count,
        'errors': error_count,
        'total_latency_ms': total_latency_ms,
        'total_tokens': total_tokens,
        'results': results,
    }

    return output


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description='Run resume-to-job scoring benchmark across multiple LLM models.'
    )
    parser.add_argument(
        '--models',
        type=str,
        required=True,
        help='Comma-separated list of provider names (e.g. claude-opus,gemini-flash)',
    )
    parser.add_argument(
        '--jobs',
        type=str,
        default=str(PROJECT_ROOT / 'benchmarks' / 'benchmark_jobs.json'),
        help='Path to benchmark jobs JSON file (default: benchmarks/benchmark_jobs.json)',
    )
    parser.add_argument(
        '--limit',
        type=int,
        default=0,
        help='Max number of jobs to score per model (default: all)',
    )
    args = parser.parse_args()

    # Parse model names
    model_names = [m.strip() for m in args.models.split(',') if m.strip()]
    if not model_names:
        print("ERROR: No models specified. Use --models claude-opus,gemini-flash")
        sys.exit(1)

    # Check which providers have API keys configured
    available = list_available()
    for name in model_names:
        if name not in available:
            print(f"WARNING: Provider '{name}' may not have API credentials configured.")
            print(f"  Available providers with credentials: {', '.join(available) if available else 'none'}")

    # Load benchmark jobs
    jobs_path = Path(args.jobs)
    if not jobs_path.exists():
        print(f"ERROR: Benchmark file not found: {jobs_path}")
        print("Run `python -m scripts.benchmark.create_benchmark_set` first.")
        sys.exit(1)

    print(f"Loading benchmark jobs from {jobs_path}...")
    with open(jobs_path, 'r', encoding='utf-8') as f:
        benchmark_data = json.load(f)

    jobs = benchmark_data.get('jobs', [])
    career_profile = benchmark_data.get('career_profile', '')
    job_profile = benchmark_data.get('job_profile', {})
    feedback_prefs = job_profile.get('feedback_preferences') or None

    if not jobs:
        print("ERROR: No jobs found in benchmark file.")
        sys.exit(1)

    # Apply limit
    if args.limit and args.limit > 0:
        jobs = jobs[:args.limit]

    print(f"Loaded {len(jobs)} jobs for scoring")
    print(f"Career profile: {len(career_profile)} chars")
    print(f"Models to run: {', '.join(model_names)}")

    # Ensure results directory exists
    results_dir = PROJECT_ROOT / 'benchmarks' / 'results'
    results_dir.mkdir(parents=True, exist_ok=True)

    # Score with each model
    for model_name in model_names:
        try:
            output = score_jobs(model_name, jobs, career_profile, job_profile, feedback_prefs)

            # Save results
            output_path = results_dir / f'scoring_{model_name}.json'
            with open(output_path, 'w', encoding='utf-8') as f:
                json.dump(output, f, indent=2, ensure_ascii=False, default=str)

            print(f"\n  Results saved to {output_path}")
            print(f"  Scored: {output['successful']}/{output['total_jobs']} "
                  f"({output['errors']} errors)")
            avg_latency = output['total_latency_ms'] / max(output['successful'], 1)
            print(f"  Avg latency: {avg_latency:.0f}ms per job")
            print(f"  Total tokens: {output['total_tokens']}")

        except Exception as e:
            print(f"\nERROR scoring with {model_name}: {e}")
            import traceback
            traceback.print_exc()

    print("\nDone.")


if __name__ == '__main__':
    main()
