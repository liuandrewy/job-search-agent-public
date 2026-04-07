# CUSTOMIZE: Replace the calibration examples and candidate-specific grading
# rules in the prompt templates below with your own career details.

"""JD Grade Helper - reduces token usage when Claude Code agents grade JD requirements.

Pre-builds the scaffolding that agents currently construct from scratch each time,
saving prompt tokens per grading session.

Usage:
    # Fetch a self-contained grading prompt for a job
    python scripts/jd_grade_helper.py fetch <job_id>

    # Write grading results to the database
    python scripts/jd_grade_helper.py write <job_id> --model sonnet --input grades.json

    # Fetch a shared grading prompt for multiple jobs
    python scripts/jd_grade_helper.py fetch-batch --ids <id1,id2,id3>

    # Write multi-job grading results to the database
    python scripts/jd_grade_helper.py write-batch --model sonnet --input grades_batch.json

    # Grade a single job end-to-end with Kimi K2.5
    python scripts/jd_grade_helper.py grade <job_id>

    # Grade multiple jobs end-to-end with Kimi K2.5
    python scripts/jd_grade_helper.py grade-batch --ids <id1,id2,id3>

    # List unscored jobs eligible for grading
    python scripts/jd_grade_helper.py list --location sf_ny --triage-pass --unscored --limit 20
"""

import sys
import json
import argparse
import os
import re
from pathlib import Path
from datetime import datetime, timezone
from collections import Counter

sys.stdout.reconfigure(encoding='utf-8')

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv
load_dotenv(PROJECT_ROOT / '.env')

from src.storage.supabase_client import SupabaseClient


VALID_GRADES = {'strong_match', 'match', 'partial', 'gap'}
VALID_INDUSTRY_FIT = {'strong', 'moderate', 'weak'}
INDUSTRY_ADJ = {'strong': 0, 'moderate': 0, 'weak': 0}
MAX_BATCH_IDS = 5


def normalize_jd_requirements(raw_requirements):
    """Normalize jd_requirements from JSON array or legacy stringified JSON."""
    if not raw_requirements:
        return []

    parsed = raw_requirements
    if isinstance(raw_requirements, str):
        try:
            parsed = json.loads(raw_requirements)
        except json.JSONDecodeError:
            return []

    if not isinstance(parsed, list):
        return []

    normalized = []
    for i, req in enumerate(parsed, start=1):
        if isinstance(req, str):
            text = req.strip()
            if not text:
                continue
            normalized.append({
                'id': i,
                'text': text,
                'type': 'other',
                'required': False,
            })
            continue

        if not isinstance(req, dict):
            continue

        text = req.get('text')
        if not isinstance(text, str) or not text.strip():
            continue

        req_id = req.get('id', i)
        try:
            req_id = int(req_id)
        except (TypeError, ValueError):
            req_id = i

        req_type = req.get('type')
        if req_type not in {'responsibility', 'experience', 'skill', 'education', 'other'}:
            req_type = 'other'

        normalized.append({
            'id': req_id,
            'text': text.strip(),
            'type': req_type,
            'required': req.get('required') is True,
        })

    return normalized


def get_db():
    """Get a SupabaseClient instance."""
    return SupabaseClient()


def _read_candidate_inputs():
    """Read candidate profile and preferences once."""
    career_profile_path = PROJECT_ROOT / 'career profile.md'
    if not career_profile_path.exists():
        print(f"Error: career profile not found at {career_profile_path}", file=sys.stderr)
        sys.exit(1)
    career_profile = career_profile_path.read_text(encoding='utf-8')

    preferences_path = PROJECT_ROOT / 'prompts' / 'candidate_preferences.md'
    if not preferences_path.exists():
        print(f"Error: candidate preferences not found at {preferences_path}", file=sys.stderr)
        sys.exit(1)
    candidate_preferences = preferences_path.read_text(encoding='utf-8')
    return career_profile, candidate_preferences


def _read_json_input(input_path):
    """Read and parse JSON from stdin or file."""
    if input_path == '-':
        sys.stdin.reconfigure(encoding='utf-8')
        raw = sys.stdin.read()
    else:
        input_file = Path(input_path)
        if not input_file.exists():
            print(f"Error: input file not found: {input_path}", file=sys.stderr)
            sys.exit(1)
        raw = input_file.read_text(encoding='utf-8')

    try:
        return json.loads(raw)
    except json.JSONDecodeError as e:
        print(f"Error: invalid JSON: {e}", file=sys.stderr)
        sys.exit(1)


def _validate_grade_object(g, idx):
    """Validate one grade object and return a list of errors."""
    errors = []
    if not isinstance(g, dict):
        errors.append(f"grades[{idx}] is not an object")
        return errors
    if 'requirement_id' not in g:
        errors.append(f"grades[{idx}] missing 'requirement_id'")
    if g.get('grade') not in VALID_GRADES:
        errors.append(f"grades[{idx}] has invalid grade: {g.get('grade')}")
    if not isinstance(g.get('evidence'), (str, type(None))):
        errors.append(f"grades[{idx}] 'evidence' must be string or null")
    if not isinstance(g.get('gap_detail'), (str, type(None))):
        errors.append(f"grades[{idx}] 'gap_detail' must be string or null")
    if not isinstance(g.get('reasoning'), (str, type(None))):
        errors.append(f"grades[{idx}] 'reasoning' must be string or null")
    return errors


def _validate_industry_and_summary(item):
    """Validate industry fields and summary text."""
    errors = []

    industry_fit = item.get('industry_fit')
    if industry_fit not in VALID_INDUSTRY_FIT:
        errors.append(f"'industry_fit' must be one of {VALID_INDUSTRY_FIT}, got: {industry_fit}")

    industry_overlap = item.get('industry_overlap')
    if not isinstance(industry_overlap, list) or not all(isinstance(s, str) for s in industry_overlap):
        errors.append("'industry_overlap' must be an array of strings")

    company_domain = item.get('company_domain')
    if not isinstance(company_domain, list) or not all(isinstance(s, str) for s in company_domain):
        errors.append("'company_domain' must be an array of strings")

    summary = item.get('summary')
    if not isinstance(summary, str) or not summary.strip():
        errors.append("'summary' must be a non-empty string")

    return errors


def _format_requirements(requirements):
    """Format requirements for prompt output."""
    req_lines = []
    for req in requirements:
        req_label = 'REQUIRED' if req.get('required') else 'optional'
        req_lines.append(f"  [{req['id']}] ({req['type']}, {req_label}) {req['text']}")
    return '\n'.join(req_lines)


def _parse_ids_arg(ids_arg):
    """Parse comma-separated IDs preserving order."""
    ids = [part.strip() for part in (ids_arg or '').split(',') if part.strip()]
    if not ids:
        print("Error: --ids must include at least one job ID", file=sys.stderr)
        sys.exit(1)
    if len(ids) > MAX_BATCH_IDS:
        print(f"Error: --ids supports at most {MAX_BATCH_IDS} IDs, got {len(ids)}", file=sys.stderr)
        sys.exit(1)
    if len(set(ids)) != len(ids):
        print("Error: --ids contains duplicate values", file=sys.stderr)
        sys.exit(1)
    return ids


def _extract_json_from_response(content: str) -> dict:
    """Extract a JSON object from model output text."""
    text = (content or '').strip()
    if not text:
        raise ValueError("Could not extract valid JSON from response (empty content)")

    fence_match = re.search(r'```(?:json)?\s*\n?([\s\S]*?)\n?\s*```', text, flags=re.IGNORECASE)
    if fence_match:
        text = fence_match.group(1).strip()

    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    obj_match = re.search(r'(\{[\s\S]*\})', text)
    if obj_match:
        try:
            parsed = json.loads(obj_match.group(1))
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

    preview = text[:500].replace('\n', '\\n')
    raise ValueError(
        f"Could not extract valid JSON from response (length={len(content or '')}, preview={preview})"
    )


def _fetch_job_for_grading(db, job_id):
    """Fetch and validate one job row for grading."""
    result = db.client.table('jobs').select(
        'id, title, company_name, location, description_full, jd_requirements'
    ).eq('id', job_id).execute()

    if not result.data:
        raise ValueError(f"job {job_id} not found")

    job = dict(result.data[0])
    if not job.get('description_full'):
        raise ValueError(f"job {job_id} has no description_full")

    requirements = normalize_jd_requirements(job.get('jd_requirements'))
    if not requirements:
        raise ValueError(f"job {job_id} has no usable jd_requirements")

    job['jd_requirements'] = requirements
    return job


def _fetch_jobs_for_grading(db, job_ids):
    """Fetch and validate multiple jobs for batch grading."""
    result = db.client.table('jobs').select(
        'id, title, company_name, location, description_full, jd_requirements'
    ).in_('id', job_ids).execute()

    jobs_by_id = {job['id']: job for job in (result.data or [])}
    missing_ids = [jid for jid in job_ids if jid not in jobs_by_id]
    if missing_ids:
        raise ValueError(f"jobs not found: {', '.join(missing_ids)}")

    validation_errors = []
    ordered_jobs = []
    for jid in job_ids:
        job = dict(jobs_by_id[jid])
        if not job.get('description_full'):
            validation_errors.append(f"{jid}: missing description_full")
            continue

        requirements = normalize_jd_requirements(job.get('jd_requirements'))
        if not requirements:
            validation_errors.append(f"{jid}: missing jd_requirements")
            continue

        job['jd_requirements'] = requirements
        ordered_jobs.append(job)

    if validation_errors:
        details = '\n'.join(f"  - {err}" for err in validation_errors)
        raise ValueError(f"fetch-batch validation failed:\n{details}")

    return ordered_jobs


def _build_single_grade_prompt(job, career_profile, candidate_preferences):
    """Build a self-contained single-job grading prompt."""
    title = job['title']
    company = job['company_name']
    location = job.get('location') or 'Not specified'
    description = job['description_full']
    requirements = job['jd_requirements']
    n_reqs = len(requirements)
    requirements_text = _format_requirements(requirements)

    efficiency_note = ''
    if n_reqs > 20:
        efficiency_note = (
            f"\nNOTE: This JD has {n_reqs} requirements (>20). "
            "Some may overlap. Grade overlapping items identically and move quickly.\n"
        )

    return f"""================================================================
JD GRADE - {title} at {company}
================================================================

RUBRIC
------
Grade each requirement against the candidate's resume. Think before grading — write your reasoning FIRST, then assign the grade.

  strong_match - Resume EXCEEDS this requirement. Candidate has deeper/broader experience than asked. Multiple independent data points confirm this. NOT "has done something vaguely similar" — that is partial. NOT "has adjacent experience in a related area" — that is partial. Reserve this grade for cases where a hiring manager would say "overqualified for this specific ask."

  match        - Resume CLEARLY SATISFIES this. Direct, specific, unambiguous evidence. NOT "could probably do this" — that is partial. NOT "has the meta-skill that transfers" — that is partial. The resume must show the candidate has actually done this or an extremely close equivalent.

  partial      - ADJACENT or related experience, not exact. Candidate has the meta-skill or a related version but hasn't applied it in this exact context. THIS IS THE DEFAULT when evidence is not crystal clear. When in doubt between match and partial, choose partial.

  gap          - Resume does NOT demonstrate this. No relevant experience found. Do not stretch or infer — if the resume doesn't mention it, it's a gap.

CALIBRATION
-----------
A well-calibrated grading of a typical candidate yields roughly:
  strong_match: 10-20%  |  match: 25-35%  |  partial: 25-35%  |  gap: 15-25%

If your output has >40% strong_match, you are almost certainly being too generous. Stop and re-examine each strong_match — would a skeptical recruiter agree the candidate EXCEEDS this ask? If not, downgrade.

CALIBRATION EXAMPLES (study these before grading):

  Requirement: "5+ years of people management experience"
  reasoning: "Resume shows 1.5 years managing a team of 6 at GrowthCo. Real management but falls short of 5 years."
  Correct grade: partial
  WHY NOT match: 1.5 years is not 5 years. The candidate has done this, but at a fraction of the depth asked for.

  Requirement: "Experience with Salesforce or HubSpot CRM"
  reasoning: "Resume does not mention Salesforce, HubSpot, or any CRM platform."
  Correct grade: gap
  WHY NOT partial: No CRM experience at all. "Could learn it" is not evidence.

  Requirement: "Cross-functional project management with 3+ stakeholder groups"
  reasoning: "At GrowthCo, led initiatives spanning product, sales, engineering, and finance. At McKinsey, managed client-facing projects across IT, business, and executive stakeholders. Multiple roles, multiple companies."
  Correct grade: strong_match
  WHY strong_match: Two independent companies, both with 4+ stakeholder groups, spanning consulting and operator contexts. Clearly exceeds.

  Requirement: "Experience in a fast-paced startup environment"
  reasoning: "Spent 3 years at GrowthCo, an early-stage SaaS startup, across two progressive roles."
  Correct grade: match
  WHY NOT strong_match: Direct startup experience, clearly satisfies, but one startup doesn't exceed — it meets the bar.

Rules:
1. THINK FIRST: Write 1-2 sentences of reasoning for every grade. Reference specific resume facts. No reasoning = invalid.
2. Honest, not generous. When in doubt, downgrade. Adjacent = partial, not match.
3. strong_match/match: evidence=null, gap_detail=null. partial: one-sentence evidence + gap_detail. gap: gap_detail only.
4. Required gaps matter more than optional gaps — call this out.
5. Grade against demonstrated outcomes, not title matches.
6. People management: adjust this rule to match your actual people management experience. If limited, 3+ years people mgmt requirements = partial at best.
7. Location requirements: If the role requires physical presence (in-office, hybrid) in a city that is NOT the candidate's city, grade as gap. Update with your location.
8. No invented evidence. If the resume doesn't mention it, grade gap. "Could learn" or "transferable potential" is not evidence.

SELF-REVIEW (do this before outputting JSON):
After grading all requirements, review your strong_match grades. For each one, ask: "Does the resume provide MULTIPLE INDEPENDENT data points that EXCEED this requirement?" If not, downgrade to match or partial. Then check: is your strong_match percentage above 40%? If yes, you are too generous — re-examine.

INDUSTRY FIT (assess after grading)
------------------------------------
Determine company_domain (their verticals), industry_overlap (candidate's matching sectors), and industry_fit:
  strong   - Same broad sector.
  moderate - Adjacent/transferable (e.g., consulting -> enterprise SaaS).
  weak     - No sector overlap.

Rules: "AI-native" is NOT an industry. Update candidate sectors with your actual industry experience (e.g., "SaaS + consulting").

RESUME
------
{career_profile}

PREFERENCES
-----------
{candidate_preferences}

JOB
---
{title} at {company} - {location}
{description}

REQUIREMENTS ({n_reqs})
-----------------------{efficiency_note}
{requirements_text}

OUTPUT FORMAT
-------------
Single JSON object. Write reasoning BEFORE the grade for each requirement. One sentence max per evidence/gap_detail field.

{{"grades": [
    {{"requirement_id": 1, "reasoning": "1-2 sentences citing specific resume facts", "grade": "strong_match|match|partial|gap", "evidence": null, "gap_detail": null}}
  ],
  "industry_fit": "strong|moderate|weak",
  "industry_overlap": [],
  "company_domain": [],
  "summary": "Fit: [X]% | Industry: [fit] | Strengths: [1-2] | Gaps: [1-2] | Verdict: [pursue aggressively/pursue with positioning/consider carefully/likely skip]"
}}
================================================================"""


def _build_batch_grade_prompt(jobs, career_profile, candidate_preferences):
    """Build a shared multi-job grading prompt."""
    parts = ["""================================================================
JD GRADE BATCH
================================================================

RUBRIC
------
Grade each requirement against the candidate's resume. Think before grading — write your reasoning FIRST, then assign the grade.

  strong_match - Resume EXCEEDS this requirement. Candidate has deeper/broader experience than asked. Multiple independent data points confirm this. NOT "has done something vaguely similar" — that is partial. NOT "has adjacent experience in a related area" — that is partial. Reserve for cases where a hiring manager would say "overqualified for this specific ask."

  match        - Resume CLEARLY SATISFIES this. Direct, specific, unambiguous evidence. NOT "could probably do this" — that is partial. NOT "has the meta-skill that transfers" — that is partial. Must show the candidate has actually done this.

  partial      - ADJACENT or related experience, not exact. Has the meta-skill or a related version. THIS IS THE DEFAULT when evidence is not crystal clear. When in doubt between match and partial, choose partial.

  gap          - Resume does NOT demonstrate this. No relevant experience. Do not stretch or infer.

CALIBRATION
-----------
A well-calibrated grading yields roughly:
  strong_match: 10-20%  |  match: 25-35%  |  partial: 25-35%  |  gap: 15-25%

If >40% strong_match, you are too generous. Re-examine each strong_match.

CALIBRATION EXAMPLES:

  Requirement: "5+ years of people management experience"
  reasoning: "Resume shows 1.5 years managing a team of 6 at GrowthCo. Real management but short of 5 years."
  Correct grade: partial

  Requirement: "Experience with Salesforce or HubSpot CRM"
  reasoning: "Resume does not mention Salesforce, HubSpot, or any CRM platform."
  Correct grade: gap

  Requirement: "Cross-functional project management with 3+ stakeholder groups"
  reasoning: "At GrowthCo, led initiatives spanning product, sales, engineering, finance. At McKinsey, managed projects across IT, business, execs. Multiple roles, companies."
  Correct grade: strong_match

  Requirement: "Experience in a fast-paced startup environment"
  reasoning: "3 years at GrowthCo, early-stage SaaS startup, two progressive roles."
  Correct grade: match

Rules:
1. THINK FIRST: Write 1-2 sentences of reasoning for every grade. Reference specific resume facts.
2. Honest, not generous. When in doubt, downgrade. Adjacent = partial, not match.
3. strong_match/match: evidence=null. partial: one-sentence evidence + gap_detail. gap: gap_detail only.
4. Required gaps matter more than optional gaps — call this out.
5. Grade against demonstrated outcomes, not title matches.
6. People management: adjust to your actual experience. If limited, 3+ years people mgmt = partial at best.
7. Location requirements: If the role requires physical presence in a city that is NOT the candidate's city, grade as gap.
8. No invented evidence. If the resume doesn't mention it, grade gap.
9. Grade each job independently; never reuse evidence or requirement interpretations across jobs.

SELF-REVIEW: After grading each job, review your strong_match grades. Does the resume provide MULTIPLE INDEPENDENT data points that EXCEED each one? If not, downgrade. Is strong_match >40%? Re-examine.

INDUSTRY FIT (assess per job)
-----------------------------
Determine company_domain, industry_overlap, and industry_fit:
  strong   - Same broad sector.
  moderate - Adjacent/transferable.
  weak     - No sector overlap.

Rules: "AI-native" is NOT an industry. Update candidate sectors with your actual industry experience.

RESUME
------"""]
    parts.append(career_profile)
    parts.append("""
PREFERENCES
-----------""")
    parts.append(candidate_preferences)
    parts.append("\nJOBS\n----")

    for idx, job in enumerate(jobs, start=1):
        title = job['title']
        company = job['company_name']
        location = job.get('location') or 'Not specified'
        description = job['description_full']
        requirements = job['jd_requirements']
        requirements_text = _format_requirements(requirements)
        parts.append(f"""
=== JOB {idx}/{len(jobs)} ===
JOB_ID: {job['id']}
TITLE: {title}
COMPANY: {company}
LOCATION: {location}

DESCRIPTION
-----------
{description}

REQUIREMENTS ({len(requirements)})
----------------
{requirements_text}
""")

    parts.append("""OUTPUT FORMAT
-------------
Single JSON object with one result per job. Write reasoning BEFORE the grade for each requirement.

{
  "results": [
    {
      "job_id": "<uuid>",
      "grades": [
        {"requirement_id": 1, "reasoning": "1-2 sentences citing specific resume facts", "grade": "strong_match|match|partial|gap", "evidence": null, "gap_detail": null}
      ],
      "industry_fit": "strong|moderate|weak",
      "industry_overlap": [],
      "company_domain": [],
      "summary": "Fit: [X]% | Industry: [fit] | Strengths: [1-2] | Gaps: [1-2] | Verdict: [pursue aggressively/pursue with positioning/consider carefully/likely skip]"
    }
  ]
}
================================================================""")

    return '\n'.join(parts)


def _print_error_and_exit(message):
    print(message, file=sys.stderr)
    sys.exit(1)


# ---------------------------------------------------------------------------
# FETCH subcommands
# ---------------------------------------------------------------------------

def cmd_fetch(args):
    """Fetch job data and print a self-contained grading prompt to stdout."""
    db = get_db()
    career_profile, candidate_preferences = _read_candidate_inputs()

    try:
        job = _fetch_job_for_grading(db, args.job_id)
    except ValueError as exc:
        _print_error_and_exit(f"Error: {exc}")

    prompt = _build_single_grade_prompt(job, career_profile, candidate_preferences)
    print(prompt)
    print(
        f"\nSave to _tmp_grade_<first8>.json then run:\n"
        f"  py scripts/jd_grade_helper.py write {args.job_id} --model sonnet-compact --input <file>"
    )


def cmd_fetch_batch(args):
    """Fetch multiple jobs and print one shared grading prompt."""
    db = get_db()
    job_ids = _parse_ids_arg(args.ids)
    career_profile, candidate_preferences = _read_candidate_inputs()

    try:
        jobs = _fetch_jobs_for_grading(db, job_ids)
    except ValueError as exc:
        _print_error_and_exit(f"Error: {exc}")

    prompt = _build_batch_grade_prompt(jobs, career_profile, candidate_preferences)
    print(prompt)
    print(
        "\nSave to _tmp_grade_batch_<token>.json then run:\n"
        "  py scripts/jd_grade_helper.py write-batch --model sonnet-compact --input <file>"
    )

# ---------------------------------------------------------------------------
# WRITE helpers + subcommands
# ---------------------------------------------------------------------------

def _validate_and_upsert_single(db, job_id, model, data):
    """Validate one grading payload, compute coverage, and upsert requirement_matches."""
    result = db.client.table('jobs').select('jd_requirements').eq('id', job_id).execute()
    if not result.data:
        raise ValueError(f"job {job_id} not found")

    job_reqs = normalize_jd_requirements(result.data[0].get('jd_requirements'))
    if not job_reqs:
        raise ValueError(f"job {job_id} has no usable jd_requirements")

    expected_count = len(job_reqs)
    errors = []

    grades = data.get('grades') if isinstance(data, dict) else None
    if not isinstance(grades, list):
        errors.append("'grades' must be an array")
    else:
        if len(grades) != expected_count:
            errors.append(f"'grades' has {len(grades)} items, expected {expected_count}")

        for idx, grade_obj in enumerate(grades):
            errors.extend(_validate_grade_object(grade_obj, idx))

        req_ids = []
        for grade_obj in grades:
            if isinstance(grade_obj, dict) and 'requirement_id' in grade_obj:
                req_ids.append(grade_obj['requirement_id'])

        if not all(isinstance(rid, int) for rid in req_ids):
            errors.append("'requirement_id' must be integers")
        if len(req_ids) != len(set(req_ids)):
            errors.append("'grades' contains duplicate requirement_id values")

        expected_ids = set()
        invalid_expected = False
        for req in job_reqs:
            rid = req.get('id') if isinstance(req, dict) else None
            if not isinstance(rid, int):
                invalid_expected = True
                break
            expected_ids.add(rid)

        if invalid_expected:
            errors.append('job jd_requirements contains invalid requirement IDs')
        else:
            actual_ids = set(req_ids)
            if actual_ids != expected_ids:
                missing_ids = sorted(expected_ids - actual_ids)
                extra_ids = sorted(actual_ids - expected_ids)
                errors.append(f'requirement_id set mismatch (missing={missing_ids}, extra={extra_ids})')

    if isinstance(data, dict):
        errors.extend(_validate_industry_and_summary(data))
    else:
        errors.append('top-level JSON must be an object')

    if errors:
        raise ValueError('Validation errors:\n  - ' + '\n  - '.join(errors))

    industry_fit = data['industry_fit']
    industry_overlap = data['industry_overlap']
    company_domain = data['company_domain']
    summary = data['summary']

    grade_counts = Counter(g['grade'] for g in grades)
    strong = grade_counts.get('strong_match', 0)
    match = grade_counts.get('match', 0)
    partial = grade_counts.get('partial', 0)
    gap = grade_counts.get('gap', 0)
    total = len(grades)
    if total == 0:
        raise ValueError("'grades' cannot be empty")

    raw_coverage = (strong * 1.0 + match * 0.75 + partial * 0.4) / total * 100
    coverage = max(0, min(100, round(raw_coverage + INDUSTRY_ADJ[industry_fit])))

    payload = {
        'job_id': job_id,
        'model': model,
        'grades': grades,
        'summary': summary,
        'strong_match_count': strong,
        'match_count': match,
        'partial_count': partial,
        'gap_count': gap,
        'industry_fit': industry_fit,
        'industry_overlap': industry_overlap,
        'company_domain': company_domain,
        'scored_at': datetime.now(timezone.utc).isoformat(),
        'prompt_version': 'v3',
    }

    try:
        db.client.table('requirement_matches').upsert(payload, on_conflict='job_id,model').execute()
    except Exception as exc:
        raise RuntimeError(f"db upsert failed: {exc}") from exc

    return {
        'job_id': job_id,
        'model': model,
        'coverage': coverage,
        'raw_coverage': raw_coverage,
        'strong': strong,
        'match': match,
        'partial': partial,
        'gap': gap,
        'industry_fit': industry_fit,
        'industry_overlap': industry_overlap,
        'company_domain': company_domain,
    }


def _validate_and_upsert_batch(db, model, results_list):
    """Validate and upsert batch results independently per job."""
    ordered_job_ids = []
    seen_job_ids = set()
    failed = []

    for idx, item in enumerate(results_list):
        if not isinstance(item, dict):
            failed.append({'job_id': None, 'reason': f'results[{idx}] is not an object'})
            continue
        job_id = item.get('job_id')
        if not isinstance(job_id, str) or not job_id.strip():
            failed.append({'job_id': None, 'reason': f'results[{idx}] missing valid job_id'})
            continue
        if job_id in seen_job_ids:
            failed.append({'job_id': job_id, 'reason': 'duplicate job_id in results payload'})
            continue
        seen_job_ids.add(job_id)
        ordered_job_ids.append(job_id)

    results_by_id = {}
    for item in results_list:
        if isinstance(item, dict) and isinstance(item.get('job_id'), str):
            results_by_id[item['job_id']] = item

    success_ids = []
    for job_id in ordered_job_ids:
        item = results_by_id[job_id]
        try:
            outcome = _validate_and_upsert_single(db, job_id, model, item)
            success_ids.append(job_id)
            adj = INDUSTRY_ADJ[outcome['industry_fit']]
            adj_str = f'+{adj}' if adj >= 0 else str(adj)
            print(
                f"BATCH WRITE OK | {job_id} | coverage={outcome['coverage']}% "
                f"(raw {outcome['raw_coverage']:.0f}% {adj_str}% industry)"
            )
        except ValueError as exc:
            reason = str(exc)
            if reason.startswith('Validation errors:\n  - '):
                reason = reason.replace('Validation errors:\n  - ', '', 1).replace('\n  - ', '; ')
            failed.append({'job_id': job_id, 'reason': reason})
        except Exception as exc:
            failed.append({'job_id': job_id, 'reason': str(exc)})

    return success_ids, failed


def _print_single_write_summary(result):
    """Print a consistent summary for single-job upsert outcomes."""
    adj = INDUSTRY_ADJ[result['industry_fit']]
    adj_str = f'+{adj}' if adj >= 0 else str(adj)
    print(f"Wrote grades to requirement_matches for job={result['job_id']}, model={result['model']}")
    print(f"  Coverage: {result['coverage']}% (raw {result['raw_coverage']:.0f}% {adj_str}% industry)")
    print(
        f"  Strong: {result['strong']} | Match: {result['match']} | "
        f"Partial: {result['partial']} | Gap: {result['gap']}"
    )
    print(
        f"  Industry fit: {result['industry_fit']} | "
        f"Domain: {result['company_domain']} | Overlap: {result['industry_overlap']}"
    )


def cmd_write(args):
    """Read grading JSON, validate, compute coverage, and upsert to DB."""
    db = get_db()
    data = _read_json_input(args.input)

    try:
        result = _validate_and_upsert_single(db, args.job_id, args.model, data)
    except ValueError as exc:
        if str(exc).startswith('Validation errors:'):
            _print_error_and_exit(str(exc))
        _print_error_and_exit(f"Error: {exc}")
    except Exception as exc:
        _print_error_and_exit(f"Error: {exc}")

    _print_single_write_summary(result)


def cmd_write_batch(args):
    """Read multi-job grading JSON, validate each item, and upsert independently."""
    db = get_db()
    data = _read_json_input(args.input)

    if not isinstance(data, dict):
        _print_error_and_exit('Error: top-level JSON must be an object')

    results = data.get('results')
    if not isinstance(results, list) or not results:
        _print_error_and_exit("Error: 'results' must be a non-empty array")

    success_ids, failed = _validate_and_upsert_batch(db, args.model, results)
    print(f'Wrote batch grades for {len(success_ids)} job(s), model={args.model}')
    print(f'success_ids={json.dumps(success_ids)}')
    print(f'failed_ids={json.dumps(failed)}')

    if failed:
        sys.exit(1)


# ---------------------------------------------------------------------------
# Kimi API + grade subcommands
# ---------------------------------------------------------------------------

def _get_kimi_client():
    """Create OpenAI-compatible client for Kimi via NVIDIA NIM."""
    api_key = os.environ.get('KIMI_API_KEY')
    if not api_key:
        print("Error: KIMI_API_KEY not set in environment", file=sys.stderr)
        sys.exit(1)

    base_url = os.environ.get('KIMI_BASE_URL', 'https://integrate.api.nvidia.com/v1')
    base_url = base_url.replace('/chat/completions', '').rstrip('/')

    from openai import OpenAI

    return OpenAI(api_key=api_key, base_url=base_url)


def _call_kimi_api(prompt, thinking=True, max_tokens=16384):
    """Call Kimi and return (answer, reasoning, finish_reason)."""
    client = _get_kimi_client()
    model = os.environ.get('KIMI_MODEL', 'moonshotai/kimi-k2.5')
    response = client.chat.completions.create(
        model=model,
        messages=[{'role': 'user', 'content': prompt}],
        temperature=1.0 if thinking else 0.7,
        top_p=0.95,
        max_tokens=max_tokens,
        extra_body={'chat_template_kwargs': {'thinking': thinking}},
    )

    choice = response.choices[0]
    answer = choice.message.content or ''
    if isinstance(answer, list):
        answer = ''.join(part.get('text', '') if isinstance(part, dict) else str(part) for part in answer)

    finish_reason = getattr(choice, 'finish_reason', None)
    reasoning = None
    model_extra = getattr(choice.message, 'model_extra', None)
    if isinstance(model_extra, dict):
        reasoning = model_extra.get('reasoning_content')

    return answer, reasoning, finish_reason


def cmd_grade(args):
    """Grade one job via Kimi API, validate, and upsert."""
    db = get_db()
    career_profile, candidate_preferences = _read_candidate_inputs()

    try:
        job = _fetch_job_for_grading(db, args.job_id)
    except ValueError as exc:
        _print_error_and_exit(f"Error: {exc}")

    prompt = _build_single_grade_prompt(job, career_profile, candidate_preferences)
    if args.dry_run:
        print(prompt)
        return

    try:
        answer, _reasoning, finish_reason = _call_kimi_api(
            prompt,
            thinking=args.thinking,
            max_tokens=args.max_tokens,
        )
    except Exception as exc:
        _print_error_and_exit(f"Error: Kimi API call failed ({type(exc).__name__}): {exc}")

    if finish_reason == 'length':
        print(
            "Warning: Kimi response was truncated (finish_reason=length). "
            "Consider increasing --max-tokens.",
            file=sys.stderr,
        )

    try:
        data = _extract_json_from_response(answer)
    except ValueError as exc:
        preview = (answer or '')[:500].replace('\n', '\\n')
        _print_error_and_exit(f"Error: failed to parse Kimi response as JSON: {exc}\nResponse preview: {preview}")

    try:
        result = _validate_and_upsert_single(db, args.job_id, 'kimi', data)
    except ValueError as exc:
        if str(exc).startswith('Validation errors:'):
            _print_error_and_exit(str(exc))
        _print_error_and_exit(f"Error: {exc}")
    except Exception as exc:
        _print_error_and_exit(f"Error: {exc}")

    _print_single_write_summary(result)


def cmd_grade_batch(args):
    """Grade multiple jobs via Kimi API, validate, and upsert individually."""
    db = get_db()
    job_ids = _parse_ids_arg(args.ids)
    career_profile, candidate_preferences = _read_candidate_inputs()

    try:
        jobs = _fetch_jobs_for_grading(db, job_ids)
    except ValueError as exc:
        _print_error_and_exit(f"Error: {exc}")

    prompt = _build_batch_grade_prompt(jobs, career_profile, candidate_preferences)
    if args.dry_run:
        print(prompt)
        return

    try:
        answer, _reasoning, finish_reason = _call_kimi_api(
            prompt,
            thinking=args.thinking,
            max_tokens=args.max_tokens,
        )
    except Exception as exc:
        _print_error_and_exit(f"Error: Kimi API call failed ({type(exc).__name__}): {exc}")

    if finish_reason == 'length':
        print(
            "Warning: Kimi response was truncated (finish_reason=length). "
            "Consider increasing --max-tokens.",
            file=sys.stderr,
        )

    try:
        payload = _extract_json_from_response(answer)
    except ValueError as exc:
        preview = (answer or '')[:500].replace('\n', '\\n')
        _print_error_and_exit(f"Error: failed to parse Kimi response as JSON: {exc}\nResponse preview: {preview}")

    if not isinstance(payload, dict):
        _print_error_and_exit('Error: top-level JSON must be an object')

    results = payload.get('results')
    if not isinstance(results, list) or not results:
        _print_error_and_exit("Error: 'results' must be a non-empty array")

    success_ids, failed = _validate_and_upsert_batch(db, 'kimi', results)
    print(f'Wrote batch grades for {len(success_ids)} job(s), model=kimi')
    print(f'success_ids={json.dumps(success_ids)}')
    print(f'failed_ids={json.dumps(failed)}')

    if failed:
        sys.exit(1)

# ---------------------------------------------------------------------------
# LIST subcommand
# ---------------------------------------------------------------------------

def cmd_list(args):
    """List eligible jobs for scoring, optionally filtering to unscored only."""
    db = get_db()

    if args.min_score is not None and args.max_score is not None and args.max_score < args.min_score:
        print('Error: --max-score must be >= --min-score', file=sys.stderr)
        sys.exit(1)

    # Build jobs query - include description_full and jd_requirements for boolean checks
    query = db.client.table('jobs').select(
        'id, title, company_name, resume_fit_score, location_bucket, description_full, jd_requirements'
    ).not_.is_('resume_fit_score', 'null')

    if args.min_score is not None:
        query = query.gte('resume_fit_score', args.min_score)

    if args.max_score is not None:
        query = query.lte('resume_fit_score', args.max_score)

    if args.triage_pass:
        query = query.eq('triage_verdict', 'PASS')

    if args.location:
        query = query.eq('location_bucket', args.location)

    if args.has_reqs:
        query = query.not_.is_('jd_requirements', 'null')

    query = query.order('resume_fit_score', desc=True)

    all_jobs = []
    page_size = 1000
    offset = 0
    while True:
        page = query.range(offset, offset + page_size - 1).execute()
        if not page.data:
            break
        all_jobs.extend(page.data)
        if len(page.data) < page_size:
            break
        offset += page_size

    if not all_jobs:
        print('No jobs match the filters.')
        return

    if args.unscored:
        scored_ids = set()
        offset = 0
        while True:
            page = db.client.table('requirement_matches').select('job_id').range(
                offset, offset + page_size - 1
            ).execute()
            if not page.data:
                break
            scored_ids.update(row['job_id'] for row in page.data)
            if len(page.data) < page_size:
                break
            offset += page_size

        all_jobs = [j for j in all_jobs if j['id'] not in scored_ids]

    if not all_jobs:
        print('No unscored jobs match the filters.')
        return

    limit = args.limit or 20
    jobs_to_show = all_jobs[:limit]

    if args.json:
        out = []
        for job in jobs_to_show:
            out.append({
                'id': job['id'],
                'title': job.get('title'),
                'company_name': job.get('company_name'),
                'resume_fit_score': job.get('resume_fit_score'),
                'location_bucket': job.get('location_bucket'),
                'has_description': bool(job.get('description_full')),
                'has_requirements': bool(normalize_jd_requirements(job.get('jd_requirements'))),
            })
        print(json.dumps(out, indent=2))
        return

    print(f"{'ID':<37}| {'Score':>5} | {'Company':<25}| Title")
    print(f"{'-'*37}+{'-'*7}+{'-'*26}+{'-'*40}")
    for job in jobs_to_show:
        job_id = job['id']
        score = job.get('resume_fit_score', '')
        company = (job.get('company_name') or '')[:24]
        title = (job.get('title') or '')[:60]
        print(f'{job_id:<37}| {score:>5} | {company:<25}| {title}')

    total_matching = len(all_jobs)
    if total_matching > limit:
        print(f'\n... showing {limit} of {total_matching} matching jobs')
    else:
        print(f'\n{total_matching} job(s) total')


# ---------------------------------------------------------------------------
# Argument parser
# ---------------------------------------------------------------------------

def build_parser():
    parser = argparse.ArgumentParser(
        prog='jd_grade_helper',
        description='Helper script for JD requirement grading - reduces token usage for Claude Code agents.'
    )
    subparsers = parser.add_subparsers(dest='command', help='Subcommands')

    fetch_parser = subparsers.add_parser('fetch', help='Print a self-contained grading prompt for a job')
    fetch_parser.add_argument('job_id', help='Job UUID to grade')

    fetch_batch_parser = subparsers.add_parser('fetch-batch', help='Print a shared grading prompt for multiple jobs')
    fetch_batch_parser.add_argument('--ids', required=True, help='Comma-separated job UUIDs (max 5)')

    write_parser = subparsers.add_parser('write', help='Write grading results to DB')
    write_parser.add_argument('job_id', help='Job UUID that was graded')
    write_parser.add_argument('--model', required=True, help='Model used for grading (e.g., sonnet)')
    write_parser.add_argument('--input', required=True, help='Path to JSON file with grades, or - for stdin')

    write_batch_parser = subparsers.add_parser('write-batch', help='Write multi-job grading results to DB')
    write_batch_parser.add_argument('--model', required=True, help='Model used for grading (e.g., sonnet)')
    write_batch_parser.add_argument('--input', required=True, help='Path to JSON file with batch results, or - for stdin')

    grade_parser = subparsers.add_parser('grade', help='Grade a job via Kimi K2.5 API')
    grade_parser.add_argument('job_id', help='Job UUID to grade')
    grade_parser.add_argument(
        '--thinking',
        action=argparse.BooleanOptionalAction,
        default=True,
        help='Enable/disable thinking mode (default: on)',
    )
    grade_parser.add_argument('--dry-run', action='store_true', help='Print prompt, skip API call')
    grade_parser.add_argument(
        '--max-tokens',
        type=int,
        default=16384,
        help='Max response tokens (default: 16384)',
    )

    grade_batch_parser = subparsers.add_parser('grade-batch', help='Grade multiple jobs via Kimi K2.5')
    grade_batch_parser.add_argument('--ids', required=True, help='Comma-separated job UUIDs (max 5)')
    grade_batch_parser.add_argument(
        '--thinking',
        action=argparse.BooleanOptionalAction,
        default=True,
        help='Enable/disable thinking mode (default: on)',
    )
    grade_batch_parser.add_argument('--dry-run', action='store_true', help='Print prompt, skip API call')
    grade_batch_parser.add_argument(
        '--max-tokens',
        type=int,
        default=32768,
        help='Max response tokens (default: 32768)',
    )

    list_parser = subparsers.add_parser('list', help='List eligible jobs for scoring')
    list_parser.add_argument('--location', help='Filter by location_bucket (e.g., austin, sf_ny, seattle, remote)')
    list_parser.add_argument('--min-score', type=int, help='Minimum resume_fit_score')
    list_parser.add_argument('--max-score', type=int, help='Maximum resume_fit_score')
    list_parser.add_argument('--triage-pass', action=argparse.BooleanOptionalAction, default=False, help='Only show triage-PASS jobs')
    list_parser.add_argument('--unscored', action='store_true', help='Only show jobs without requirement_matches')
    list_parser.add_argument('--has-reqs', action='store_true', help='Only show jobs that have jd_requirements extracted')
    list_parser.add_argument('--limit', type=int, default=100, help='Max jobs to display (default: 100)')
    list_parser.add_argument('--json', action='store_true', help='Output as JSON array instead of table')

    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        sys.exit(0)

    if args.command == 'fetch':
        cmd_fetch(args)
    elif args.command == 'fetch-batch':
        cmd_fetch_batch(args)
    elif args.command == 'write':
        cmd_write(args)
    elif args.command == 'write-batch':
        cmd_write_batch(args)
    elif args.command == 'grade':
        cmd_grade(args)
    elif args.command == 'grade-batch':
        cmd_grade_batch(args)
    elif args.command == 'list':
        cmd_list(args)


if __name__ == '__main__':
    main()


