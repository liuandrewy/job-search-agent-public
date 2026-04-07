"""Job deduplication module.

Handles identifying and merging duplicate job postings using URL
normalization and source authority ranking.
"""

from typing import List, Dict

from src.utils.url_normalizer import normalize_url
from src.utils.logging_config import get_logger

logger = get_logger(__name__)

# Source authority levels (higher = more authoritative)
SOURCE_AUTHORITY = {
    # Direct ATS APIs are most authoritative
    'greenhouse_api': 100,
    'lever_api': 100,
    'ashby_api': 100,
    'workday_api': 100,
    'workable_api': 100,
    'gem_api': 100,
    'recruitee_api': 100,
    'pinpoint_api': 100,
    # Niche job boards
    'builtin': 50,
    'wellfound': 50,
    'indeed': 30,
    # Aggregators
    'themuse': 40,
    'hn_who_is_hiring': 40,
}


def deduplicate_jobs(jobs: List[Dict]) -> List[Dict]:
    """
    Remove duplicate jobs from a list.

    Uses canonical URL as primary key. Jobs with same canonical_url
    are merged, keeping the highest-authority source.

    Args:
        jobs: List of job dicts with apply_url field

    Returns:
        Deduplicated list of jobs with canonical_url added
    """
    if not jobs:
        return []

    # Dict to hold canonical URL -> best job record
    canonical_map: Dict[str, Dict] = {}

    for job in jobs:
        apply_url = job.get('apply_url', '')
        if not apply_url:
            logger.warning(f"Job missing apply_url, skipping: {job.get('title', 'Unknown')}")
            continue

        # Normalize the URL
        canonical_url = normalize_url(apply_url)
        job['canonical_url'] = canonical_url

        if canonical_url in canonical_map:
            # Merge with existing record
            existing = canonical_map[canonical_url]
            canonical_map[canonical_url] = merge_job_records(existing, job)
            logger.debug(f"Merged duplicate: {canonical_url}")
        else:
            canonical_map[canonical_url] = job

    result = list(canonical_map.values())
    logger.info(f"Deduplication: {len(jobs)} -> {len(result)} jobs")
    return result


def get_source_authority(source: str) -> int:
    """
    Return authority level for a source (higher = more authoritative).

    Authority hierarchy:
    1. Direct ATS APIs (greenhouse_api, lever_api, ashby_api, workday_api) = 100
    2. Niche boards (builtin, wellfound) = 50
    3. Aggregators (indeed) = 30

    Args:
        source: Source identifier string

    Returns:
        Authority score (higher = keep this one)
    """
    return SOURCE_AUTHORITY.get(source, 0)


def merge_job_records(existing: Dict, new: Dict) -> Dict:
    """
    Merge two job records, keeping best data from each.

    - Keeps higher-authority source's core data
    - Merges metadata (salary, etc.) preferring non-null values

    Args:
        existing: Current job record
        new: New job record to merge

    Returns:
        Merged job record
    """
    existing_authority = get_source_authority(existing.get('source', ''))
    new_authority = get_source_authority(new.get('source', ''))

    # Use higher-authority record as base
    if new_authority > existing_authority:
        base = new.copy()
        secondary = existing
    else:
        base = existing.copy()
        secondary = new

    # Fill in missing fields from secondary
    fields_to_merge = [
        'salary_min', 'salary_max', 'description_snippet',
        'description_html', 'location', 'company_name'
    ]

    for field in fields_to_merge:
        if not base.get(field) and secondary.get(field):
            base[field] = secondary[field]

    # Preserve canonical_url from either
    if not base.get('canonical_url'):
        base['canonical_url'] = secondary.get('canonical_url')

    return base
