"""Main pipeline orchestrator.

Executes the full job search pipeline:
1. Discovery - Fetch from ATS APIs (Greenhouse, Lever, Ashby, Workday, BuiltIn, chiefofstaff.network)
2. Deduplication - Normalize and dedupe (needs all copies for authority merge)
3. Filtering - Apply hard filters (permissive-first title filter)
4. Token extraction - Auto-discover new companies (filtered set only)
5. Storage - Save raw jobs (filtered only), upsert to jobs table, trigger enrichment
"""

import gc
import os
import sys
import time
import traceback
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Callable

# Apply DNS patch early for ISP DNS issues
from src.utils.dns_patch import apply_dns_patch
apply_dns_patch()

from src.config import (
    DRY_RUN, MAX_RUNTIME_SECONDS,
    YC_DISCOVERY_ENABLED,
    WORKDAY_ENABLED, CHIEFOFSTAFF_ENABLED,
    WORKABLE_ENABLED, GEM_ENABLED, RECRUITEE_ENABLED, PINPOINT_ENABLED,
    THEMUSE_ENABLED, HN_HIRING_ENABLED,
    get_active_sources, DASHBOARD_URL,
)
from src.utils.logging_config import setup_logging, get_logger
from src.utils.source_parameters import get_param
from src.storage.supabase_client import SupabaseClient
from src.discovery import greenhouse, lever, ashby, workday
from src.discovery import workable, gem, recruitee, pinpoint
from src.discovery import chiefofstaff, themuse, hn_hiring
from src.discovery.yc_companies import run_yc_discovery as _run_yc_discovery
from src.processing.deduplication import deduplicate_jobs
from src.processing.filters import apply_hard_filters_with_stats
from src.utils.token_extractor import extract_and_save_new_tokens

logger = get_logger(__name__)

# ATS providers fetched in parallel via _fetch_provider_parallel
_ATS_PROVIDERS = [
    ('greenhouse', 'greenhouse_api', greenhouse.fetch_jobs, None),
    ('lever',      'lever_api',      lever.fetch_jobs,      None),
    ('ashby',      'ashby_api',      ashby.fetch_jobs,      None),
    ('workday',    'workday_api',    workday.fetch_jobs,     WORKDAY_ENABLED),
    ('workable',   'workable_api',   workable.fetch_jobs,    WORKABLE_ENABLED),
    ('gem',        'gem_api',        gem.fetch_jobs,         GEM_ENABLED),
    ('recruitee',  'recruitee_api',  recruitee.fetch_jobs,   RECRUITEE_ENABLED),
    ('pinpoint',   'pinpoint_api',   pinpoint.fetch_jobs,    PINPOINT_ENABLED),
]


def run_yc_discovery(run_id: str, db: SupabaseClient) -> Dict:
    """Run Y Combinator company discovery."""
    logger.info("Phase 1g: YC company discovery")
    return _run_yc_discovery(run_id, db)


def _fetch_provider_parallel(
    provider: str,
    source_key: str,
    companies: List[Dict],
    fetch_fn: Callable,
    source_results: dict,
    stats: dict,
    run_id: str,
    db: 'SupabaseClient',
    max_workers: int = 8,
) -> None:
    """Fetch jobs from a single ATS provider using parallel threads."""
    logger.info(f"Fetching from {len(companies)} {provider} companies ({max_workers} workers)")
    source_results[source_key]['companies_queried'] = len(companies)

    def _fetch_one(company):
        token = company.get('ats_token')
        return token, safe_fetch(provider, token, lambda: fetch_fn(token), run_id, db)

    # Track which tokens returned raw results (for token health, pre-filter)
    tokens_with_raw = source_results[source_key].setdefault('tokens_with_raw_results', set())

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = [executor.submit(_fetch_one, c) for c in companies]
        for future in as_completed(futures):
            token, jobs = future.result()
            source_results[source_key]['jobs'].extend(jobs)
            if jobs:
                source_results[source_key]['companies_with_jobs'] += 1
                stats['sources_succeeded'] += 1
                tokens_with_raw.add(token)
            else:
                source_results[source_key]['errors'] += 1
                stats['sources_failed'] += 1


_ASHBY_DISCOVERY_STALE_DAYS = 14

def _check_ashby_discovery_staleness():
    """Log a warning if Ashby CC discovery hasn't run recently. Pure local file check."""
    cache_path = Path(__file__).resolve().parent.parent / "_ashby_validation_cache.json"
    if not cache_path.exists():
        logger.info("Ashby CC discovery: no cache found (run scripts/discover_ashby_boards.py)")
        return
    try:
        mtime = datetime.fromtimestamp(os.path.getmtime(cache_path), tz=timezone.utc)
        age_days = (datetime.now(tz=timezone.utc) - mtime).days
        if age_days > _ASHBY_DISCOVERY_STALE_DAYS:
            logger.warning(
                "Ashby CC discovery cache is %d days old — consider re-running "
                "scripts/discover_ashby_boards.py --skip-crawl --insert", age_days
            )
        else:
            logger.debug("Ashby CC discovery cache: %d days old (fresh)", age_days)
    except Exception:
        pass  # Non-critical — never block pipeline


def run_pipeline() -> Dict:
    """Execute the full job search pipeline with global timeout protection."""
    setup_logging()
    start_time = time.time()
    logger.info(f"Starting pipeline run (max runtime: {MAX_RUNTIME_SECONDS}s)")

    db = SupabaseClient()
    db.cleanup_stale_runs(max_runtime_seconds=MAX_RUNTIME_SECONDS)
    run_id = db.create_pipeline_run()

    stats = {
        'jobs_discovered': 0,
        'jobs_after_dedup': 0,
        'jobs_after_filter': 0,
        'jobs_ingested': 0,
        'sources_succeeded': 0,
        'sources_failed': 0,
        'new_companies': 0,
        'timeout_reached': False
    }

    # Per-source tracking for analytics
    source_results = defaultdict(lambda: {
        'jobs': [],
        'companies_queried': 0,
        'companies_with_jobs': 0,
        'errors': 0,
    })

    def check_timeout(phase: str) -> bool:
        """Check if we've exceeded max runtime."""
        elapsed = time.time() - start_time
        if elapsed > MAX_RUNTIME_SECONDS:
            logger.warning(f"Pipeline timeout reached after {elapsed:.0f}s during {phase}")
            stats['timeout_reached'] = True
            return True
        return False

    def _build_source_stats(source_results, new_to_db_counts=None, filter_stats=None):
        """Assemble source_stats dict for JSONB storage."""
        source_stats = {}
        for source, data in source_results.items():
            entry = {
                'raw_found': data.get('raw_found', len(data.get('jobs', []))),
                'companies_queried': data.get('companies_queried', 0),
                'companies_with_jobs': data.get('companies_with_jobs', 0),
                'errors': data.get('errors', 0),
            }
            if new_to_db_counts:
                entry['new_to_db'] = new_to_db_counts.get(source, 0)
            if data.get('companies_discovered'):
                entry['companies_discovered'] = data['companies_discovered']
            source_stats[source] = entry
        if filter_stats:
            source_stats['filters'] = filter_stats
        return source_stats

    try:
        # Phase 1: Discovery - Direct ATS API calls
        active_sources = get_active_sources()
        logger.info(f"Active sources: {sorted(active_sources)}")

        companies = db.get_active_companies()

        # Ashby CC discovery staleness check (file-based, no API calls)
        _check_ashby_discovery_staleness()

        # Phase 1a-d: Parallel ATS providers (Greenhouse, Lever, Ashby, Workday)
        for provider, source_key, fetch_fn, param_default in _ATS_PROVIDERS:
            if provider not in active_sources:
                continue
            if param_default is not None and not get_param(provider, 'enabled', default=param_default):
                continue

            provider_companies = [c for c in companies if c.get('ats_provider') == provider]
            workers = 3 if provider in ('recruitee', 'workable') else 8
            _fetch_provider_parallel(
                provider, source_key, provider_companies,
                fetch_fn, source_results, stats, run_id, db,
                max_workers=workers,
            )

            if check_timeout(provider):
                all_jobs = _flatten_source_results(source_results)
                stats['jobs_discovered'] = len(all_jobs)
                db.complete_pipeline_run(run_id, stats, source_stats=_build_source_stats(source_results))
                return stats

        # NOTE: BuiltIn and Wellfound are browser-based and run separately
        # via `py scripts/browser_scrape.py` (not part of the main pipeline).

        # Chief of Staff Network
        if 'chiefofstaff' in active_sources and get_param('chiefofstaff', 'enabled', default=CHIEFOFSTAFF_ENABLED):
            logger.info("Phase 1f: Fetching from chiefofstaff.network")
            cos_jobs = safe_fetch(
                'chiefofstaff_network', 'chiefofstaff.network',
                lambda: chiefofstaff.fetch_jobs(),
                run_id, db
            )
            source_results['chiefofstaff_network']['jobs'].extend(cos_jobs)
            if cos_jobs:
                stats['sources_succeeded'] += 1
                logger.info(f"chiefofstaff.network: found {len(cos_jobs)} jobs")
            else:
                source_results['chiefofstaff_network']['errors'] += 1
                stats['sources_failed'] += 1

            if check_timeout("chiefofstaff"):
                all_jobs = _flatten_source_results(source_results)
                stats['jobs_discovered'] = len(all_jobs)
                db.complete_pipeline_run(run_id, stats, source_stats=_build_source_stats(source_results))
                return stats

        # The Muse (aggregator)
        if 'themuse' in active_sources and get_param('themuse', 'enabled', default=THEMUSE_ENABLED):
            logger.info("Phase 1h: Fetching from The Muse")
            muse_jobs = safe_fetch(
                'themuse', 'themuse.com',
                lambda: themuse.fetch_jobs(max_pages=get_param('themuse', 'max_pages', default=10)),
                run_id, db
            )
            source_results['themuse']['jobs'].extend(muse_jobs)
            if muse_jobs:
                stats['sources_succeeded'] += 1
                logger.info(f"The Muse: found {len(muse_jobs)} jobs")
            else:
                source_results['themuse']['errors'] += 1
                stats['sources_failed'] += 1

            if check_timeout("themuse"):
                all_jobs = _flatten_source_results(source_results)
                stats['jobs_discovered'] = len(all_jobs)
                db.complete_pipeline_run(run_id, stats, source_stats=_build_source_stats(source_results))
                return stats

        # Hacker News Who is Hiring (aggregator)
        if 'hn_hiring' in active_sources and get_param('hn_hiring', 'enabled', default=HN_HIRING_ENABLED):
            logger.info("Phase 1i: Fetching from HN Who is Hiring")
            hn_jobs = safe_fetch(
                'hn_who_is_hiring', 'news.ycombinator.com',
                lambda: hn_hiring.fetch_jobs(),
                run_id, db
            )
            source_results['hn_who_is_hiring']['jobs'].extend(hn_jobs)
            if hn_jobs:
                stats['sources_succeeded'] += 1
                logger.info(f"HN Who is Hiring: found {len(hn_jobs)} jobs")
            else:
                source_results['hn_who_is_hiring']['errors'] += 1
                stats['sources_failed'] += 1

            if check_timeout("hn_hiring"):
                all_jobs = _flatten_source_results(source_results)
                stats['jobs_discovered'] = len(all_jobs)
                db.complete_pipeline_run(run_id, stats, source_stats=_build_source_stats(source_results))
                return stats

        all_jobs = _flatten_source_results(source_results)
        stats['jobs_discovered'] = len(all_jobs)
        logger.info(f"Discovery complete: {len(all_jobs)} total jobs")

        # Tier 2: YC company discovery (hardened - never crashes pipeline)
        if 'yc' in active_sources and get_param('yc', 'enabled', default=YC_DISCOVERY_ENABLED):
            try:
                yc_stats = run_yc_discovery(run_id, db)
                stats['yc_companies_new'] = yc_stats.get('yc_companies_new', 0)
                source_results['yc_discovered']['companies_queried'] = yc_stats.get('yc_companies_checked', 0)
                source_results['yc_discovered']['companies_with_jobs'] = yc_stats.get('yc_companies_with_ats', 0)
            except Exception as e:
                logger.error(f"YC discovery failed (non-fatal): {e}")
                try:
                    db.log_pipeline_error(
                        run_id, 'yc_companies', 'discovery',
                        'discovery_crash', str(e)[:500],
                        traceback.format_exc()[:2000]
                    )
                except Exception:
                    pass

        if check_timeout("after_discovery"):
            db.complete_pipeline_run(run_id, stats, source_stats=_build_source_stats(source_results))
            return stats

        # Record raw_found counts per source before freeing job lists
        for _src_key, _src_data in source_results.items():
            _src_data['raw_found'] = len(_src_data.get('jobs', []))
            _src_data['jobs'] = []
        gc.collect()

        # Phase 2: Deduplication (needs all copies for authority-based merging)
        logger.info("Phase 2: Deduplication")
        deduped_jobs = deduplicate_jobs(all_jobs)
        stats['jobs_after_dedup'] = len(deduped_jobs)
        logger.info(f"After dedup: {len(deduped_jobs)} jobs")
        del all_jobs
        gc.collect()

        if check_timeout("after_dedup"):
            db.complete_pipeline_run(run_id, stats, source_stats=_build_source_stats(source_results))
            return stats

        # Phase 3: Hard filters (with stats)
        logger.info("Phase 3: Applying filters")
        filter_result = apply_hard_filters_with_stats(deduped_jobs)
        filtered_jobs = filter_result['passed']
        filter_stats = filter_result['stats']
        stats['jobs_after_filter'] = len(filtered_jobs)
        logger.info(f"After filters: {len(filtered_jobs)} jobs ready for storage")
        del deduped_jobs

        # Tag passing jobs so the DB column is set on upsert
        for job in filtered_jobs:
            job['passes_title_filter'] = True

        if check_timeout("after_filters"):
            db.complete_pipeline_run(run_id, stats, source_stats=_build_source_stats(
                source_results, filter_stats=filter_stats))
            return stats

        # Phase 4: Extract and save new company tokens (filtered set only)
        logger.info("Phase 4: Extracting new company tokens")
        new_count, _ = extract_and_save_new_tokens(filtered_jobs, db)
        stats['new_companies'] += new_count

        # Phase 4b: Update zero-result streaks for token health monitoring
        # Use raw API results (pre-filter) so active boards don't get marked dead
        all_tokens_with_raw = set()
        for src_data in source_results.values():
            all_tokens_with_raw |= src_data.get('tokens_with_raw_results', set())
        _update_token_health(companies, all_tokens_with_raw, run_id, db)

        if check_timeout("before_storage"):
            db.complete_pipeline_run(run_id, stats, source_stats=_build_source_stats(
                source_results, filter_stats=filter_stats))
            return stats

        # Phase 5: Save raw jobs (filtered only) and upsert to jobs table
        logger.info("Phase 5: Persisting jobs")
        new_to_db_counts = defaultdict(int)

        if not DRY_RUN:
            # Phase 5a: Save filtered jobs to raw_jobs
            logger.info(f"Phase 5a: Saving {len(filtered_jobs)} filtered jobs to raw_jobs")
            try:
                raw_saved = db.save_raw_jobs(run_id, filtered_jobs)
                logger.info(f"Phase 5a complete: saved {raw_saved} raw jobs")
            except Exception as e:
                logger.error(f"Phase 5a FAILED: save_raw_jobs crashed: {e}")
                logger.error(traceback.format_exc())
                try:
                    db.log_pipeline_error(
                        run_id, 'phase5', 'save_raw_jobs',
                        'crash', str(e)[:500],
                        traceback.format_exc()[:2000]
                    )
                except Exception:
                    logger.error("Phase 5a: also failed to log error to DB")

            if check_timeout("after_save_raw"):
                db.complete_pipeline_run(run_id, stats, source_stats=_build_source_stats(
                    source_results, filter_stats=filter_stats))
                return stats

            # Phase 5b: Batch upsert jobs
            logger.info(f"Phase 5b: Batch upserting {len(filtered_jobs)} filtered jobs")
            try:
                company_lookup = db.batch_resolve_company_ids()
                logger.info(f"Company lookup: {len(company_lookup.get('by_token', {}))} tokens, {len(company_lookup.get('by_name', {}))} names")

                # Pre-upsert title dedup (in-memory, ~3s, can't be skipped by timeout)
                try:
                    pre_dedup_count = db.pre_upsert_title_dedup(filtered_jobs, company_lookup)
                    if pre_dedup_count:
                        logger.info(f"Pre-upsert title dedup: {pre_dedup_count} duplicates marked/removed")
                        stats['pre_upsert_dedup'] = pre_dedup_count
                except Exception as e:
                    logger.warning(f"Pre-upsert title dedup failed (non-fatal): {e}")

                upserted = db.batch_upsert_jobs(filtered_jobs, company_lookup)
                stats['jobs_ingested'] = upserted
                logger.info(f"Batch upsert complete: {upserted} jobs")
                for job in filtered_jobs:
                    new_to_db_counts[job.get('source', 'unknown')] += 1
            except Exception as e:
                logger.warning(f"Phase 5b FAILED: batch upsert crashed, falling back to individual: {e}")
                logger.warning(traceback.format_exc())
                db.log_pipeline_error(
                    run_id, 'phase5', 'batch_upsert',
                    'crash', str(e)[:500],
                    traceback.format_exc()[:2000]
                )
                # Fallback: individual upserts
                logger.info(f"Phase 5b fallback: upserting {len(filtered_jobs)} jobs individually")
                for idx, job in enumerate(filtered_jobs):
                    try:
                        db.upsert_job(job)
                        stats['jobs_ingested'] += 1
                        new_to_db_counts[job.get('source', 'unknown')] += 1
                        if (idx + 1) % 50 == 0:
                            logger.info(f"Phase 5b fallback progress: {idx + 1}/{len(filtered_jobs)}")
                    except Exception as e2:
                        error_id = (job.get('apply_url', 'unknown') or 'unknown')[:200]
                        logger.error(f"Phase 5b fallback: failed to upsert job {idx}: {e2}")
                        db.log_pipeline_error(
                            run_id, 'storage',
                            error_id,
                            'insert_error', str(e2)[:500],
                            traceback.format_exc()[:2000]
                        )

            if check_timeout("after_batch_upsert"):
                db.complete_pipeline_run(run_id, stats, source_stats=_build_source_stats(
                    source_results, new_to_db_counts=new_to_db_counts, filter_stats=filter_stats))
                return stats

            # Phase 5c: Link raw jobs to canonical jobs
            logger.info("Phase 5c: Linking raw jobs to canonical jobs")
            try:
                linked = db.link_run_raw_to_canonical(run_id)
                logger.info(f"Phase 5c complete: linked {linked} raw->canonical")
            except Exception as e:
                logger.error(f"Phase 5c FAILED: link raw->canonical crashed: {e}")
                logger.error(traceback.format_exc())
                db.log_pipeline_error(
                    run_id, 'phase5', 'link_raw_canonical',
                    'crash', str(e)[:500],
                    traceback.format_exc()[:2000]
                )

            if check_timeout("after_link_canonical"):
                db.complete_pipeline_run(run_id, stats, source_stats=_build_source_stats(
                    source_results, new_to_db_counts=new_to_db_counts, filter_stats=filter_stats))
                return stats
        else:
            logger.info("DRY_RUN mode - skipping database writes")
            stats['jobs_ingested'] = len(filtered_jobs)

        # Phase 5d: Mark title-level duplicates for recently upserted jobs
        try:
            pairs = [(j.get('title', ''), j.get('company_name', ''))
                     for j in filtered_jobs if j.get('title') and j.get('company_name')]
            if pairs:
                dedup_count = db.mark_title_duplicates(pairs)
                stats['duplicates_marked'] = dedup_count
        except Exception as e:
            logger.error(f"Phase 5e title-dedup failed (non-fatal): {e}")

        # Phase 5d-post: Check for self-referential duplicate_of (regression tripwire)
        try:
            self_ref_count = db.check_self_referential_dupes()
            if self_ref_count > 0:
                stats['self_ref_dupes_fixed'] = self_ref_count
        except Exception as e:
            logger.warning(f"Self-ref dupe check failed (non-fatal): {e}")

        if check_timeout("after_title_dedup"):
            db.complete_pipeline_run(run_id, stats, source_stats=_build_source_stats(
                source_results, new_to_db_counts=new_to_db_counts, filter_stats=filter_stats))
            return stats

        # Phase 5e: Trigger dashboard API enrichment for unenriched jobs
        if not DRY_RUN and DASHBOARD_URL:
            try:
                import requests as http_requests
                enrich_url = f"{DASHBOARD_URL.rstrip('/')}/api/enrich"
                logger.info(f"Phase 5e: Triggering dashboard enrichment at {enrich_url}")
                resp = http_requests.post(enrich_url, json={}, timeout=290)
                if resp.ok:
                    enrich_data = resp.json()
                    summary = enrich_data.get('summary', {})
                    stats['enriched_via_api'] = summary.get('enriched', 0)
                    stats['enrich_api_errors'] = summary.get('errors', 0)
                    logger.info(
                        f"Phase 5e complete: {summary.get('enriched', 0)} enriched, "
                        f"{summary.get('skipped', 0)} skipped, {summary.get('errors', 0)} errors"
                    )
                else:
                    logger.warning(f"Phase 5e: Dashboard enrich API returned {resp.status_code}")
            except Exception as e:
                logger.warning(f"Phase 5e: Dashboard enrichment failed (non-fatal): {e}")
        elif not DASHBOARD_URL:
            logger.info("Skipping enrichment (DASHBOARD_URL not configured)")

        # Complete run with analytics
        source_stats = _build_source_stats(
            source_results,
            new_to_db_counts=new_to_db_counts,
            filter_stats=filter_stats,
        )
        elapsed = time.time() - start_time
        logger.info(f"Pipeline complete in {elapsed:.1f}s: {stats}")
        db.complete_pipeline_run(run_id, stats, source_stats=source_stats)
        return stats

    except Exception as e:
        elapsed = time.time() - start_time
        logger.exception(f"Pipeline failed after {elapsed:.1f}s")
        db.fail_pipeline_run(run_id, str(e)[:500])
        raise


def _update_token_health(
    companies: List[Dict],
    tokens_with_raw_results: set,
    run_id: str,
    db: SupabaseClient
) -> None:
    """Update zero-result streak counters for token health monitoring.

    Uses raw API results (pre-filter) so companies with active boards
    but no currently-matching roles don't get falsely marked as dead.
    """
    try:
        tokens_with_results = tokens_with_raw_results

        token_to_id = {}
        scraped_ids = set()
        for c in companies:
            provider = c.get('ats_provider', '')
            if provider in ('greenhouse', 'lever', 'ashby', 'workday',
                           'workable', 'gem', 'recruitee', 'pinpoint'):
                cid = c['id']
                token = c.get('ats_token')
                if token:
                    token_to_id[token] = cid
                    scraped_ids.add(cid)

        companies_with_results = {
            token_to_id[t] for t in tokens_with_results if t in token_to_id
        }

        flagged = db.update_zero_result_streaks(companies_with_results, scraped_ids, run_id)
        if flagged:
            logger.warning(f"Token health: {flagged} new zero-result streak flags")
        logger.info(
            f"Token health: {len(companies_with_results)}/{len(scraped_ids)} "
            f"companies had filtered results"
        )
    except Exception as e:
        logger.error(f"Token health update failed (non-fatal): {e}")


def _flatten_source_results(source_results: dict) -> list:
    """Flatten source_results dict into a single jobs list."""
    all_jobs = []
    for source_data in source_results.values():
        all_jobs.extend(source_data['jobs'])
    return all_jobs


def safe_fetch(
    source: str,
    identifier: str,
    fetch_fn: Callable,
    run_id: str,
    db: SupabaseClient
) -> List[Dict]:
    """Wrap fetch calls with error handling. Returns empty list on failure."""
    try:
        result = fetch_fn()
        return result if result else []
    except Exception as e:
        logger.error(f"Error fetching {source}:{identifier}: {e}")
        try:
            db.log_pipeline_error(
                run_id, source, identifier[:200], 'fetch_error',
                str(e)[:500], traceback.format_exc()[:2000]
            )
        except Exception as log_err:
            logger.error(f"Failed to log error to DB: {log_err}")
        return []


def _print_summary(stats: Dict, elapsed: float) -> None:
    """Print a human-readable pipeline summary to the terminal."""
    discovered = stats.get('jobs_discovered', 0)
    after_dedup = stats.get('jobs_after_dedup', 0)
    after_filter = stats.get('jobs_after_filter', 0)
    ingested = stats.get('jobs_ingested', 0)
    succeeded = stats.get('sources_succeeded', 0)
    failed = stats.get('sources_failed', 0)
    new_cos = stats.get('new_companies', 0)
    dupes_marked = stats.get('duplicates_marked', 0)
    enriched = stats.get('enriched_via_api', 0)
    timeout = stats.get('timeout_reached', False)

    dedup_pct = ((discovered - after_dedup) / discovered * 100) if discovered else 0
    filter_pct = ((after_dedup - after_filter) / after_dedup * 100) if after_dedup else 0

    mins, secs = divmod(int(elapsed), 60)

    print()
    print("=" * 52)
    print("  PIPELINE SUMMARY")
    print("=" * 52)
    print(f"  Duration        {mins}m {secs}s" + (" (TIMEOUT)" if timeout else ""))
    print(f"  Sources         {succeeded} ok / {failed} failed")
    print("-" * 52)
    print(f"  Discovered      {discovered:,}")
    print(f"  After dedup     {after_dedup:,}  (-{dedup_pct:.0f}%)")
    print(f"  After filter    {after_filter:,}  (-{filter_pct:.0f}%)")
    print(f"  Ingested to DB  {ingested:,}")
    if dupes_marked:
        print(f"  Dupes marked    {dupes_marked:,}")
    if new_cos:
        print(f"  New companies   {new_cos:,}")
    if enriched:
        print(f"  Enriched (API)  {enriched:,}")
    print("=" * 52)
    print()


if __name__ == '__main__':
    _start = time.time()
    try:
        stats = run_pipeline()
        _print_summary(stats, time.time() - _start)
        sys.exit(0)
    except Exception as e:
        print(f"\nPipeline failed after {time.time() - _start:.0f}s: {e}")
        traceback.print_exc()
        sys.exit(1)
