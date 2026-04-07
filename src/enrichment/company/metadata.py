"""Method 6: Compute company metadata from existing job data.

Pure DB aggregation — no HTTP requests. Safe to run in the pipeline.
"""

import logging
from datetime import datetime, timezone
from typing import Dict, Optional

logger = logging.getLogger(__name__)


def compute_metadata(company_id: str, db) -> Optional[Dict]:
    """Compute enrichment metadata for a company from its jobs in the DB.

    Queries the jobs table grouped by company_id to compute:
    - open_role_count: number of active jobs
    - department_distribution: {dept: count} JSONB
    - location_footprint: unique locations TEXT[]
    - salary_range_min/max: salary bounds across all jobs

    Args:
        company_id: UUID of the company
        db: SupabaseClient instance

    Returns:
        Dict of metadata fields, or None if no jobs found.
    """
    # Fetch all jobs for this company
    result = db.client.table('jobs').select(
        'department, location, salary_min, salary_max'
    ).eq('company_id', company_id).execute()

    jobs = result.data
    if not jobs:
        return None

    # Open role count
    open_role_count = len(jobs)

    # Department distribution
    dept_counts: Dict[str, int] = {}
    for job in jobs:
        dept = job.get('department') or 'Unknown'
        dept_counts[dept] = dept_counts.get(dept, 0) + 1

    # Location footprint (unique, non-empty)
    locations = set()
    for job in jobs:
        loc = job.get('location')
        if loc and loc.strip():
            locations.add(loc.strip())

    # Salary bounds
    salary_mins = [j['salary_min'] for j in jobs if j.get('salary_min')]
    salary_maxes = [j['salary_max'] for j in jobs if j.get('salary_max')]

    metadata = {
        'open_role_count': open_role_count,
        'open_role_count_updated_at': datetime.now(timezone.utc).isoformat(),
        'department_distribution': dept_counts,
        'location_footprint': sorted(locations),
    }

    if salary_mins:
        metadata['salary_range_min'] = min(salary_mins)
    if salary_maxes:
        metadata['salary_range_max'] = max(salary_maxes)

    return metadata


def compute_metadata_batch(companies: list, db) -> Dict[str, Dict]:
    """Compute metadata for a batch of companies.

    Args:
        companies: List of company dicts (must have 'id' key)
        db: SupabaseClient instance

    Returns:
        Dict mapping company_id -> metadata dict
    """
    results = {}
    for company in companies:
        company_id = company['id']
        try:
            meta = compute_metadata(company_id, db)
            if meta:
                results[company_id] = meta
        except Exception as e:
            logger.warning(f"Failed to compute metadata for {company.get('name', company_id)}: {e}")

    return results
