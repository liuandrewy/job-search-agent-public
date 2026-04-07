"""LLM client for job classification.

DEPRECATED: This module is deprecated. Job scoring is now handled by the
Claude Code resume matching algorithm (see prompts/resume_match.md).
The fit_category field (high/medium/low/exclude) is superseded by
resume_fit_score (1-10 scale).

Legacy code kept for reference but no longer called by the pipeline.
"""

import json
import logging
import re
from typing import Dict, List, Optional

from openai import OpenAI, APITimeoutError

from ..config import LLM_API_KEY, LLM_BASE_URL, LLM_MODEL
from ..storage.supabase_client import SupabaseClient
from ..utils.source_parameters import get_param

# Timeout for LLM API calls (seconds)
LLM_TIMEOUT = int(get_param('scoring', 'llm_timeout', default=60))

logger = logging.getLogger(__name__)

_client: Optional[OpenAI] = None
_cached_profile: Optional[Dict] = None

# =============================================================================
# DEFAULT PROFILE - Used when database is unavailable
# =============================================================================

DEFAULT_PROFILE = {
    'background': '''3-8 years in Strategy & Operations at tech companies. Has held titles like "Strategy & Ops," "Business Operations," "Chief of Staff." Experience spans strategic planning, cross-functional program management, executive decision support, and building operational infrastructure. Currently building AI agent tooling (Python, Supabase, Vercel) as a skill acquisition project.''',
    'target_criteria': '''- Roles where the core job is thinking about the business, not running a functional silo
- Cross-functional scope (works across teams, not embedded in one)
- Proximity to leadership and strategic decisions
- Companies in tech, AI/ML, or tech-adjacent industries
- Located in Austin, TX or fully remote (US)
- Seniority: Manager through Director level (3-10 years experience range)
- Compensation: $120K+ base (or startup equity-adjusted equivalent)''',
    'exclusion_criteria': '''- Functional operations roles where "Operations" means running one department's processes (Sales Ops, Customer Ops, HR Ops, IT Ops, DevOps, ML Ops, Revenue Ops, Marketing Ops)
- Entry-level roles (Coordinator, Associate, Junior, Analyst I)
- C-suite roles (CEO, COO, CFO, CTO)
- Senior Director+ or VP roles requiring 10+ years experience
- Individual contributor roles in engineering, design, data science, or product
- Roles in recruiting, marketing execution, sales, or customer support
- Roles at non-tech companies unless the role itself is tech/AI-focused''',
    'seniority_min_years': 3,
    'seniority_max_years': 10,
}

# =============================================================================
# SCORING RUBRIC - Static evaluation framework
# =============================================================================

RUBRIC_TEMPLATE = '''## Evaluation Rubric

Score each dimension independently, then synthesize into a final classification.

### Dimension 1: Role Type Alignment (Weight: 40%)
How closely does the core job function match Strategy & Operations?

- **Strong signal:** Title contains "Strategy," "BizOps," "Chief of Staff," "Business Operations," "Strategic Operations," "Strategic Initiatives," "General Manager"
- **Moderate signal:** Title contains "Program Manager," "Operations Manager" (if cross-functional), "Corporate Strategy," "Special Projects," "Business Planning"
- **Weak/negative signal:** Title is function-specific ("Sales Ops Manager," "Customer Success Lead"), pure PM ("Product Manager"), or technical IC ("Data Analyst," "Solutions Engineer")

Look beyond the title. A role titled "Operations Manager" that involves cross-functional strategic planning is a better fit than a "Strategy Analyst" that is really a data-pulling role embedded in finance.

### Dimension 2: Seniority Match (Weight: 20%)
Does the experience requirement match {seniority_min}-{seniority_max} years?

- **Match:** {seniority_min}-{seniority_max} years required, Manager/Lead/Senior level
- **Stretch (acceptable):** Up to {seniority_stretch} years, Director level (candidate can position for this)
- **Miss:** 0-{seniority_junior} years, {seniority_senior}+ years, VP/C-suite, or "Associate/Junior" in title

### Dimension 3: Industry & Company (Weight: 20%)
Is this a tech company or tech-adjacent environment where the candidate's background is relevant?

- **Strong:** AI/ML companies, SaaS, tech startups, VC-backed tech
- **Moderate:** Tech-adjacent (fintech, healthtech, proptech), large enterprise tech
- **Weak:** Non-tech companies (manufacturing, retail, consulting, government) unless the specific role is in a technology or digital transformation function

### Dimension 4: Location (Weight: 10%)
- **Match:** Austin TX, Remote (US), Hybrid in Austin
- **Partial:** Texas (other cities), "Remote" with unclear geo restrictions
- **Miss:** Other US cities requiring relocation, international

### Dimension 5: Scope & Autonomy (Weight: 10%)
Does the role involve independent strategic thinking, or is it primarily execution of others' decisions?

- **High scope:** Owns strategic initiatives, advises leadership, defines operational strategy
- **Medium scope:** Manages cross-functional projects, implements strategy set by others
- **Low scope:** Follows playbooks, runs reports, processes requests

## Classification Definitions

**HIGH_FIT:** 3+ dimensions score "strong/match." The candidate should apply to this role with confidence. This is clearly a Strategy & Ops role at an appropriate level and company.

**MEDIUM_FIT:** 2+ dimensions score "strong/match" but 1-2 have concerns. Worth reviewing. Could be a great role that has an imperfect title, or a slightly adjacent role at a fantastic company.

**LOW_FIT:** 1 dimension scores "strong" but the overall picture is a stretch. Probably not worth applying unless something specific stands out. Examples: right company but wrong role level, right title but wrong industry.

**NOT_FIT:** The role fundamentally mismatches the target profile. Wrong function, wrong level, wrong industry, or wrong location with no remote option.

## Few-Shot Calibration Examples

### Example 1: HIGH_FIT
Title: Strategy & Operations Manager
Company: Anthropic
Location: San Francisco, CA (Remote OK)

This is the platonic ideal of the target role. Cross-functional strategic work at an AI company with appropriate seniority and remote flexibility. Classification: HIGH_FIT

### Example 2: MEDIUM_FIT
Title: Program Manager, Business Operations
Company: Bumble
Location: Austin, TX (Hybrid)

Right company, right location, adjacent role type. The program management framing and execution focus make it MEDIUM rather than HIGH. Classification: MEDIUM_FIT

### Example 3: LOW_FIT
Title: Revenue Operations Analyst
Company: NinjaOne
Location: Austin, TX

Despite being at a good Austin tech company, this is a functional RevOps role focused on Salesforce administration. Wrong function and slightly junior. Classification: LOW_FIT

### Example 4: NOT_FIT
Title: Senior DevOps Engineer
Company: Striveworks
Location: Austin, TX (Remote)

DevOps is not Business Operations. This is a software engineering role that happens to have 'Ops' in the title. Classification: NOT_FIT'''


def clean_llm_json(raw: str) -> str:
    """
    Clean LLM response text to extract valid JSON.

    Handles common issues from Gemini and other LLMs:
    - Markdown code fences (```json ... ```)
    - Preamble text before JSON
    - Trailing text after JSON

    Args:
        raw: Raw LLM response text

    Returns:
        Cleaned string containing just the JSON object or array
    """
    content = raw.strip()

    # Strip markdown code fences (```json ... ``` or ``` ... ```)
    # Use DOTALL to handle multi-line content inside fences
    fence_match = re.search(r'```(?:json)?\s*\n?([\s\S]*?)\n?\s*```', content)
    if fence_match:
        content = fence_match.group(1).strip()

    # Try parsing directly first - handles clean JSON with no trailing text
    try:
        json.loads(content)
        return content
    except (json.JSONDecodeError, ValueError):
        pass

    # Try to find a JSON object (first { to last })
    obj_match = re.search(r'(\{[\s\S]*\})', content)
    if obj_match:
        return obj_match.group(1)

    # Try to find a JSON array (first [ to last ])
    arr_match = re.search(r'(\[[\s\S]*\])', content)
    if arr_match:
        return arr_match.group(1)

    # Nothing found, return as-is and let json.loads raise
    return content


def get_llm_client() -> OpenAI:
    """
    Get or create the OpenAI client.

    Returns:
        OpenAI client instance

    Raises:
        ValueError: If LLM_API_KEY not configured
    """
    global _client
    if _client is None:
        if not LLM_API_KEY:
            raise ValueError("LLM_API_KEY must be set in environment")
        _client = OpenAI(
            api_key=LLM_API_KEY,
            base_url=LLM_BASE_URL,
            timeout=LLM_TIMEOUT
        )
    return _client


def get_job_profile() -> Dict:
    """
    Fetch the job profile from the database.
    Caches the profile to avoid repeated DB calls within a single run.

    Returns:
        Dict with profile fields (background, target_criteria, exclusion_criteria, seniority_*)
    """
    global _cached_profile
    if _cached_profile is not None:
        return _cached_profile

    try:
        db = SupabaseClient()
        result = db.client.table('job_profile').select('*').eq('user_id', 'default').single().execute()
        if result.data:
            _cached_profile = result.data
            logger.info("Loaded job profile from database")
            return _cached_profile
    except Exception as e:
        logger.warning(f"Failed to fetch job profile from database: {e}")

    # Return default profile if DB fetch fails
    _cached_profile = DEFAULT_PROFILE.copy()
    logger.info("Using default job profile (database not available)")
    return _cached_profile


def clear_profile_cache():
    """Clear the cached profile to force a refresh on next call."""
    global _cached_profile
    _cached_profile = None


def build_system_prompt() -> str:
    """Build the system prompt using the profile from the database."""
    profile = get_job_profile()

    seniority_min = profile.get('seniority_min_years', 3)
    seniority_max = profile.get('seniority_max_years', 10)

    # Calculate derived seniority values
    seniority_junior = max(0, seniority_min - 1)
    seniority_stretch = seniority_max + 2
    seniority_senior = seniority_max + 3

    rubric = RUBRIC_TEMPLATE.format(
        seniority_min=seniority_min,
        seniority_max=seniority_max,
        seniority_junior=seniority_junior,
        seniority_stretch=seniority_stretch,
        seniority_senior=seniority_senior,
    )

    return f'''You are a job-fit classifier for a specific candidate. You will receive job listings and must evaluate how well they match the target profile. Be precise and opinionated. A MEDIUM_FIT that you hedge into HIGH_FIT wastes the candidate's time.

## Target Candidate Profile

**Background:** {profile.get('background', DEFAULT_PROFILE['background'])}

**What the candidate wants:**
{profile.get('target_criteria', DEFAULT_PROFILE['target_criteria'])}

**What the candidate does NOT want:**
{profile.get('exclusion_criteria', DEFAULT_PROFILE['exclusion_criteria'])}

{rubric}'''


def build_single_job_prompt(title: str, company: str, location: str, description: str) -> str:
    """Build user prompt for single job classification."""
    return f"""Evaluate this job listing:

Title: {title}
Company: {company}
Location: {location}

Full Description:
{description}

Classify this role against the target candidate profile.

Respond with JSON only, no markdown:
{{"classification": "HIGH_FIT|MEDIUM_FIT|LOW_FIT|NOT_FIT", "reasoning": "2-3 sentence rationale"}}"""


def build_batch_prompt(jobs_text: str) -> str:
    """Build user prompt for batch job classification."""
    return f"""Classify each job listing below against the target candidate profile.

Jobs to classify:
{jobs_text}

Respond with a JSON array only, no markdown or other text:
[
  {{"index": 1, "classification": "HIGH_FIT|MEDIUM_FIT|LOW_FIT|NOT_FIT", "reasoning": "Brief rationale"}},
  ...
]"""


def classify_job(
    title: str,
    company: str,
    description_snippet: str,
    location: str = ""
) -> Dict[str, str]:
    """
    Classify a single job's fit using the LLM with the v2 rubric.

    Args:
        title: Job title
        company: Company name
        description_snippet: Job description (can be full or snippet)
        location: Job location

    Returns:
        Dict with keys:
            - category: 'high', 'medium', 'low', or 'exclude'
            - reasoning: LLM's explanation for the classification

    Raises:
        Exception: If LLM call fails or returns invalid JSON
    """
    client = get_llm_client()
    system_prompt = build_system_prompt()

    user_prompt = build_single_job_prompt(
        title=title,
        company=company,
        location=location or "Not specified",
        description=description_snippet or "No description available"
    )

    try:
        response = client.chat.completions.create(
            model=LLM_MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            temperature=0.1
        )

        content = response.choices[0].message.content

        if content is None:
            raise ValueError(f"LLM returned empty content (finish_reason: {response.choices[0].finish_reason})")

        content = clean_llm_json(content)
        result = json.loads(content)

        classification = result.get('classification', '').upper()
        category = normalize_category(classification)
        reasoning = result.get('reasoning', 'No reasoning provided')

        logger.debug(f"Classified '{title}' at {company} as {category}")

        return {
            'category': category,
            'reasoning': reasoning
        }

    except json.JSONDecodeError as e:
        logger.error(f"Failed to parse LLM response as JSON: {e}")
        raise
    except APITimeoutError:
        logger.error(f"LLM API timeout for '{title}' after {LLM_TIMEOUT}s")
        raise
    except Exception as e:
        logger.error(f"LLM classification failed for '{title}': {e}")
        raise


def score_jobs_batch(jobs: List[Dict]) -> List[Dict]:
    """
    Score all jobs in a single LLM call using the v2 rubric.

    Args:
        jobs: List of job dicts with title, company_name, description_snippet, location

    Returns:
        List of dicts with index, classification (category), reasoning
    """
    if not jobs:
        return []

    system_prompt = build_system_prompt()

    # Build the numbered job list with more context
    job_lines = []
    for i, job in enumerate(jobs, 1):
        company = job.get('company_name', 'Unknown')
        title = job.get('title', 'Unknown')
        location = job.get('location', 'Not specified')
        # Use full description when available, fall back to snippet
        description = (job.get('description_full') or job.get('description_snippet') or '')[:5000]
        job_lines.append(
            f"---\nJob {i}:\nTitle: {title}\nCompany: {company}\nLocation: {location}\nDescription: {description}"
        )

    jobs_text = "\n".join(job_lines)
    user_prompt = build_batch_prompt(jobs_text)

    client = get_llm_client()

    logger.info(f"Sending batch of {len(jobs)} jobs to LLM for scoring...")

    try:
        response = client.chat.completions.create(
            model=LLM_MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            temperature=0.1
        )

        content = response.choices[0].message.content

        if content is None:
            raise ValueError("LLM returned empty content for batch scoring")

        content = clean_llm_json(content)
        results = json.loads(content)

        # Handle wrapped formats
        if isinstance(results, dict):
            results = results.get('results', results.get('jobs', []))

        # Normalize the output format
        normalized = []
        for r in results:
            normalized.append({
                'index': r.get('index'),
                'category': r.get('classification', r.get('category', '')),
                'reasoning': r.get('reasoning', '')
            })

        logger.info(f"LLM returned {len(normalized)} scored jobs")

        return normalized

    except json.JSONDecodeError as e:
        logger.error(f"Failed to parse batch LLM response as JSON: {e}")
        raise
    except APITimeoutError:
        logger.error(f"Batch scoring API timeout after {LLM_TIMEOUT}s")
        raise
    except Exception as e:
        logger.error(f"Batch scoring failed: {e}")
        raise


def normalize_category(category: str) -> str:
    """
    Normalize category from LLM output to DB format.

    LLM returns: HIGH_FIT, MEDIUM_FIT, LOW_FIT, NOT_FIT
    DB expects: high, medium, low, exclude
    """
    if not category:
        return 'low'

    category_upper = category.upper().replace(' ', '_')

    mapping = {
        'HIGH_FIT': 'high',
        'MEDIUM_FIT': 'medium',
        'LOW_FIT': 'low',
        'NOT_FIT': 'exclude',
        # Handle variants
        'HIGH': 'high',
        'MEDIUM': 'medium',
        'LOW': 'low',
        'NOT': 'exclude',
        'EXCLUDE': 'exclude',
    }
    return mapping.get(category_upper, 'low')


def classify_jobs_batch(
    jobs: List[Dict],
    on_error: str = 'skip'
) -> List[Dict]:
    """
    Classify multiple jobs one at a time (legacy function).

    For better performance, use score_jobs_batch() instead.

    Args:
        jobs: List of job dicts with title, company_name, description_snippet
        on_error: 'skip' to skip failed jobs, 'raise' to raise exceptions

    Returns:
        List of jobs with category and reasoning added
    """
    results = []

    for job in jobs:
        try:
            classification = classify_job(
                title=job.get('title', ''),
                company=job.get('company_name', ''),
                description_snippet=job.get('description_snippet', ''),
                location=job.get('location', '')
            )
            job['fit_category'] = classification['category']
            job['fit_reasoning'] = classification['reasoning']
            results.append(job)

        except Exception as e:
            if on_error == 'raise':
                raise
            logger.warning(f"Skipping job due to error: {e}")
            continue

    return results
