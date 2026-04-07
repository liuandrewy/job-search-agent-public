"""Supabase client for job search agent storage.

Provides methods for interacting with the Supabase database including
pipeline runs, job storage, company management, and error logging.
"""

import logging
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any

from supabase import create_client, Client

from ..config import SUPABASE_URL, SUPABASE_SERVICE_KEY

logger = logging.getLogger(__name__)


def _normalize_company_name(name: str) -> str:
    """Normalize a company name for fuzzy matching during resolution.

    Strips suffixes (Inc, LLC, etc.), removes punctuation, lowercases.
    Same logic as scripts/company_dedup_merge.py:normalize_company_name.
    """
    if not name:
        return ""
    key = name.lower().replace("-", " ").replace("_", " ").strip()
    for suffix in [" inc", " llc", " ltd", " corp", " co",
                   " technologies", " technology"]:
        if key.endswith(suffix):
            key = key[: -len(suffix)].strip()
    key = re.sub(r"[^a-z0-9 ]", "", key).strip()
    key = re.sub(r" +", " ", key)
    return key

_client: Optional[Client] = None


def _safe_int(value) -> Optional[int]:
    """Convert a salary value to int, handling floats, numeric strings, and junk."""
    if value is None:
        return None
    try:
        return int(float(value))
    except (ValueError, TypeError):
        return None


def get_client() -> Client:
    """
    Get or create the Supabase client instance.

    Returns:
        Supabase client configured with service key

    Raises:
        ValueError: If SUPABASE_URL or SUPABASE_SERVICE_KEY not configured
    """
    global _client
    if _client is None:
        if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
            raise ValueError(
                "SUPABASE_URL and SUPABASE_SERVICE_KEY must be set in environment"
            )
        _client = create_client(SUPABASE_URL, SUPABASE_SERVICE_KEY)
    return _client


class SupabaseClient:
    """Client for all Supabase database operations."""

    def __init__(self):
        self.client = get_client()

    # Pipeline Run Management

    def cleanup_stale_runs(self, max_runtime_seconds: int = 1200) -> int:
        """
        Mark any stuck 'running' pipeline runs as failed.

        Runs that have been 'running' longer than max_runtime_seconds are
        assumed to have been killed (e.g., process crash or restart, OOM) without
        calling fail_pipeline_run(). This prevents stale runs from
        accumulating in the dashboard.

        Args:
            max_runtime_seconds: Max expected runtime before a run is stale

        Returns:
            Number of stale runs cleaned up
        """
        from datetime import timedelta
        cutoff = (datetime.now(timezone.utc) - timedelta(seconds=max_runtime_seconds)).isoformat()

        result = self.client.table('pipeline_runs').select('id, started_at').eq(
            'status', 'running'
        ).lt('started_at', cutoff).execute()

        count = 0
        for run in result.data:
            self.client.table('pipeline_runs').update({
                'status': 'failed',
                'completed_at': datetime.now(timezone.utc).isoformat(),
                'error_message': 'Stale run: process was killed before completion (OOM, crash, or restart)'
            }).eq('id', run['id']).execute()
            logger.warning(f"Cleaned up stale run {run['id']} (started {run['started_at']})")
            count += 1

        if count:
            logger.info(f"Cleaned up {count} stale pipeline run(s)")
        return count

    def create_pipeline_run(self) -> str:
        """
        Create a new pipeline run record.

        Returns:
            The UUID of the created run
        """
        result = self.client.table('pipeline_runs').insert({
            'status': 'running',
            'started_at': datetime.now(timezone.utc).isoformat()
        }).execute()

        run_id = result.data[0]['id']
        logger.info(f"Created pipeline run: {run_id}")
        return run_id

    def complete_pipeline_run(self, run_id: str, stats: Dict[str, int], source_stats: Optional[Dict] = None) -> None:
        """
        Mark a pipeline run as completed with statistics.

        Args:
            run_id: UUID of the pipeline run
            stats: Dict with keys: jobs_discovered, jobs_ingested, jobs_scored
            source_stats: Optional per-source analytics JSONB dict
        """
        update_data = {
            'status': 'completed',
            'completed_at': datetime.now(timezone.utc).isoformat(),
            'jobs_discovered': stats.get('jobs_discovered', 0),
            'jobs_new': stats.get('jobs_ingested', 0),  # Fix: was reading 'jobs_new' which was never set
            'jobs_scored': stats.get('jobs_scored', 0),
        }
        if source_stats is not None:
            update_data['source_stats'] = source_stats

        if source_stats is not None:
            logger.info(f"Saving source_stats with {len(source_stats)} sources: {list(source_stats.keys())}")

        self.client.table('pipeline_runs').update(update_data).eq('id', run_id).execute()

        logger.info(f"Completed pipeline run {run_id}: {stats}")

    def fail_pipeline_run(self, run_id: str, error: str) -> None:
        """
        Mark a pipeline run as failed.

        Args:
            run_id: UUID of the pipeline run
            error: Error message describing the failure
        """
        self.client.table('pipeline_runs').update({
            'status': 'failed',
            'completed_at': datetime.now(timezone.utc).isoformat(),
            'error_message': error[:1000]  # Truncate long errors
        }).eq('id', run_id).execute()

        logger.error(f"Failed pipeline run {run_id}: {error}")

    def log_pipeline_error(
        self,
        run_id: str,
        source: str,
        identifier: str,
        error_type: str,
        message: str,
        stack_trace: Optional[str] = None
    ) -> None:
        """
        Log an error that occurred during pipeline execution.

        Args:
            run_id: UUID of the pipeline run
            source: Source of the error (e.g., 'greenhouse', 'lever', 'scoring')
            identifier: Identifier for the failing item (e.g., company token, job ID)
            error_type: Type of error (e.g., 'api_error', 'parse_error')
            message: Human-readable error message
            stack_trace: Optional stack trace for debugging
        """
        self.client.table('pipeline_errors').insert({
            'run_id': run_id,
            'source': source,
            'identifier': identifier,
            'error_type': error_type,
            'message': message[:1000],
            'stack_trace': stack_trace[:5000] if stack_trace else None
        }).execute()

        logger.warning(f"Logged error for {source}/{identifier}: {message}")

    # Company Management

    def get_active_companies(self) -> List[Dict]:
        """
        Fetch all active companies from the database.
        Uses pagination to avoid Supabase's default 1000-row limit.

        Returns:
            List of company dicts with all fields
        """
        all_companies: List[Dict] = []
        page_size = 1000
        offset = 0

        while True:
            result = self.client.table('companies').select(
                'id, name, ats_provider, ats_token, zero_result_streak'
            ).eq(
                'is_active', True
            ).range(offset, offset + page_size - 1).execute()

            all_companies.extend(result.data)
            if len(result.data) < page_size:
                break
            offset += page_size

        logger.debug(f"Fetched {len(all_companies)} active companies")
        return all_companies

    def upsert_company(self, company_data: Dict) -> Dict:
        """
        Upsert a company record.

        If a canonical company with a matching name already exists under
        a different (ats_provider, ats_token), the new row is auto-linked
        via canonical_company_id so jobs resolve to the canonical.

        Args:
            company_data: Dict with keys:
                - name: Company name
                - ats_provider: 'greenhouse', 'lever', or 'ashby'
                - ats_token: Company's board token
                - careers_url: Optional careers page URL
                - is_active: Optional, defaults to True

        Returns:
            The upserted company record
        """
        data = {
            'name': company_data['name'],
            'ats_provider': company_data['ats_provider'],
            'ats_token': company_data['ats_token'],
            'careers_url': company_data.get('careers_url'),
            'is_active': company_data.get('is_active', True),
            'updated_at': datetime.now(timezone.utc).isoformat()
        }

        # Check if this exact (provider, token) already exists
        existing = self.client.table('companies').select('id').eq(
            'ats_provider', data['ats_provider']
        ).eq('ats_token', data['ats_token']).limit(1).execute()

        if not existing.data:
            # New company — check if a canonical match exists by name
            name_match = self.client.table('companies').select('id').ilike(
                'name', company_data['name']
            ).is_('canonical_company_id', 'null').limit(1).execute()
            if name_match.data:
                data['canonical_company_id'] = name_match.data[0]['id']
                logger.info(
                    f"Auto-linked new company {company_data['name']} "
                    f"({data['ats_provider']}/{data['ats_token']}) "
                    f"to canonical {name_match.data[0]['id']}"
                )

        result = self.client.table('companies').upsert(
            data,
            on_conflict='ats_provider,ats_token'
        ).execute()

        logger.debug(f"Upserted company: {company_data['name']}")
        return result.data[0]

    # Job Management

    def save_raw_jobs(self, run_id: str, jobs: List[Dict], batch_size: int = 100) -> int:
        """
        Upsert raw jobs from a pipeline run.

        Uses (source, apply_url) as the natural key. New jobs are inserted;
        existing jobs get their run_id, last_seen_at, and mutable fields
        updated. This keeps raw_jobs as a live market snapshot (~24K rows)
        instead of an ever-growing append log.

        Args:
            run_id: UUID of the pipeline run
            jobs: List of job dicts with keys:
                - source: Discovery source
                - title: Job title
                - apply_url: Application URL
                - snippet: Description snippet
                - company_token: Optional ATS company token
                - external_id: Optional external job ID
            batch_size: Number of jobs per upsert batch (default 500)

        Returns:
            Number of jobs upserted
        """
        if not jobs:
            return 0

        now = datetime.now(timezone.utc).isoformat()
        total_count = 0

        # Process in batches to avoid OOM
        total_batches = (len(jobs) - 1) // batch_size + 1
        for i in range(0, len(jobs), batch_size):
            batch_num = i // batch_size + 1
            batch = jobs[i:i + batch_size]
            records = []
            for job in batch:
                records.append({
                    'run_id': run_id,
                    'source': job['source'],
                    'title': job['title'],
                    'apply_url': job['apply_url'],
                    'snippet': job.get('description_snippet') or job.get('snippet', ''),
                    'company_token': job.get('company_token'),
                    'external_id': job.get('external_id'),
                    'raw_data': job.get('raw_payload') or job.get('raw_data', {}),
                    'last_seen_at': now,
                })

            max_retries = 3
            for attempt in range(1, max_retries + 1):
                try:
                    result = self.client.table('raw_jobs').upsert(
                        records, on_conflict='source,apply_url'
                    ).execute()
                    total_count += len(result.data)
                    break
                except Exception as e:
                    logger.error(
                        f"save_raw_jobs batch {batch_num}/{total_batches} attempt {attempt}/{max_retries} FAILED: {e}"
                    )
                    if attempt == max_retries:
                        raise
                    import time as _time
                    backoff = 5 * attempt
                    logger.info(f"Retrying batch {batch_num} in {backoff}s...")
                    _time.sleep(backoff)
                    # Recreate client to get a fresh connection
                    self.client = get_client()

            # Free raw payloads from processed jobs to reduce memory
            for job in batch:
                job.pop('raw_payload', None)
                job.pop('raw_data', None)

            # Log progress every 10 batches or on last batch
            if batch_num % 10 == 0 or batch_num == total_batches:
                logger.info(f"save_raw_jobs progress: batch {batch_num}/{total_batches} ({total_count}/{len(jobs)} jobs)")

        logger.info(f"Saved {total_count} raw jobs for run {run_id}")
        return total_count

    def resolve_company_id(self, job_data: Dict) -> tuple[Optional[str], Optional[str]]:
        """
        Resolve company_id and canonical name from job data.

        Follows canonical_company_id links so alias companies resolve
        to their canonical parent.

        Matching priority:
        1. Explicit company_id already in job_data
        2. Match by ats_token (exact) from company_token field
        3. Match by company_name (case-insensitive)

        Args:
            job_data: Job dict with company_name, company_token, source fields

        Returns:
            Tuple of (company_id, canonical_name) or (None, None)
        """
        # 1. Already has company_id
        if job_data.get('company_id'):
            return job_data['company_id'], None

        # 2. Match by ats_token (most reliable for ATS jobs)
        company_token = job_data.get('company_token')
        if company_token:
            result = self.client.table('companies').select(
                'id, name, canonical_company_id'
            ).eq('ats_token', company_token).limit(1).execute()
            if result.data:
                row = result.data[0]
                resolved_id = row.get('canonical_company_id') or row['id']
                # If canonical, fetch the canonical's name
                if row.get('canonical_company_id'):
                    canon = self.client.table('companies').select(
                        'name'
                    ).eq('id', resolved_id).limit(1).execute()
                    if canon.data:
                        return resolved_id, canon.data[0].get('name')
                return resolved_id, row.get('name')

        # 3. Fall back to case-insensitive name match
        company_name = job_data.get('company_name')
        if company_name:
            result = self.client.table('companies').select(
                'id, name, canonical_company_id'
            ).ilike('name', company_name).limit(1).execute()
            if result.data:
                row = result.data[0]
                resolved_id = row.get('canonical_company_id') or row['id']
                if row.get('canonical_company_id'):
                    canon = self.client.table('companies').select(
                        'name'
                    ).eq('id', resolved_id).limit(1).execute()
                    if canon.data:
                        return resolved_id, canon.data[0].get('name')
                return resolved_id, row.get('name')

            # 4. Normalized name fallback (strips Inc/LLC, punctuation)
            # Fetches all companies and matches in Python — only runs when
            # exact ilike fails, so rare.
            norm_input = _normalize_company_name(company_name)
            if norm_input:
                all_co = self.client.table('companies').select(
                    'id, name, canonical_company_id'
                ).is_('canonical_company_id', 'null').execute()
                for row in all_co.data:
                    if _normalize_company_name(row.get('name', '')) == norm_input:
                        return row['id'], row.get('name')

        return None, None

    def upsert_job(self, job_data: Dict) -> Dict:
        """
        Upsert a canonical job record.

        Automatically resolves company_id via token or name matching.

        Args:
            job_data: Dict with keys:
                - canonical_url: Normalized job URL (unique)
                - title: Job title
                - company_name: Company name
                - company_id: Optional company UUID
                - location: Job location
                - description_snippet: Description preview
                - posted_at: Optional posting date
                - source: Discovery source
                - external_id: Optional external ID
                - department: Optional department name
                - team: Optional team name
                - employment_type: Optional (Full-time, Part-time, etc.)
                - is_remote: Optional boolean
                - salary_min: Optional yearly salary minimum
                - salary_max: Optional yearly salary maximum
                - salary_currency: Optional currency code
                - salary_text: Optional display text for salary
                - description_html: Optional full HTML description

        Returns:
            The upserted job record
        """
        # Resolve company_id if not already set
        company_id, canonical_name = self.resolve_company_id(job_data)

        # Use canonical company name from companies table when available
        company_name = canonical_name or job_data['company_name']

        # Use description_html as full description if available
        description_full = job_data.get('description_html') or job_data.get('description_full')

        data = {
            'canonical_url': job_data['canonical_url'],
            'title': job_data['title'],
            'company_name': company_name,
            'company_id': company_id,
            'location': job_data.get('location'),
            'description_snippet': job_data.get('description_snippet', ''),
            'posted_at': job_data.get('posted_at'),
            'source': job_data['source'],
            'external_id': job_data.get('external_id'),
            'department': job_data.get('department'),
            'team': job_data.get('team'),
            'employment_type': job_data.get('employment_type'),
            'is_remote': job_data.get('is_remote', False),
            'salary_min': _safe_int(job_data.get('salary_min')),
            'salary_max': _safe_int(job_data.get('salary_max')),
            'salary_currency': job_data.get('salary_currency'),
            'salary_text': job_data.get('salary_text'),
            'role_tier': job_data.get('role_tier', 'primary'),
            'location_bucket': job_data.get('location_bucket'),
            'search_track': job_data.get('search_track'),
            'updated_at': datetime.now(timezone.utc).isoformat()
        }

        if 'passes_title_filter' in job_data:
            data['passes_title_filter'] = job_data['passes_title_filter']

        if description_full:
            data['description_full'] = description_full
            data['enriched_at'] = datetime.now(timezone.utc).isoformat()

        result = self.client.table('jobs').upsert(
            data,
            on_conflict='canonical_url'
        ).execute()

        logger.debug(f"Upserted job: {job_data['title']}")
        return result.data[0]

    def batch_resolve_company_ids(self) -> Dict[str, Dict[str, str]]:
        """Build lookup maps for resolving company IDs and canonical names.

        Follows canonical_company_id links so that alias companies resolve
        to their canonical parent automatically.

        Returns:
            Dict with lookup maps:
                - 'by_token': {ats_token: company_id}
                - 'by_name': {name_lower: company_id}
                - 'canonical_name_by_id': {company_id: canonical_name}
                - 'canonical_name_by_token': {ats_token: canonical_name}
        """
        page_size = 1000
        all_companies = []
        offset = 0
        while True:
            page = (self.client.table('companies')
                .select('id, name, ats_token, canonical_company_id')
                .range(offset, offset + page_size - 1)
                .execute())
            all_companies.extend(page.data)
            if len(page.data) < page_size:
                break
            offset += page_size

        # Build a map of id -> canonical name for canonical (non-alias) companies
        id_to_name = {}
        for c in all_companies:
            if not c.get('canonical_company_id'):
                id_to_name[c['id']] = c.get('name', '')

        by_token = {}
        by_name = {}
        by_normalized_name = {}
        canonical_name_by_id = {}
        canonical_name_by_token = {}
        for c in all_companies:
            # Resolve to canonical company if this is an alias
            resolved_id = c.get('canonical_company_id') or c['id']
            resolved_name = id_to_name.get(resolved_id, c.get('name', ''))

            if c.get('ats_token'):
                by_token[c['ats_token']] = resolved_id
                if resolved_name:
                    canonical_name_by_token[c['ats_token']] = resolved_name
            if c.get('name'):
                # Exact (lowered) name lookup
                name_lower = c['name'].lower()
                if name_lower not in by_name or not c.get('canonical_company_id'):
                    by_name[name_lower] = resolved_id
                # Normalized name lookup (strips Inc/LLC, punctuation, etc.)
                norm = _normalize_company_name(c['name'])
                if norm and (norm not in by_normalized_name
                             or not c.get('canonical_company_id')):
                    by_normalized_name[norm] = resolved_id
                canonical_name_by_id[resolved_id] = resolved_name

        logger.debug(f"Built company lookup: {len(by_token)} tokens, "
                     f"{len(by_name)} names, {len(by_normalized_name)} normalized")
        return {
            'by_token': by_token,
            'by_name': by_name,
            'by_normalized_name': by_normalized_name,
            'canonical_name_by_id': canonical_name_by_id,
            'canonical_name_by_token': canonical_name_by_token,
        }

    def batch_upsert_jobs(
        self,
        jobs: List[Dict],
        company_lookup: Dict[str, Dict[str, str]],
        batch_size: int = 50,
    ) -> int:
        """Batch upsert jobs using pre-built company lookup (no per-job DB calls).

        Args:
            jobs: List of job dicts (same schema as upsert_job)
            company_lookup: Dict from batch_resolve_company_ids()
            batch_size: Records per upsert call

        Returns:
            Number of jobs upserted
        """
        if not jobs:
            return 0

        by_token = company_lookup.get('by_token', {})
        by_name = company_lookup.get('by_name', {})
        by_normalized_name = company_lookup.get('by_normalized_name', {})
        canonical_name_by_id = company_lookup.get('canonical_name_by_id', {})
        canonical_name_by_token = company_lookup.get('canonical_name_by_token', {})
        now = datetime.now(timezone.utc).isoformat()
        total = 0

        total_batches = (len(jobs) - 1) // batch_size + 1
        for i in range(0, len(jobs), batch_size):
            batch_num = i // batch_size + 1
            batch = jobs[i:i + batch_size]
            records = []
            for job in batch:
                # Resolve company_id from lookup
                company_id = job.get('company_id')
                if not company_id and job.get('company_token'):
                    company_id = by_token.get(job['company_token'])
                if not company_id and job.get('company_name'):
                    company_id = by_name.get(job['company_name'].lower())
                # Fallback: normalized name (strips Inc/LLC, punctuation)
                if not company_id and job.get('company_name'):
                    company_id = by_normalized_name.get(
                        _normalize_company_name(job['company_name'])
                    )

                # Use canonical company name from companies table when available
                company_name = job['company_name']
                if company_id and company_id in canonical_name_by_id:
                    company_name = canonical_name_by_id[company_id]
                elif job.get('company_token') and job['company_token'] in canonical_name_by_token:
                    company_name = canonical_name_by_token[job['company_token']]

                description_full = job.get('description_html') or job.get('description_full')

                record = {
                    'canonical_url': job['canonical_url'],
                    'title': job['title'],
                    'company_name': company_name,
                    'company_id': company_id,
                    'location': job.get('location'),
                    'description_snippet': job.get('description_snippet', ''),
                    'posted_at': job.get('posted_at'),
                    'source': job['source'],
                    'external_id': job.get('external_id'),
                    'department': job.get('department'),
                    'team': job.get('team'),
                    'employment_type': job.get('employment_type'),
                    'is_remote': job.get('is_remote', False),
                    'salary_min': _safe_int(job.get('salary_min')),
                    'salary_max': _safe_int(job.get('salary_max')),
                    'salary_currency': job.get('salary_currency'),
                    'salary_text': job.get('salary_text'),
                    'role_tier': job.get('role_tier', 'primary'),
                    'location_bucket': job.get('location_bucket'),
                    'search_track': job.get('search_track'),
                    'updated_at': now,
                }
                if 'passes_title_filter' in job:
                    record['passes_title_filter'] = job['passes_title_filter']
                if description_full:
                    record['description_full'] = description_full
                    record['enriched_at'] = now
                if job.get('_duplicate_of'):
                    record['duplicate_of'] = job['_duplicate_of']
                records.append(record)

            max_retries = 3
            for attempt in range(1, max_retries + 1):
                try:
                    result = self.client.table('jobs').upsert(
                        records, on_conflict='canonical_url'
                    ).execute()
                    total += len(result.data)
                    break
                except Exception as e:
                    logger.error(
                        f"batch_upsert_jobs batch {batch_num}/{total_batches} attempt {attempt}/{max_retries} FAILED: {e}"
                    )
                    if attempt == max_retries:
                        if records:
                            logger.error(f"  First record in failed batch: {records[0].get('canonical_url', 'N/A')}")
                        raise
                    import time as _time
                    backoff = 5 * attempt
                    logger.info(f"Retrying batch {batch_num} in {backoff}s...")
                    _time.sleep(backoff)

            if batch_num % 5 == 0 or batch_num == total_batches:
                logger.info(f"batch_upsert_jobs progress: batch {batch_num}/{total_batches} ({total} jobs upserted)")

        logger.info(f"Batch upserted {total} jobs")
        return total

    def get_unscored_jobs(self, limit: Optional[int] = None) -> List[Dict]:
        """
        Fetch jobs that haven't been scored yet.

        Args:
            limit: Maximum number of jobs to return. None = no limit (fetch all).

        Returns:
            List of job dicts without fit_category
        """
        query = self.client.table('jobs').select('*').is_('fit_category', 'null')

        if limit is not None:
            query = query.limit(limit)

        result = query.execute()

        logger.debug(f"Fetched {len(result.data)} unscored jobs")
        return result.data

    def update_job_score(
        self,
        job_id: str,
        fit_category: str,
        fit_reasoning: str
    ) -> None:
        """
        Update a job's fit score.

        Args:
            job_id: UUID of the job
            fit_category: 'high', 'medium', 'low', or 'exclude'
            fit_reasoning: LLM's reasoning for the categorization
        """
        self.client.table('jobs').update({
            'fit_category': fit_category,
            'fit_reasoning': fit_reasoning,
            'scored_at': datetime.now(timezone.utc).isoformat()
        }).eq('id', job_id).execute()

        logger.debug(f"Updated score for job {job_id}: {fit_category}")

    def link_raw_to_canonical(self, raw_job_id: str, canonical_job_id: str) -> None:
        """
        Create a link between a raw job and its canonical job.

        Args:
            raw_job_id: UUID of the raw job
            canonical_job_id: UUID of the canonical job
        """
        self.client.table('job_sources').insert({
            'raw_job_id': raw_job_id,
            'job_id': canonical_job_id
        }).execute()

    def link_run_raw_to_canonical(self, run_id: str) -> int:
        """
        Batch-link raw_jobs to canonical jobs for a given run.

        Matches raw_jobs to jobs by apply_url -> canonical_url.
        Only fetches the run's raw_jobs and the matching canonical jobs
        (not the full jobs table) to minimize disk IO.

        Args:
            run_id: Pipeline run ID to link raw jobs for

        Returns:
            Number of links created
        """
        from src.utils.url_normalizer import normalize_url

        page_size = 1000

        # 1. Fetch only this run's raw_jobs and normalize URLs in Python
        logger.info("link_raw_to_canonical: step 1 - fetching run's raw jobs")
        raw_entries = []  # list of (raw_id, normalized_url)
        offset = 0
        while True:
            page = (self.client.table('raw_jobs')
                .select('id, apply_url')
                .eq('run_id', run_id)
                .order('id')
                .range(offset, offset + page_size - 1)
                .execute())
            if not page.data:
                break
            for raw in page.data:
                url = raw.get('apply_url')
                if url:
                    canonical = normalize_url(url)
                    if canonical:
                        raw_entries.append((raw['id'], canonical))
            if len(page.data) < page_size:
                break
            offset += page_size
        logger.info(f"link_raw_to_canonical: fetched {len(raw_entries)} raw jobs with URLs")

        if not raw_entries:
            logger.info(f"No raw jobs with URLs for run {run_id}")
            return 0

        # 2. Build normalized_url -> [raw_ids] map and fetch only matching canonical jobs
        url_to_raw_ids: Dict[str, List[str]] = {}
        for raw_id, canonical in raw_entries:
            url_to_raw_ids.setdefault(canonical, []).append(raw_id)

        unique_urls = list(url_to_raw_ids.keys())
        logger.info(f"link_raw_to_canonical: step 2 - looking up {len(unique_urls)} unique canonical URLs")

        canonical_map: Dict[str, str] = {}  # canonical_url -> job_id
        for i in range(0, len(unique_urls), 200):
            batch = unique_urls[i:i + 200]
            page = (self.client.table('jobs')
                .select('id, canonical_url')
                .in_('canonical_url', batch)
                .execute())
            for j in page.data:
                canonical_map[j['canonical_url']] = j['id']

        logger.info(f"link_raw_to_canonical: matched {len(canonical_map)} canonical URLs to jobs")

        # 3. Build link records
        links = []
        seen_links = set()
        for url, job_id in canonical_map.items():
            for raw_id in url_to_raw_ids.get(url, []):
                link_key = (raw_id, job_id)
                if link_key not in seen_links:
                    seen_links.add(link_key)
                    links.append({'raw_job_id': raw_id, 'job_id': job_id})

        # 4. Batch insert links
        if links:
            total_link_batches = (len(links) - 1) // 500 + 1
            logger.info(f"link_raw_to_canonical: step 3 - inserting {len(links)} links in {total_link_batches} batches")
            for i in range(0, len(links), 500):
                batch_num = i // 500 + 1
                batch = links[i:i + 500]
                try:
                    self.client.table('job_sources').upsert(
                        batch, on_conflict='raw_job_id,job_id'
                    ).execute()
                except Exception as e:
                    logger.error(f"link_raw_to_canonical batch {batch_num}/{total_link_batches} FAILED: {e}")
                    raise

        logger.info(f"Linked {len(links)} raw jobs to canonical jobs for run {run_id}")
        return len(links)

    def insert_dedupe_decisions(self, decisions: List[Dict], batch_size: int = 200) -> int:
        """Insert dedupe decision audit rows in batches.

        Args:
            decisions: List of dedupe decision dicts
            batch_size: Rows per insert call

        Returns:
            Number of decisions inserted
        """
        if not decisions:
            return 0

        inserted = 0
        total_batches = (len(decisions) - 1) // batch_size + 1

        for i in range(0, len(decisions), batch_size):
            batch_num = i // batch_size + 1
            batch = decisions[i:i + batch_size]
            try:
                result = self.client.table('dedupe_decisions').insert(batch).execute()
                inserted += len(result.data) if result.data is not None else len(batch)
            except Exception as e:
                logger.error(f"insert_dedupe_decisions batch {batch_num}/{total_batches} FAILED: {e}")
                raise

        logger.info(f"Inserted {inserted} dedupe decision rows")
        return inserted

    # Utility Methods

    def get_recent_runs(self, limit: int = 10) -> List[Dict]:
        """
        Get recent pipeline runs for dashboard display.

        Args:
            limit: Maximum number of runs to return

        Returns:
            List of run dicts ordered by started_at descending
        """
        result = self.client.table('pipeline_runs').select('*').order(
            'started_at', desc=True
        ).limit(limit).execute()

        return result.data

    def get_jobs_by_category(
        self,
        category: Optional[str] = None,
        limit: int = 50
    ) -> List[Dict]:
        """
        Get jobs filtered by fit category.

        Args:
            category: Optional fit category to filter by
            limit: Maximum number of jobs to return

        Returns:
            List of job dicts ordered by updated_at descending
        """
        query = self.client.table('jobs').select('*')

        if category:
            query = query.eq('fit_category', category)

        result = query.order('updated_at', desc=True).limit(limit).execute()
        return result.data

    def get_pipeline_errors(
        self,
        run_id: Optional[str] = None,
        limit: int = 100
    ) -> List[Dict]:
        """
        Get pipeline errors, optionally filtered by run.

        Args:
            run_id: Optional run ID to filter by
            limit: Maximum number of errors to return

        Returns:
            List of error dicts ordered by created_at descending
        """
        query = self.client.table('pipeline_errors').select('*')

        if run_id:
            query = query.eq('run_id', run_id)

        result = query.order('created_at', desc=True).limit(limit).execute()
        return result.data

    # Token Health

    def update_zero_result_streaks(
        self,
        companies_with_results: set,
        companies_scraped: set,
        run_id: str
    ) -> int:
        """
        Update zero_result_streak for companies after a pipeline run.

        Companies that had filtered results get their streak reset to 0.
        Companies that were scraped but had zero results get incremented.
        When a company hits streak of 3, a pipeline_error is logged.

        Args:
            companies_with_results: Set of company IDs that had >=1 filtered job
            companies_scraped: Set of company IDs that were scraped this run
            run_id: Pipeline run ID for error logging

        Returns:
            Number of companies that hit the streak threshold
        """
        newly_flagged = 0
        CHUNK = 200  # PostgREST URL length limit on IN clauses

        # Batch reset streaks for companies with results (chunked)
        if companies_with_results:
            id_list = list(companies_with_results)
            for i in range(0, len(id_list), CHUNK):
                self.client.table('companies').update({
                    'zero_result_streak': 0
                }).in_('id', id_list[i:i + CHUNK]).execute()

        # Batch fetch current streaks for zero-result companies (chunked)
        zero_result_ids = companies_scraped - companies_with_results
        if not zero_result_ids:
            return 0

        zero_id_list = list(zero_result_ids)
        all_data = []
        for i in range(0, len(zero_id_list), CHUNK):
            result = self.client.table('companies').select(
                'id, name, ats_token, ats_provider, zero_result_streak'
            ).in_('id', zero_id_list[i:i + CHUNK]).execute()
            all_data.extend(result.data or [])

        if not all_data:
            return 0

        # Batch increment streaks grouped by new value (update instead of upsert
        # to avoid NOT NULL constraint on name column)
        threshold_companies = []
        by_streak = {}  # new_streak -> [id, ...]
        for company in all_data:
            new_streak = (company.get('zero_result_streak') or 0) + 1
            by_streak.setdefault(new_streak, []).append(company['id'])
            if new_streak == 3:
                threshold_companies.append(company)

        for streak_val, ids in by_streak.items():
            for i in range(0, len(ids), CHUNK):
                self.client.table('companies').update({
                    'zero_result_streak': streak_val,
                }).in_('id', ids[i:i + CHUNK]).execute()

        # Flag companies that hit the threshold of 3
        for company in threshold_companies:
            newly_flagged += 1
            try:
                self.log_pipeline_error(
                    run_id,
                    'token_health',
                    company['ats_token'],
                    'zero_result_streak',
                    f"{company['name']} ({company['ats_provider']}/{company['ats_token']}): "
                    f"3 consecutive runs with 0 relevant jobs"
                )
            except Exception as e:
                logger.error(f"Failed to log zero-result streak for {company['name']}: {e}")

        if newly_flagged:
            logger.warning(f"{newly_flagged} companies hit zero-result streak threshold")
        return newly_flagged

    def get_token_health_summary(self) -> Dict:
        """
        Get aggregate token health data for dashboard display.

        Returns:
            Dict with:
                - mismatched: count of token_mismatch errors from latest audit
                - dead: count of token_dead errors from latest audit
                - zero_result_streaks: count of companies with streak >= 3
                - details: list of flagged companies with issue info
        """
        # Audit results (from most recent audit run)
        audit_errors = self.client.table('pipeline_errors').select(
            'identifier, error_type, message'
        ).eq(
            'source', 'token_audit'
        ).execute()

        mismatched = sum(1 for e in audit_errors.data if e['error_type'] == 'token_mismatch')
        dead = sum(1 for e in audit_errors.data if e['error_type'] == 'token_dead')

        # Zero-result streaks from companies table
        streak_companies = self.client.table('companies').select(
            'id, name, ats_provider, ats_token, zero_result_streak'
        ).gte('zero_result_streak', 3).eq('is_active', True).execute()

        # Build unified details list
        details = []

        for e in audit_errors.data:
            details.append({
                'token': e['identifier'],
                'issue': e['error_type'],
                'message': e['message'],
                'source': 'audit',
            })

        for c in streak_companies.data:
            # Skip if already flagged by audit
            if any(d['token'] == c['ats_token'] for d in details):
                continue
            details.append({
                'company_id': c['id'],
                'company_name': c['name'],
                'provider': c['ats_provider'],
                'token': c['ats_token'],
                'issue': 'zero_result_streak',
                'streak': c['zero_result_streak'],
                'message': f"{c['zero_result_streak']} consecutive runs with 0 relevant jobs",
                'source': 'pipeline',
            })

        return {
            'mismatched': mismatched,
            'dead': dead,
            'zero_result_streaks': len(streak_companies.data),
            'details': details,
        }

    # Company Enrichment

    def get_unenriched_companies(self, limit: int = 50) -> List[Dict]:
        """
        Fetch active companies that have no ATS provider detected yet.

        Args:
            limit: Maximum number of companies to return

        Returns:
            List of company dicts with NULL ats_provider
        """
        result = self.client.table('companies').select('*').eq(
            'is_active', True
        ).is_('ats_provider', 'null').limit(limit).execute()

        logger.debug(f"Fetched {len(result.data)} unenriched companies")
        return result.data

    def update_company_ats(
        self,
        company_id: str,
        provider: str,
        token: str,
        method: str
    ) -> None:
        """
        Save ATS discovery result for a company.

        Args:
            company_id: UUID of the company
            provider: ATS provider name (greenhouse, lever, ashby, etc.)
            token: ATS board token/slug
            method: Discovery method that found this (e.g. 'careers_url', 'slug_prober')
        """
        self.client.table('companies').update({
            'ats_provider': provider,
            'ats_token': token,
            'updated_at': datetime.now(timezone.utc).isoformat(),
        }).eq('id', company_id).execute()

        logger.info(f"Updated company {company_id} ATS: {provider}/{token} (via {method})")

    # ── Discovery Candidates ──

    def upsert_discovery_candidate(self, candidate: Dict) -> Dict:
        """Upsert into discovery_candidates staging table. Merges roles on re-see."""
        name = candidate['name']
        roles = candidate.get('roles_found', [])
        now = datetime.now(timezone.utc).isoformat()

        existing = self.client.table('discovery_candidates').select(
            'id, roles_found, times_seen'
        ).eq('name', name).execute()

        if existing.data:
            row = existing.data[0]
            merged_roles = list(set((row.get('roles_found') or []) + roles))
            result = self.client.table('discovery_candidates').update({
                'roles_found': merged_roles,
                'times_seen': (row.get('times_seen') or 1) + 1,
                'last_seen_at': now,
            }).eq('id', row['id']).execute()
        else:
            result = self.client.table('discovery_candidates').insert({
                'name': name,
                'roles_found': roles,
                'location': candidate.get('location'),
                'source_round': candidate.get('source_round'),
                'notes': candidate.get('notes'),
                'first_seen_at': now,
                'last_seen_at': now,
            }).execute()

        return result.data[0] if result.data else {}

    def get_unenriched_candidates(self, limit: int = 100) -> List[Dict]:
        """Fetch discovery candidates not promoted/dismissed and without ATS."""
        result = self.client.table('discovery_candidates').select('*').is_(
            'promoted_at', 'null'
        ).is_(
            'dismissed_at', 'null'
        ).is_(
            'ats_platform', 'null'
        ).order('last_seen_at', desc=True).limit(limit).execute()
        return result.data

    def promote_candidate(
        self, candidate_id: str, provider: str, token: str, method: str
    ) -> Dict:
        """Promote a discovery candidate to the companies table."""
        now = datetime.now(timezone.utc).isoformat()
        cand = self.client.table('discovery_candidates').select('*').eq(
            'id', candidate_id
        ).execute()
        if not cand.data:
            raise ValueError(f"Candidate {candidate_id} not found")
        cand = cand.data[0]

        self.client.table('discovery_candidates').update({
            'ats_platform': f'{provider}/{token}',
            'promoted_at': now,
        }).eq('id', candidate_id).execute()

        company = self.upsert_company({
            'name': cand['name'],
            'ats_provider': provider,
            'ats_token': token,
            'is_active': True,
        })
        if company.get('id'):
            self.update_company_ats(company['id'], provider, token, method)

        logger.info(f"Promoted candidate '{cand['name']}' -> {provider}/{token}")
        return company

    def update_candidate_ats(
        self, candidate_id: str, ats_platform: str, notes: str = None
    ) -> None:
        """Update a candidate's ATS platform without promoting."""
        data = {'ats_platform': ats_platform,
                'last_seen_at': datetime.now(timezone.utc).isoformat()}
        if notes:
            data['notes'] = notes
        self.client.table('discovery_candidates').update(data).eq(
            'id', candidate_id
        ).execute()

    def update_company_metadata(self, company_id: str, metadata: Dict) -> None:
        """
        Save computed metadata for a company.

        Args:
            company_id: UUID of the company
            metadata: Dict with any of: open_role_count, previous_role_count,
                      department_distribution, location_footprint,
                      salary_range_min, salary_range_max, domain
        """
        update = {
            'updated_at': datetime.now(timezone.utc).isoformat(),
        }

        allowed_fields = {
            'open_role_count', 'previous_role_count',
            'open_role_count_updated_at',
            'department_distribution', 'location_footprint',
            'salary_range_min', 'salary_range_max', 'domain',
        }

        for key, value in metadata.items():
            if key in allowed_fields:
                update[key] = value

        self.client.table('companies').update(update).eq('id', company_id).execute()

        logger.debug(f"Updated metadata for company {company_id}: {list(metadata.keys())}")

    def auto_hide_jobs(self, score_threshold: int = 2, stale_days: int = 30) -> Dict:
        """Auto-hide low-scored and stale jobs that aren't applied/tracked.

        Args:
            score_threshold: Hide jobs with resume_fit_score <= this value
            stale_days: Hide jobs not updated in this many days

        Returns:
            Dict with keys: low_score, stale (counts of newly hidden jobs)
        """
        from datetime import timedelta

        # 1. Hide low-scored jobs (not already hidden, not applied/tracked)
        low_score_result = (
            self.client.table('jobs')
            .update({'is_hidden': True})
            .eq('is_hidden', False)
            .eq('is_applied', False)
            .is_('application_id', 'null')
            .lte('resume_fit_score', score_threshold)
            .execute()
        )
        low_count = len(low_score_result.data)

        # 2. Hide stale jobs (not updated in stale_days, not hidden/applied/tracked)
        cutoff = (datetime.now(timezone.utc) - timedelta(days=stale_days)).isoformat()
        stale_result = (
            self.client.table('jobs')
            .update({'is_hidden': True})
            .eq('is_hidden', False)
            .eq('is_applied', False)
            .is_('application_id', 'null')
            .lt('updated_at', cutoff)
            .execute()
        )
        stale_count = len(stale_result.data)

        logger.info(f"Auto-hide: {low_count} low-score (≤{score_threshold}), {stale_count} stale (>{stale_days}d)")
        return {'low_score': low_count, 'stale': stale_count}

    def pre_upsert_title_dedup(self, jobs: List[Dict], company_lookup: Dict) -> int:
        """Mark incoming jobs as duplicates of existing DB jobs, in memory, before upsert.

        For each incoming job, checks if a job with the same (title, company_name) already
        exists in the DB (with duplicate_of IS NULL). If so, sets job['_duplicate_of'] to
        the elected primary's ID. Also removes within-batch title duplicates (same title +
        company in the incoming batch) - keeps the first, drops the rest.

        This runs BEFORE batch_upsert_jobs so it can't be skipped by pipeline timeout.

        Args:
            jobs: List of incoming job dicts (mutated in place - _duplicate_of set, batch dupes removed)
            company_lookup: Dict from batch_resolve_company_ids() with keys:
                by_token, by_name, canonical_name_by_id, canonical_name_by_token

        Returns:
            Number of incoming jobs marked as duplicates or removed
        """
        if not jobs:
            return 0

        by_token = company_lookup.get('by_token', {})
        by_name = company_lookup.get('by_name', {})
        by_normalized_name = company_lookup.get('by_normalized_name', {})
        canonical_name_by_id = company_lookup.get('canonical_name_by_id', {})
        canonical_name_by_token = company_lookup.get('canonical_name_by_token', {})

        # Resolve canonical company names using same priority as batch_upsert_jobs.
        canonical_company_by_index: List[str] = []
        unique_companies: set[str] = set()
        for job in jobs:
            company_id = job.get('company_id')
            if not company_id and job.get('company_token'):
                company_id = by_token.get(job['company_token'])
            if not company_id and job.get('company_name'):
                company_id = by_name.get(job['company_name'].lower())
            if not company_id and job.get('company_name'):
                company_id = by_normalized_name.get(
                    _normalize_company_name(job['company_name'])
                )

            canonical_company = job.get('company_name') or ''
            if company_id and company_id in canonical_name_by_id:
                canonical_company = canonical_name_by_id[company_id]
            elif job.get('company_token') and job['company_token'] in canonical_name_by_token:
                canonical_company = canonical_name_by_token[job['company_token']]

            canonical_company_by_index.append(canonical_company)
            if canonical_company:
                unique_companies.add(canonical_company)

        # Fetch existing primaries for incoming companies in batched IN queries.
        all_existing: List[Dict] = []
        company_batch_size = 100
        company_names = list(unique_companies)
        for i in range(0, len(company_names), company_batch_size):
            batch = company_names[i:i + company_batch_size]
            result = (
                self.client.table('jobs')
                .select(
                    'id, title, company_name, is_applied, application_id, first_seen_at, '
                    'duplicate_of, is_hidden, resume_fit_score, location_bucket, canonical_url'
                )
                .in_('company_name', batch)
                .is_('duplicate_of', 'null')
                .execute()
            )
            if result.data:
                all_existing.extend(result.data)

        existing_index: dict[tuple[str, str], list[dict]] = {}
        for row in all_existing:
            key = (
                (row.get('title') or '').strip().lower(),
                (row.get('company_name') or '').strip().lower(),
            )
            if not key[0] or not key[1]:
                continue
            existing_index.setdefault(key, []).append(row)

        matched_existing = 0
        matched_indices: set[int] = set()
        for idx, job in enumerate(jobs):
            key = (
                (job.get('title') or '').strip().lower(),
                (canonical_company_by_index[idx] or '').strip().lower(),
            )
            if not key[0] or not key[1]:
                continue
            if key in existing_index:
                primary = self._elect_dedup_primary(existing_index[key][:])
                incoming_url = (job.get('canonical_url') or '').strip()
                primary_url = (primary.get('canonical_url') or '').strip()
                if incoming_url and incoming_url == primary_url:
                    continue  # skip self-reference: job is its own primary
                job['_duplicate_of'] = primary['id']
                matched_existing += 1
                matched_indices.add(idx)

        # Within-batch dedup for jobs not already matched to existing DB rows.
        seen_batch: Dict[tuple[str, str], Dict] = {}
        kept_jobs: List[Dict] = []
        removed_within_batch = 0
        for idx, job in enumerate(jobs):
            if idx in matched_indices:
                kept_jobs.append(job)
                continue

            key = (
                (job.get('title') or '').strip().lower(),
                (canonical_company_by_index[idx] or '').strip().lower(),
            )
            if not key[0] or not key[1]:
                kept_jobs.append(job)
                continue

            if key in seen_batch:
                removed_within_batch += 1
                primary_job = seen_batch[key]
                logger.info(
                    "Pre-upsert title dedup removed within-batch duplicate: title='%s' company='%s' duplicate_url='%s' primary_url='%s'",
                    job.get('title'),
                    canonical_company_by_index[idx],
                    job.get('canonical_url') or job.get('apply_url') or 'unknown',
                    primary_job.get('canonical_url') or primary_job.get('apply_url') or 'unknown',
                )
                continue

            seen_batch[key] = job
            kept_jobs.append(job)

        if removed_within_batch:
            jobs[:] = kept_jobs

        total = matched_existing + removed_within_batch
        if total:
            logger.info(
                "Pre-upsert title dedup complete: %d matched existing, %d removed within batch",
                matched_existing,
                removed_within_batch,
            )
        return total

    def mark_title_duplicates(self, title_company_pairs: List[tuple]) -> int:
        """Mark duplicate jobs by (title, company_name) grouping.

        Two passes:
        1. Exact pass — groups by normalized title (abbreviation-expanded) within same company.
        2. Fuzzy pass — for pairs not merged in pass 1, queries same-company jobs and
           applies SequenceMatcher similarity >= 0.95 with seniority guard.

        Args:
            title_company_pairs: List of (title, company_name) tuples from recently upserted jobs

        Returns:
            Number of jobs newly marked as duplicates
        """
        if not title_company_pairs:
            return 0

        from ..processing.fuzzy_dedup_utils import normalize_company_for_dedup as _norm_company

        # Build fuzzy groups: map fuzzy-normalized (title, company) → set of raw strip/lower titles.
        # This lets us query the DB with raw titles (which match the RPC's lower(btrim(title)))
        # while still grouping abbreviation variants together.
        # Company names are normalized (strip "Careers"/"Jobs"/suffixes + alias map)
        # to catch cross-source dupes like "Realtor.com" vs "Realtor.com Careers".
        fuzzy_groups: dict[tuple[str, str], set[str]] = {}
        for t, c in title_company_pairs:
            if not t or not c:
                continue
            raw_title = t.strip().lower()
            fuzzy_title = self._normalize_title_for_dedup(t)
            company_norm = _norm_company(c)
            key = (fuzzy_title, company_norm)
            fuzzy_groups.setdefault(key, set()).add(raw_title)

        if not fuzzy_groups:
            return 0

        marked = 0
        pending_updates: List[Dict] = []
        handled_normalized_keys: set[tuple[str, str]] = set()  # normalized keys handled by Tier 1
        tier1_succeeded = False  # True iff bulk RPC completed without exception

        # --- Tier 1: Bulk RPC for raw-title duplicates (~95% of groups) ---
        try:
            bulk_result = self.client.rpc('find_all_exact_title_duplicates', {}).execute()
            bulk_data = getattr(bulk_result, 'data', None)
            if not isinstance(bulk_data, list):
                raise ValueError(f"Unexpected RPC result type: {type(bulk_data)}")

            # Group results by (title_lower, company_lower) from SQL
            sql_groups: dict[tuple[str, str], list[dict]] = {}
            for row in bulk_data:
                gk = (row['title_lower'], row['company_lower'])
                sql_groups.setdefault(gk, []).append(row)

            # Build set of (title_lower, company_norm) keys from input pairs
            input_raw_keys: set[tuple[str, str]] = set()
            for t, c in title_company_pairs:
                if t and c:
                    input_raw_keys.add((t.strip().lower(), _norm_company(c)))

            # Process SQL groups that overlap with input pairs
            for (tl, cl), sql_members in sql_groups.items():
                if (tl, cl) not in input_raw_keys:
                    continue

                if len(sql_members) <= 1:
                    continue

                primary = self._elect_dedup_primary(sql_members)
                any_hidden = any(m.get('is_hidden') for m in sql_members)

                for job in sql_members:
                    if job['id'] == primary['id']:
                        update = {}
                        if job.get('duplicate_of'):
                            update['duplicate_of'] = None
                        if any_hidden and not job.get('is_hidden'):
                            update['is_hidden'] = True
                        if update:
                            update['id'] = job['id']
                            pending_updates.append(update)
                    else:
                        pending_updates.append({'id': job['id'], 'duplicate_of': primary['id']})
                        marked += 1

                # Track which normalized keys were handled by Tier 1
                for m in sql_members:
                    norm_key = (self._normalize_title_for_dedup(m.get('title', '')),
                                _norm_company(m.get('company_name', '')))
                    handled_normalized_keys.add(norm_key)

            tier1_succeeded = True
            logger.info(f"Title-dedup Tier 1 (bulk RPC): processed {len(sql_groups)} SQL groups, "
                        f"handled {len(handled_normalized_keys)} normalized keys, {marked} marked")

        except Exception as e:
            logger.warning(f"Title-dedup Tier 1 bulk RPC failed, falling back to full per-group approach: {e}")
            # Full fallback: run old per-group RPC for ALL groups
            handled_normalized_keys.clear()

        # --- Tier 2: Per-group RPC for abbreviation-variant groups NOT handled by Tier 1 ---
        tier2_count = 0
        for (norm_title, company_lower), raw_titles in fuzzy_groups.items():
            # Skip groups already handled by Tier 1
            if (norm_title, company_lower) in handled_normalized_keys:
                continue

            # Only process groups with multiple raw title variants (abbreviation variants)
            # OR groups that weren't handled by Tier 1 at all (fallback case)
            if len(raw_titles) <= 1 and tier1_succeeded:
                # Single raw title: either Tier 1 caught it (in SQL dup_groups) or
                # confirmed count=1 in DB (absent from SQL dup_groups). Either way,
                # no exact duplicate to find in Tier 2 — skip.
                continue

            tier2_count += 1
            all_members: dict[str, dict] = {}
            for raw_title in raw_titles:
                members = None
                try:
                    rpc_result = self.client.rpc(
                        'find_jobs_by_normalized_title_company',
                        {'p_title': raw_title, 'p_company': company_lower}
                    ).execute()
                    rpc_data = getattr(rpc_result, 'data', None)
                    if isinstance(rpc_data, list):
                        members = rpc_data
                except Exception:
                    members = None
                if members is None:
                    result = (
                        self.client.table('jobs')
                        .select('id, title, company_name, resume_fit_score, location_bucket, is_hidden, is_applied, application_id, first_seen_at, duplicate_of, description_full')
                        .ilike('title', f'%{raw_title}%')
                        .ilike('company_name', f'%{company_lower}%')
                        .execute()
                    )
                    members = result.data
                if members:
                    for m in members:
                        all_members[m['id']] = m

            members_list = list(all_members.values())
            if len(members_list) <= 1:
                continue

            members_list = [m for m in members_list
                           if self._normalize_title_for_dedup(m['title']) == norm_title
                           and _norm_company(m.get('company_name', '')) == company_lower]
            if len(members_list) <= 1:
                continue

            primary = self._elect_dedup_primary(members_list)
            any_hidden = any(m.get('is_hidden') for m in members_list)

            for job in members_list:
                if job['id'] == primary['id']:
                    update = {}
                    if job.get('duplicate_of'):
                        update['duplicate_of'] = None
                    if any_hidden and not job.get('is_hidden'):
                        update['is_hidden'] = True
                    if update:
                        update['id'] = job['id']
                        pending_updates.append(update)
                else:
                    pending_updates.append({'id': job['id'], 'duplicate_of': primary['id']})
                    marked += 1

        if tier2_count:
            logger.info(f"Title-dedup Tier 2 (per-group RPC): checked {tier2_count} abbreviation-variant groups")

        # Flush exact-pass updates in batches
        self._flush_dedup_updates(pending_updates)

        exact_marked = marked
        logger.info(f"Title-dedup exact pass: marked {exact_marked} duplicates across {len(fuzzy_groups)} groups checked")

        # --- Pass 2: Fuzzy matching ---
        # Batched by unique company: query once per company, then do all fuzzy
        # matching in memory. This reduces O(n_pairs) queries to O(n_companies).
        from ..processing.fuzzy_dedup_utils import (
            normalize_title_for_dedup as _fuzzy_normalize_title,
            compute_title_similarity,
            is_seniority_or_level_difference,
            is_false_positive_match,
        )
        fuzzy_pass_marked = 0
        fuzzy_pending_updates: List[Dict] = []
        carry_forward_pairs: List[tuple] = []  # (primary_id, donor_id)
        seen_fuzzy_groups: set[str] = set()
        _FUZZY_SELECT = (
            'id, title, company_name, resume_fit_score, location_bucket, '
            'is_hidden, is_applied, application_id, first_seen_at, duplicate_of, '
            'description_full, enriched_at, salary_min, salary_max, salary_text, '
            'location_normalized, triage_verdict, triage_fail_reason, triage_run_at, '
            'jd_requirements, resume_fit_reasoning, resume_scored_at, '
            'flagged_for_rescore'
        )

        # Group input titles by company (one query per unique company)
        company_titles: dict[str, set[str]] = {}
        for t, c in title_company_pairs:
            if not t or not c:
                continue
            company_lower = c.strip().lower()
            company_titles.setdefault(company_lower, set()).add(t)

        logger.info(f"Fuzzy dedup pass 2: {len(company_titles)} unique companies to check")

        # Batch fetch: query all companies in chunks using IN filter.
        # Replaces 1,680 parallel ilike queries with ~17 batched IN queries,
        # eliminating socket exhaustion while being faster (fewer round-trips).
        _BATCH_SIZE = 100
        company_candidates: dict[str, list] = {}
        all_companies = list(company_titles.keys())

        for batch_start in range(0, len(all_companies), _BATCH_SIZE):
            batch = all_companies[batch_start:batch_start + _BATCH_SIZE]
            try:
                result = (
                    self.client.table('jobs')
                    .select(_FUZZY_SELECT)
                    .in_('company_name', batch)
                    .is_('duplicate_of', 'null')
                    .limit(50000)
                    .execute()
                )
                for row in (result.data or []):
                    cn = (row.get('company_name') or '').strip().lower()
                    if cn in company_titles:
                        company_candidates.setdefault(cn, []).append(row)
            except Exception as e:
                logger.warning(
                    f"Fuzzy dedup: batch fetch failed for {len(batch)} companies "
                    f"(batch {batch_start // _BATCH_SIZE + 1}): {e}"
                )

        # Filter to companies with 2+ candidates
        company_candidates = {k: v for k, v in company_candidates.items() if len(v) >= 2}

        logger.info(
            f"Fuzzy dedup pass 2: fetched candidates for {len(company_candidates)} companies "
            f"({len(all_companies)} queried in {(len(all_companies) + _BATCH_SIZE - 1) // _BATCH_SIZE} batches)"
        )

        # Single-threaded fuzzy matching over pre-fetched candidates
        for company_lower, candidates in company_candidates.items():
            titles = company_titles[company_lower]

            # Filter to exact company match only
            company_jobs = [
                cand for cand in candidates
                if (cand.get('company_name') or '').strip().lower() == company_lower
            ]
            if len(company_jobs) < 2:
                continue

            # Pre-compute normalized titles for all candidates
            for cand in company_jobs:
                cand['_norm_title'] = _fuzzy_normalize_title(cand.get('title', ''))

            # For each input title, find fuzzy matches among company_jobs
            for t in titles:
                input_norm_title = _fuzzy_normalize_title(t)

                fuzzy_group: list[dict] = []
                for cand in company_jobs:
                    cand_norm = cand['_norm_title']
                    if cand_norm == input_norm_title:
                        fuzzy_group.append(cand)
                        continue
                    sim = compute_title_similarity(input_norm_title, cand_norm)
                    if (
                        sim >= 0.95
                        and not is_seniority_or_level_difference(input_norm_title, cand_norm)
                        and not is_false_positive_match(input_norm_title, cand_norm)
                    ):
                        fuzzy_group.append(cand)

                if len(fuzzy_group) <= 1:
                    continue

                group_key = ','.join(sorted(m['id'] for m in fuzzy_group))
                if group_key in seen_fuzzy_groups:
                    continue
                seen_fuzzy_groups.add(group_key)

                primary = self._elect_dedup_primary(fuzzy_group)
                any_hidden = any(m.get('is_hidden') for m in fuzzy_group)

                for job in fuzzy_group:
                    if job['id'] == primary['id']:
                        update = {}
                        if job.get('duplicate_of'):
                            update['duplicate_of'] = None
                        if any_hidden and not job.get('is_hidden'):
                            update['is_hidden'] = True
                        if update:
                            update['id'] = job['id']
                            fuzzy_pending_updates.append(update)
                    else:
                        fuzzy_pending_updates.append({'id': job['id'], 'duplicate_of': primary['id']})
                        carry_forward_pairs.append((primary['id'], job['id']))
                        fuzzy_pass_marked += 1

        # Flush fuzzy-pass updates in batches
        self._flush_dedup_updates(fuzzy_pending_updates)

        # Carry forward fields via bulk RPC (chunked, with per-chunk fallback)
        if carry_forward_pairs:
            cf_chunk_size = 100
            cf_failed_chunks = 0
            for cf_start in range(0, len(carry_forward_pairs), cf_chunk_size):
                cf_chunk = carry_forward_pairs[cf_start:cf_start + cf_chunk_size]
                pairs_payload = [
                    {'primary_id': str(pid), 'donor_id': str(did)}
                    for pid, did in cf_chunk
                ]
                try:
                    self.client.rpc('bulk_carry_forward_fields', {'p_pairs': pairs_payload}).execute()
                    logger.debug(f"Bulk carry-forward: processed {len(cf_chunk)} pairs via RPC")
                except Exception as e:
                    cf_failed_chunks += 1
                    logger.warning(f"Bulk carry-forward RPC failed for chunk of {len(cf_chunk)}, "
                                   f"falling back to per-pair: {e}")
                    for primary_id, donor_id in cf_chunk:
                        self._carry_forward_fields(primary_id, donor_id)
            if cf_failed_chunks:
                logger.warning(f"Bulk carry-forward: {cf_failed_chunks} chunks fell back to per-pair")
            else:
                logger.info(f"Bulk carry-forward: all {len(carry_forward_pairs)} pairs processed via RPC")

        marked += fuzzy_pass_marked
        logger.info(f"Title-dedup fuzzy pass: marked {fuzzy_pass_marked} additional duplicates")
        logger.info(f"Title-dedup total: marked {marked} duplicates ({exact_marked} exact + {fuzzy_pass_marked} fuzzy)")
        return marked

    def _flush_dedup_updates(self, updates: List[Dict], batch_size: int = 200) -> None:
        """Flush batched dedup updates via batch_set_duplicate_of RPC.

        Each update dict must have 'id' plus the fields to set (e.g. duplicate_of, is_hidden).
        Uses the batch_set_duplicate_of RPC for efficiency, with per-chunk fallback to
        individual .update().eq('id', ...) calls if the RPC fails.
        """
        if not updates:
            return

        failed = 0
        # Chunk updates into groups of batch_size for the RPC
        for chunk_start in range(0, len(updates), batch_size):
            chunk = updates[chunk_start:chunk_start + batch_size]

            # Build RPC payload: {id, duplicate_of, is_hidden}
            rpc_records = []
            for record in chunk:
                rpc_rec = {
                    'id': str(record['id']),
                    'duplicate_of': str(record['duplicate_of']) if record.get('duplicate_of') else '',
                }
                if 'is_hidden' in record:
                    rpc_rec['is_hidden'] = bool(record['is_hidden'])
                rpc_records.append(rpc_rec)

            try:
                self.client.rpc('batch_set_duplicate_of', {'p_updates': rpc_records}).execute()
                logger.debug(f"_flush_dedup_updates: batch RPC updated {len(chunk)} records")
            except Exception as e:
                logger.warning(f"_flush_dedup_updates: batch RPC failed for chunk of {len(chunk)}, "
                               f"falling back to individual updates: {e}")
                # Per-chunk fallback: individual updates for this chunk only
                for record in chunk:
                    try:
                        job_id = record['id']
                        payload = {k: v for k, v in record.items() if k != 'id'}
                        self.client.table('jobs').update(payload).eq('id', job_id).execute()
                    except Exception as e2:
                        failed += 1
                        logger.error(f"_flush_dedup_updates fallback failed for {record.get('id')}: {e2}")

        if failed:
            logger.warning(f"_flush_dedup_updates: {failed}/{len(updates)} individual fallback updates failed")

    @staticmethod
    def _normalize_title_for_dedup(title: str) -> str:
        """Normalize a title for fuzzy dedup comparison.

        Expands common abbreviations, strips punctuation, and collapses
        whitespace so that 'Sr. Ops Manager' matches 'Senior Operations Manager'.
        """
        t = title.strip().lower()
        # Ordered replacements — longer patterns first to avoid partial matches
        replacements = [
            ('senior vice president', 'senior vice president'),  # anchor
            ('executive vice president', 'executive vice president'),  # anchor
            ('svp ', 'senior vice president '),
            ('svp,', 'senior vice president,'),
            ('evp ', 'executive vice president '),
            ('evp,', 'executive vice president,'),
            ('vp ', 'vice president '),
            ('vp,', 'vice president,'),
            ('v.p.', 'vice president'),
            ('sr.', 'senior'),
            ('sr ', 'senior '),
            ('jr.', 'junior'),
            ('jr ', 'junior '),
            ('mgr.', 'manager'),
            ('mgr ', 'manager '),
            ('mgr,', 'manager,'),
            ('mgmt', 'management'),
            ('dir.', 'director'),
            ('dir ', 'director '),
            ('assoc.', 'associate'),
            ('assoc ', 'associate '),
            ('coord.', 'coordinator'),
            ('coord ', 'coordinator '),
            ('eng.', 'engineer'),
            ('eng ', 'engineer '),
            ('ops', 'operations'),
            ('dev ', 'development '),
            ('admin ', 'administration '),
            ('&', 'and'),
            (' - ', ' '),
        ]
        for old, new in replacements:
            t = t.replace(old, new)
        # Strip punctuation except spaces
        t = re.sub(r'[^\w\s]', '', t)
        # Collapse whitespace
        t = re.sub(r'\s+', ' ', t).strip()
        return t

    def check_self_referential_dupes(self) -> int:
        """Check for and fix any jobs where duplicate_of points to themselves.

        Returns the number of self-referential rows found and cleared.
        """
        # PostgREST can't do WHERE col1 = col2, so paginate through all
        # non-null duplicate_of rows and check in Python.
        bad_ids: list[str] = []
        page_size = 1000
        offset = 0

        try:
            while True:
                result = (
                    self.client.table('jobs')
                    .select('id, duplicate_of')
                    .not_.is_('duplicate_of', 'null')
                    .range(offset, offset + page_size - 1)
                    .execute()
                )
                rows = result.data or []
                bad_ids.extend(r['id'] for r in rows if r.get('duplicate_of') == r['id'])
                if len(rows) < page_size:
                    break
                offset += page_size
        except Exception as e:
            logger.warning(f"Self-ref dupe check: query failed: {e}")
            return 0

        if not bad_ids:
            logger.info("Self-ref dupe check: PASS (0 found)")
            return 0

        # This should never happen with the current guards. Log loud.
        logger.error(
            f"SELF-REF DUPE BUG DETECTED: {len(bad_ids)} jobs have duplicate_of = id! "
            f"First 10: {bad_ids[:10]}. Auto-clearing."
        )

        # Auto-fix: clear the bad pointers
        for i in range(0, len(bad_ids), 50):
            batch = bad_ids[i:i + 50]
            try:
                self.client.table('jobs').update({'duplicate_of': None}).in_('id', batch).execute()
            except Exception as e:
                logger.error(f"Self-ref dupe fix failed for batch: {e}")

        logger.warning(f"Self-ref dupe check: cleared {len(bad_ids)} self-referential pointers")
        return len(bad_ids)

    @staticmethod
    def _elect_dedup_primary(members: List[Dict]) -> Dict:
        """Pick the best representative from a duplicate group.

        Priority (descending):
        1. Applied or tracked jobs (never mark these as dupes)
        2. Has resume_fit_score (scored > unscored)
        3. Higher resume_fit_score
        4. Preferred location_bucket (austin > sf_ny > seattle/remote > other)
        5. Not hidden
        6. Earlier first_seen_at (established listing)
        """
        loc_pref = {'austin': 3, 'sf_ny': 2, 'seattle': 1, 'remote': 1}

        def sort_key(job):
            seen = job.get('first_seen_at') or ''
            try:
                seen_ts = -datetime.fromisoformat(seen).timestamp()
            except (ValueError, TypeError):
                seen_ts = 0
            return (
                1 if (job.get('is_applied') or job.get('application_id')) else 0,
                1 if job.get('resume_fit_score') is not None else 0,
                job.get('resume_fit_score') or 0,
                loc_pref.get(job.get('location_bucket') or '', 0),
                0 if job.get('is_hidden') else 1,
                1 if job.get('description_full') else 0,
                seen_ts,
            )

        members.sort(key=sort_key, reverse=True)
        return members[0]

    def _carry_forward_fields(self, primary_id: str, donor_id: str) -> None:
        """Carry forward valuable fields from a donor job to the primary.

        Uses COALESCE-style logic: only fills in fields on the primary that
        are currently NULL, using values from the donor. Special handling for
        scores (GREATEST), booleans (OR/AND), and timestamps (LEAST).

        Args:
            primary_id: UUID of the primary (surviving) job
            donor_id: UUID of the donor (duplicate) job
        """
        _CARRY_FIELDS = (
            'id, description_full, enriched_at, salary_min, salary_max, salary_text, '
            'location_normalized, location_bucket, triage_verdict, triage_fail_reason, '
            'triage_run_at, jd_requirements, resume_fit_score, resume_fit_reasoning, '
            'resume_scored_at, is_applied, application_id, flagged_for_rescore, '
            'is_hidden, first_seen_at'
        )
        try:
            primary_res = self.client.table('jobs').select(_CARRY_FIELDS).eq('id', primary_id).execute()
            donor_res = self.client.table('jobs').select(_CARRY_FIELDS).eq('id', donor_id).execute()
        except Exception as e:
            logger.warning(f"Fuzzy dedup carry-forward: failed to fetch jobs: {e}")
            return

        if not primary_res.data or not donor_res.data:
            return

        primary = primary_res.data[0]
        donor = donor_res.data[0]
        update: dict[str, Any] = {}

        # COALESCE fields: fill primary if NULL, using donor value
        coalesce_fields = [
            'description_full', 'enriched_at', 'salary_min', 'salary_max', 'salary_text',
            'location_normalized', 'location_bucket', 'triage_verdict', 'triage_fail_reason',
            'triage_run_at', 'jd_requirements', 'resume_fit_reasoning', 'resume_scored_at',
        ]
        for field in coalesce_fields:
            if primary.get(field) is None and donor.get(field) is not None:
                update[field] = donor[field]

        # GREATEST for resume_fit_score — keep the higher score
        donor_score = donor.get('resume_fit_score')
        primary_score = primary.get('resume_fit_score')
        if donor_score is not None:
            if primary_score is None or donor_score > primary_score:
                update['resume_fit_score'] = donor_score
                # If we're taking the donor's score, also take its reasoning/timestamp
                if donor.get('resume_fit_reasoning'):
                    update['resume_fit_reasoning'] = donor['resume_fit_reasoning']
                if donor.get('resume_scored_at'):
                    update['resume_scored_at'] = donor['resume_scored_at']

        # OR logic: is_applied, application_id, flagged_for_rescore
        if donor.get('is_applied') and not primary.get('is_applied'):
            update['is_applied'] = True
        if donor.get('application_id') and not primary.get('application_id'):
            update['application_id'] = donor['application_id']
        if donor.get('flagged_for_rescore') and not primary.get('flagged_for_rescore'):
            update['flagged_for_rescore'] = True

        # OR logic for is_hidden: if ANY member was hidden, primary stays hidden.
        # User intent to hide a job should never be overridden by a non-hidden duplicate.
        if donor.get('is_hidden') and not primary.get('is_hidden'):
            update['is_hidden'] = True

        # LEAST for first_seen_at: keep the earlier timestamp
        donor_seen = donor.get('first_seen_at')
        primary_seen = primary.get('first_seen_at')
        if donor_seen and primary_seen:
            try:
                if datetime.fromisoformat(donor_seen) < datetime.fromisoformat(primary_seen):
                    update['first_seen_at'] = donor_seen
            except (ValueError, TypeError):
                pass
        elif donor_seen and not primary_seen:
            update['first_seen_at'] = donor_seen

        if update:
            try:
                self.client.table('jobs').update(update).eq('id', primary_id).execute()
                logger.debug(f"Fuzzy dedup: carried forward {list(update.keys())} from {donor_id} to {primary_id}")
            except Exception as e:
                logger.warning(f"Fuzzy dedup carry-forward: failed to update primary {primary_id}: {e}")

    def get_unenriched_jobs(self) -> List[Dict]:
        """Fetch jobs needing description enrichment.

        Returns ALL jobs where description_full IS NULL (not just specific sources).
        The enrichment pipeline uses URL-based ATS detection to route jobs
        to the correct enricher regardless of their original source label.

        Returns:
            List of job dicts with id, source, apply_url, canonical_url, company_id, external_id
        """
        result = (self.client.table('jobs')
            .select('id, source, canonical_url, company_id, external_id')
            .is_('description_full', 'null')
            .is_('duplicate_of', 'null')
            .eq('is_hidden', False)
            .eq('passes_title_filter', True)
            .execute())

        logger.info(f"Fetched {len(result.data)} unenriched jobs")
        return result.data

    def update_job_enrichment(self, job_id: str, description_html: str) -> None:
        """Write enriched description back to a job.

        Args:
            job_id: UUID of the job to update
            description_html: Full HTML description content
        """
        self.client.table('jobs').update({
            'description_full': description_html,
            'enriched_at': datetime.now(timezone.utc).isoformat(),
        }).eq('id', job_id).execute()

    def deactivate_company(self, company_id: str) -> bool:
        """
        Deactivate a company (stops scraping on next run).

        Args:
            company_id: UUID of the company to deactivate

        Returns:
            True if successful
        """
        self.client.table('companies').update({
            'is_active': False
        }).eq('id', company_id).execute()
        logger.info(f"Deactivated company {company_id}")
        return True

    def get_pending_antibot_jobs(self, limit: int = 50) -> List[Dict]:
        """
        Fetch jobs with null description_full from anti-bot domains.

        Returns jobs from DoorDash, ServiceNow, iCIMS, SmartRecruiters careers sites
        that need enrichment via browser automation.

        Args:
            limit: Max jobs to return

        Returns:
            List of job dicts with id, canonical_url, company_name, title
        """
        antibot_domains = [
            'doordash.com',
            'servicenow.com',
            'icims.com',
            'smartrecruiters.com',
        ]

        try:
            # Build OR clause for each domain
            query = self.client.table('jobs').select(
                'id, canonical_url, company_name, title'
            ).is_('description_full', 'null').eq('is_hidden', False)

            # Construct OR filter for antibot domains
            or_filters = ' or '.join(
                f'canonical_url.ilike.%{domain}%'
                for domain in antibot_domains
            )

            result = query.or_(or_filters).limit(limit).order(
                'first_seen_at', desc=True
            ).execute()

            jobs = result.data if result.data else []
            logger.info(f"Fetched {len(jobs)} pending antibot jobs")
            return jobs

        except Exception as e:
            logger.error(f"Error fetching pending antibot jobs: {e}")
            return []

    # ── Auto-Apply Methods ──────────────────────────────────────────────

    def get_applicant_profile(self) -> Optional[Dict]:
        """Fetch the default applicant profile (single row)."""
        try:
            result = self.client.table('applicant_profile').select('*').eq(
                'user_id', 'default'
            ).limit(1).execute()
            return result.data[0] if result.data else None
        except Exception as e:
            logger.error(f"Error fetching applicant profile: {e}")
            return None

    def create_apply_session(self, total_jobs: int) -> Optional[str]:
        """Create a new apply session. Returns session_id or None."""
        try:
            result = self.client.table('apply_sessions').insert({
                'status': 'pending',
                'total_jobs': total_jobs,
            }).execute()
            session_id = result.data[0]['id'] if result.data else None
            if session_id:
                logger.info(f"Created apply session {session_id} ({total_jobs} jobs)")
            return session_id
        except Exception as e:
            logger.error(f"Error creating apply session: {e}")
            return None

    def update_apply_session(self, session_id: str, updates: Dict) -> None:
        """Update session fields (status, counters, timestamps)."""
        try:
            updates['updated_at'] = datetime.now(timezone.utc).isoformat()
            self.client.table('apply_sessions').update(updates).eq(
                'id', session_id
            ).execute()
        except Exception as e:
            logger.error(f"Error updating apply session {session_id}: {e}")

    def create_apply_queue_items(self, session_id: str, jobs: List[Dict]) -> int:
        """Bulk insert queue items for a session. Returns count inserted."""
        if not jobs:
            return 0
        rows = []
        for i, job in enumerate(jobs):
            rows.append({
                'session_id': session_id,
                'job_id': job['id'],
                'queue_order': i,
                'status': 'pending',
                'ats_provider': job.get('_ats_provider', ''),
                'ats_token': job.get('_ats_token', ''),
                'ats_job_id': job.get('_ats_job_id', ''),
            })
        try:
            result = self.client.table('apply_queue').upsert(
                rows, on_conflict='session_id,job_id'
            ).execute()
            count = len(result.data) if result.data else 0
            logger.info(f"Queued {count} jobs for session {session_id}")
            return count
        except Exception as e:
            logger.error(f"Error creating queue items: {e}")
            return 0

    def update_apply_queue_item(self, queue_id: str, updates: Dict) -> None:
        """Update a single queue item (status, form_complexity, etc.)."""
        try:
            updates['updated_at'] = datetime.now(timezone.utc).isoformat()
            self.client.table('apply_queue').update(updates).eq(
                'id', queue_id
            ).execute()
        except Exception as e:
            logger.error(f"Error updating queue item {queue_id}: {e}")

    def get_queue_items(self, session_id: str, status: Optional[str] = None,
                        form_complexity: Optional[str] = None) -> List[Dict]:
        """Fetch queue items with optional filters."""
        try:
            query = self.client.table('apply_queue').select(
                '*, jobs(id, title, company_name, canonical_url, outbound_url, source)'
            ).eq('session_id', session_id).order('queue_order')

            if status:
                query = query.eq('status', status)
            if form_complexity:
                query = query.eq('form_complexity', form_complexity)

            result = query.execute()
            return result.data if result.data else []
        except Exception as e:
            logger.error(f"Error fetching queue items: {e}")
            return []

    def create_application_from_auto_apply(self, job: Dict) -> Optional[str]:
        """Create an applications record for an auto-applied job.

        Args:
            job: Dict with id, company_name, title, apply_url/canonical_url

        Returns:
            application_id or None on failure
        """
        try:
            now = datetime.now(timezone.utc).isoformat()
            app_data = {
                'job_id': job['id'],
                'company_name': job.get('company_name', ''),
                'role_title': job.get('title', ''),
                'apply_url': job.get('outbound_url') or job.get('canonical_url', ''),
                'stage': 'applied',
                'applied_at': now,
                'source': 'agent',
            }
            result = self.client.table('applications').insert(app_data).execute()
            if not result.data:
                return None
            app_id = result.data[0]['id']

            # Link job to application
            self.client.table('jobs').update({
                'is_applied': True,
                'application_id': app_id,
            }).eq('id', job['id']).execute()

            logger.info(f"Created application {app_id} for job {job['id']}")
            return app_id
        except Exception as e:
            logger.error(f"Error creating application for job {job.get('id')}: {e}")
            return None
