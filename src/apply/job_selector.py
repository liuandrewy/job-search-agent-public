"""Select eligible jobs for auto-apply based on coverage and ATS provider."""

import logging
from datetime import datetime, timezone
from typing import Dict, List, Optional

from ..utils.token_extractor import extract_token
from ..processing.identity_phase_a import extract_requisition_id

logger = logging.getLogger(__name__)

INDUSTRY_ADJ = {'strong': 5, 'moderate': 0, 'weak': -20}

# Judge verdict ordering (higher index = better fit)
JUDGE_VERDICT_RANK = {
    'poor_fit': 0,
    'marginal': 1,
    'good_fit': 2,
    'strong_fit': 3,
}


def compute_coverage(rm: Dict) -> float:
    """Compute raw coverage from a requirement_matches row.

    Returns coverage 0-100, or -1 if ungradable (total=0).
    No industry adjustment — raw coverage only.
    """
    strong = rm.get('strong_match_count', 0) or 0
    match = rm.get('match_count', 0) or 0
    partial = rm.get('partial_count', 0) or 0
    gap = rm.get('gap_count', 0) or 0
    total = strong + match + partial + gap
    if total == 0:
        return -1
    raw = (strong * 1.0 + match * 0.75 + partial * 0.4) / total * 100
    return round(raw)


def _derive_ats_routing(job: Dict) -> Dict:
    """Extract provider, token, and job_id from a job record.

    Returns dict with _ats_provider, _ats_token, _ats_job_id.
    """
    source = job.get('source', '')
    provider = source.replace('_api', '')

    url = job.get('canonical_url') or job.get('outbound_url') or ''
    token_info = extract_token(url)
    token = token_info['token'] if token_info else ''

    job_id = extract_requisition_id(url, provider)

    return {
        '_ats_provider': provider,
        '_ats_token': token,
        '_ats_job_id': job_id,
    }


DEFAULT_LOCATION_BUCKETS = ['austin', 'sf_ny', 'remote']
LOCATION_PRIORITY = {'austin': 0, 'sf_ny': 1, 'remote': 2, 'seattle': 3, 'chi_atl': 4}


def fetch_eligible_jobs(db, min_coverage: float = 50,
                        limit: int = 400,
                        provider_filter: Optional[str] = None,
                        max_age_days: Optional[int] = None,
                        max_active_per_company: int = 2,
                        location_buckets: Optional[List[str]] = None) -> List[Dict]:
    """Fetch jobs eligible for auto-apply.

    Criteria:
    - triage_verdict = PASS
    - is_applied = false, application_id IS NULL
    - is_hidden = false, duplicate_of IS NULL
    - Has requirement_matches with coverage >= min_coverage
    - Judge review optional (included in output if available, not required)
    - Location matches one of location_buckets (default: austin, sf_ny, remote)
    - Company not already in applications or apply_queue (strict cross-run dedup)
    - last_seen_at within max_age_days (if specified)
    - Sorted: coverage descending, location priority as tiebreak

    Returns:
        List of job dicts with ATS routing fields added
    """
    if location_buckets is None:
        location_buckets = DEFAULT_LOCATION_BUCKETS
    try:
        # Step 1: Fetch candidate jobs (basic filters)
        # Compute cutoff once if needed (used inside _build_query)
        cutoff = None
        if max_age_days:
            from datetime import timedelta
            cutoff = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).isoformat()

        # NOTE: .range() mutates the query builder, so we rebuild each page
        def _build_query():
            q = db.client.table('jobs').select(
                'id, title, company_name, company_id, canonical_url, outbound_url, source, '
                'external_id, last_seen_at, location, description_full, salary_min, salary_max'
            ).eq('triage_verdict', 'PASS').eq(
                'is_applied', False
            ).is_('application_id', 'null').eq(
                'is_hidden', False
            ).is_('duplicate_of', 'null')
            if provider_filter:
                q = q.eq('source', f"{provider_filter}_api")
            if cutoff:
                q = q.gte('last_seen_at', cutoff)
            return q

        candidate_jobs = []
        page_size = 1000
        page_offset = 0
        while True:
            result = _build_query().range(page_offset, page_offset + page_size - 1).execute()
            batch = result.data or []
            candidate_jobs.extend(batch)
            if len(batch) < page_size:
                break
            page_offset += page_size

        if not candidate_jobs:
            logger.info("No candidate jobs found matching basic filters")
            return []

        logger.info(f"Found {len(candidate_jobs)} candidate jobs (basic filters)")

        # Step 1b: Exclude jobs already in apply_queue (any status — prevents re-queuing)
        previously_queued = _fetch_previously_queued_job_ids(db)
        if previously_queued:
            before = len(candidate_jobs)
            candidate_jobs = [j for j in candidate_jobs if j['id'] not in previously_queued]
            excluded = before - len(candidate_jobs)
            if excluded:
                logger.info(f"Excluded {excluded} jobs already in apply_queue from prior runs")

        # Step 1c: Cross-run company dedup — exclude companies that already have
        # max_active_per_company applications in jobs/apply_queue.
        # Uses company_id instead of company_name to avoid mismatches from
        # name variations (e.g. "Kasa" vs "Kasaliving", "Gatikaiinc" vs "Gatik AI").
        company_counts = _fetch_applied_company_counts(db)
        if company_counts:
            before = len(candidate_jobs)
            candidate_jobs = [
                j for j in candidate_jobs
                if company_counts.get(j.get('company_id'), 0) < max_active_per_company
            ]
            excluded = before - len(candidate_jobs)
            if excluded:
                logger.info(f"Excluded {excluded} jobs from companies with "
                            f">= {max_active_per_company} prior applications")

        # Step 1d: Filter by location bucket
        if location_buckets:
            from ..processing.filters import assign_location_bucket
            before = len(candidate_jobs)
            filtered = []
            for job in candidate_jobs:
                loc = job.get('location', '')
                if not loc:
                    continue
                bucket = assign_location_bucket(loc)
                if bucket and bucket in location_buckets:
                    job['_location_bucket'] = bucket
                    filtered.append(job)
            candidate_jobs = filtered
            excluded = before - len(candidate_jobs)
            if excluded:
                logger.info(f"Excluded {excluded} jobs outside location buckets {location_buckets}")

        # Step 2: Fetch requirement_matches for these jobs
        job_ids = [j['id'] for j in candidate_jobs]
        rm_map = _fetch_requirement_matches(db, job_ids)

        # Step 2b: Fetch judge_reviews (optional — included if available)
        judge_map = _fetch_judge_reviews(db, job_ids)

        # Step 3: Filter by coverage only
        eligible = []
        for job in candidate_jobs:
            rm = rm_map.get(job['id'])
            if not rm:
                continue
            coverage = compute_coverage(rm)
            if coverage < 0:
                continue  # ungradable
            if coverage < min_coverage:
                continue

            # Derive ATS routing (best-effort — not required for form-fill)
            routing = _derive_ats_routing(job)
            job.update(routing)
            job['_coverage'] = coverage
            # Attach judge data if available (not required)
            judge = judge_map.get(job['id'])
            if judge:
                job['_judge_verdict'] = judge.get('verdict', '')
                job['_judge_adj_coverage'] = judge.get('adjusted_coverage') or 0
            else:
                job['_judge_verdict'] = ''
                job['_judge_adj_coverage'] = None
            # Effective coverage: prefer judge adjusted score when available,
            # fall back to raw grader coverage otherwise
            job['_effective_coverage'] = (
                job['_judge_adj_coverage'] if job['_judge_adj_coverage'] is not None
                else coverage
            )
            eligible.append(job)

        # Sort: effective coverage descending (primary), location priority (tiebreak)
        bucket_priority = LOCATION_PRIORITY
        eligible.sort(key=lambda j: (
            -j['_effective_coverage'],
            bucket_priority.get(j.get('_location_bucket', ''), 99),
        ))

        # Deduplicate: one role per company per pass (keep highest coverage)
        seen_companies = set()
        deduped = []
        for job in eligible:
            company = (job.get('company_name') or '').lower().strip()
            if company in seen_companies:
                logger.debug(f"Skipping duplicate company {job.get('company_name')}: "
                            f"{job.get('title')} ({job['_effective_coverage']}%)")
                continue
            seen_companies.add(company)
            deduped.append(job)

        if len(deduped) < len(eligible):
            logger.info(f"Deduped {len(eligible)} → {len(deduped)} (one role per company)")

        eligible = deduped[:limit]

        logger.info(f"Selected {len(eligible)} eligible jobs "
                    f"(coverage >= {min_coverage}%)")
        return eligible

    except Exception as e:
        logger.error(f"Error fetching eligible jobs: {e}")
        return []


def _fetch_requirement_matches(db, job_ids: List[str]) -> Dict[str, Dict]:
    """Fetch latest requirement_matches for a list of job IDs.

    Returns dict mapping job_id -> requirement_matches row.
    Fetches in chunks to avoid Supabase query limits.
    """
    rm_map = {}
    chunk_size = 100
    for i in range(0, len(job_ids), chunk_size):
        chunk = job_ids[i:i + chunk_size]
        try:
            result = db.client.table('requirement_matches').select(
                'job_id, strong_match_count, match_count, partial_count, gap_count, industry_fit'
            ).in_('job_id', chunk).execute()

            if result.data:
                for row in result.data:
                    jid = row['job_id']
                    # Keep latest (in case multiple models scored)
                    if jid not in rm_map:
                        rm_map[jid] = row
        except Exception as e:
            logger.error(f"Error fetching requirement_matches chunk: {e}")

    return rm_map


def _fetch_previously_queued_job_ids(db) -> set:
    """Fetch all job IDs that have ever been in apply_queue (any status).

    Prevents re-queuing jobs that were already attempted (errored, skipped, applied).
    """
    try:
        result = db.client.table('apply_queue').select('job_id').execute()
        return {row['job_id'] for row in (result.data or [])}
    except Exception as e:
        logger.error(f"Error fetching queued job IDs: {e}")
        return set()


def _fetch_company_application_counts(db) -> Dict[str, int]:
    """Fetch count of active (non-rejected/withdrawn) applications per company.

    Returns dict mapping lowercased company_name -> count.
    """
    try:
        result = db.client.table('applications').select(
            'company_name, stage'
        ).not_.in_(
            'stage', ['rejected_app', 'rejected_interview', 'withdrawn', 'declined']
        ).execute()

        counts: Dict[str, int] = {}
        for row in (result.data or []):
            name = (row.get('company_name') or '').lower().strip()
            if name:
                counts[name] = counts.get(name, 0) + 1
        return counts
    except Exception as e:
        logger.error(f"Error fetching company application counts: {e}")
        return {}


def _fetch_applied_company_counts(db) -> Dict[str, int]:
    """Fetch application counts per company_id from jobs and apply_queue.

    Uses company_id (via the jobs table) instead of company_name to avoid
    name-mismatch false negatives (e.g. "Kasa" vs "Kasaliving").
    Returns dict mapping company_id -> number of distinct applied job_ids.
    """
    # Count distinct application_ids per company (not job_ids, since
    # duplicate jobs can share the same application_id).
    applied_per_company: Dict[str, set] = {}

    try:
        result = db.client.table('jobs').select(
            'company_id, application_id'
        ).not_.is_('application_id', 'null').execute()
        for row in (result.data or []):
            cid = row.get('company_id')
            aid = row.get('application_id')
            if cid and aid:
                applied_per_company.setdefault(cid, set()).add(aid)
    except Exception as e:
        logger.error(f"Error fetching application-linked company_ids from jobs: {e}")

    try:
        # Belt-and-suspenders: jobs with is_applied=True but no application_id
        result = db.client.table('jobs').select(
            'id, company_id'
        ).eq('is_applied', True).is_('application_id', 'null').execute()
        for row in (result.data or []):
            cid = row.get('company_id')
            jid = row.get('id')
            if cid and jid:
                applied_per_company.setdefault(cid, set()).add(jid)
    except Exception as e:
        logger.error(f"Error fetching applied company_ids from jobs: {e}")

    return {cid: len(aids) for cid, aids in applied_per_company.items()}


def _fetch_judge_reviews(db, job_ids: List[str]) -> Dict[str, Dict]:
    """Fetch judge_reviews for a list of job IDs.

    Returns dict mapping job_id -> judge_reviews row.
    """
    judge_map = {}
    chunk_size = 100
    for i in range(0, len(job_ids), chunk_size):
        chunk = job_ids[i:i + chunk_size]
        try:
            result = db.client.table('judge_reviews').select(
                'job_id, verdict, confidence, adjusted_coverage'
            ).in_('job_id', chunk).execute()

            if result.data:
                for row in result.data:
                    jid = row['job_id']
                    if jid not in judge_map:
                        judge_map[jid] = row
        except Exception as e:
            logger.error(f"Error fetching judge_reviews chunk: {e}")

    return judge_map


