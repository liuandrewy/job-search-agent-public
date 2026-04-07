"""Unified ATS slug backfill for unlinked companies.

Discovers ATS providers for companies in the jobs table that have no company_id,
using a 3-tier approach:
  Tier 0: Extract tokens from canonical_url (instant, no API calls)
  Tier 1: Standard slug probing via ATS APIs
  Tier 2: Extended slug probing with creative patterns

Usage:
  python scripts/backfill_company_ats.py --dry-run --tier 0
  python scripts/backfill_company_ats.py --tier all --resume
  python scripts/backfill_company_ats.py --tier 1 --source wellfound --limit 100
"""

import argparse
import json
import os
import re
import sys
import time
from collections import defaultdict
from pathlib import Path

from dotenv import load_dotenv
import requests

# Add project root to path for imports
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.utils.token_extractor import extract_token
from src.utils.slug_generator import generate_slugs, generate_extended_slugs
from src.utils.ats_prober import probe_company

load_dotenv()

SUPABASE_URL = os.environ['SUPABASE_URL']
SUPABASE_KEY = os.environ['SUPABASE_SERVICE_KEY']
SB_HEADERS = {'apikey': SUPABASE_KEY, 'Authorization': f'Bearer {SUPABASE_KEY}'}

CHECKPOINT_FILE = '_ats_backfill_checkpoint.json'


# ---------------------------------------------------------------------------
# Data fetching
# ---------------------------------------------------------------------------

def fetch_unlinked_jobs(source_filter=None):
    """Fetch all jobs with company_id IS NULL, paginated."""
    all_jobs = []
    offset = 0
    params = {
        'select': 'id,company_name,canonical_url,source',
        'company_id': 'is.null',
        'duplicate_of': 'is.null',
        'order': 'company_name.asc',
        'limit': 1000,
    }
    if source_filter:
        params['source'] = f'eq.{source_filter}'

    while True:
        params['offset'] = offset
        r = requests.get(f'{SUPABASE_URL}/rest/v1/jobs', headers=SB_HEADERS, params=params)
        r.raise_for_status()
        batch = r.json()
        all_jobs.extend(batch)
        if len(batch) < 1000:
            break
        offset += 1000

    return all_jobs


def group_by_company(jobs):
    """Group jobs by company_name -> {sources, job_ids, sample_urls, count}."""
    companies = {}
    for j in jobs:
        name = j['company_name']
        if name not in companies:
            companies[name] = {
                'sources': set(),
                'job_ids': [],
                'sample_urls': [],
                'count': 0,
            }
        companies[name]['sources'].add(j['source'])
        companies[name]['job_ids'].append(j['id'])
        companies[name]['count'] += 1
        url = j.get('canonical_url', '')
        if url and url not in companies[name]['sample_urls']:
            companies[name]['sample_urls'].append(url)
    return companies


def load_existing_companies():
    """Load companies table into lookup dicts."""
    all_companies = []
    offset = 0
    while True:
        r = requests.get(f'{SUPABASE_URL}/rest/v1/companies', headers=SB_HEADERS, params={
            'select': 'id,name,ats_provider,ats_token',
            'limit': 1000,
            'offset': offset,
        })
        r.raise_for_status()
        batch = r.json()
        all_companies.extend(batch)
        if len(batch) < 1000:
            break
        offset += 1000

    by_key = {}  # (provider, token) -> company_id
    by_name = {}  # name_lower -> company_id
    for c in all_companies:
        by_key[(c['ats_provider'], c['ats_token'])] = c['id']
        by_name[c['name'].lower()] = c['id']

    return by_key, by_name


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def extract_wellfound_slug(urls):
    """Extract wellfound company slug from a list of URLs."""
    for url in urls:
        m = re.search(r'wellfound\.com/company/([^/]+)', url)
        if m:
            slug = m.group(1)
            # Remove trailing disambiguation numbers (e.g., motive-2 -> motive)
            clean = re.sub(r'-\d+$', '', slug)
            return clean
    return None


def find_or_create_company(provider, token, display_name, by_key, dry_run):
    """Find existing company or create new one. Returns company_id."""
    key = (provider, token)
    if key in by_key:
        return by_key[key]

    if dry_run:
        return None

    # Check DB directly (another run may have created it)
    r = requests.get(f'{SUPABASE_URL}/rest/v1/companies', headers=SB_HEADERS, params={
        'select': 'id',
        'ats_provider': f'eq.{provider}',
        'ats_token': f'eq.{token}',
        'limit': 1,
    })
    existing = r.json()
    if existing:
        cid = existing[0]['id']
        by_key[key] = cid
        return cid

    # Create
    create_headers = {**SB_HEADERS, 'Content-Type': 'application/json', 'Prefer': 'return=representation'}
    resp = requests.post(f'{SUPABASE_URL}/rest/v1/companies', headers=create_headers, json={
        'name': display_name,
        'ats_provider': provider,
        'ats_token': token,
        'is_active': True,
    })
    if resp.status_code in (200, 201):
        cid = resp.json()[0]['id']
        by_key[key] = cid
        return cid
    else:
        print(f"    ERROR creating company {display_name}: {resp.status_code} {resp.text}")
        return None


def link_jobs(company_id, job_ids, dry_run):
    """Batch-update jobs to set company_id, in groups of 50."""
    if dry_run or not company_id:
        return
    link_headers = {**SB_HEADERS, 'Content-Type': 'application/json', 'Prefer': 'return=minimal'}
    for i in range(0, len(job_ids), 50):
        batch = job_ids[i:i + 50]
        ids_str = ','.join(batch)
        resp = requests.patch(
            f'{SUPABASE_URL}/rest/v1/jobs',
            headers=link_headers,
            params={'id': f'in.({ids_str})'},
            json={'company_id': company_id},
        )
        if resp.status_code not in (200, 204):
            print(f"    ERROR linking jobs: {resp.status_code} {resp.text}")


def match_by_name(name, by_name):
    """Try case-insensitive name match against existing companies."""
    return by_name.get(name.lower())


# ---------------------------------------------------------------------------
# Checkpoint
# ---------------------------------------------------------------------------

def load_checkpoint():
    if os.path.exists(CHECKPOINT_FILE):
        with open(CHECKPOINT_FILE) as f:
            return json.load(f)
    return None


def save_checkpoint(completed, results):
    with open(CHECKPOINT_FILE, 'w') as f:
        json.dump({
            'completed_companies': list(completed),
            'results': results,
            'timestamp': time.strftime('%Y-%m-%dT%H:%M:%S'),
        }, f, indent=2)


# ---------------------------------------------------------------------------
# Tiers
# ---------------------------------------------------------------------------

def tier0_url_extraction(companies, by_key, by_name, completed, results, dry_run):
    """Tier 0: Extract ATS tokens from canonical_url."""
    print("\n=== TIER 0: URL Token Extraction ===")
    found = 0
    jobs_linked = 0

    for name, info in sorted(companies.items(), key=lambda x: -x[1]['count']):
        if name in completed:
            continue

        # Try extracting token from any of this company's URLs
        token_info = None
        for url in info['sample_urls']:
            token_info = extract_token(url)
            if token_info:
                break

        if not token_info:
            continue

        provider, token = token_info['provider'], token_info['token']
        found += 1
        jobs_linked += info['count']
        sources_str = ','.join(sorted(info['sources']))
        action = "DRY-RUN" if dry_run else "LINKED"
        print(f"  {action}: {name} -> {provider}/{token} ({info['count']} jobs, {sources_str})")

        cid = find_or_create_company(provider, token, name, by_key, dry_run)
        link_jobs(cid, info['job_ids'], dry_run)
        completed.add(name)
        results.append({
            'company_name': name,
            'provider': provider,
            'token': token,
            'tier': 0,
            'job_count': info['count'],
            'sources': list(info['sources']),
        })

    print(f"  Tier 0: {found} companies, {jobs_linked} jobs")
    return found, jobs_linked


def tier1_slug_probing(companies, by_key, by_name, completed, results, dry_run, limit, delay, min_jobs=1):
    """Tier 1: Standard slug probing."""
    print(f"\n=== TIER 1: Standard Slug Probing (min_jobs={min_jobs}) ===")
    found = 0
    name_matched = 0
    jobs_linked = 0
    probed = 0

    remaining = [(n, i) for n, i in companies.items() if n not in completed]
    remaining.sort(key=lambda x: -x[1]['count'])
    if limit:
        remaining = remaining[:limit]

    for idx, (name, info) in enumerate(remaining):
        # First: try name match against existing companies
        existing_id = match_by_name(name, by_name)
        if existing_id:
            name_matched += 1
            jobs_linked += info['count']
            sources_str = ','.join(sorted(info['sources']))
            action = "DRY-RUN" if dry_run else "NAME-MATCH"
            print(f"  [{idx + 1}/{len(remaining)}] {action}: {name} ({info['count']} jobs, {sources_str})")
            link_jobs(existing_id, info['job_ids'], dry_run)
            completed.add(name)
            results.append({
                'company_name': name,
                'provider': 'name_match',
                'token': '',
                'tier': 1,
                'job_count': info['count'],
                'sources': list(info['sources']),
            })
            continue

        # Skip low-job-count companies for API probing (saves time)
        if info['count'] < min_jobs:
            continue

        # Generate slugs
        slugs = generate_slugs(name)

        # Prepend wellfound slug if available
        wf_slug = extract_wellfound_slug(info['sample_urls'])
        if wf_slug:
            # Wellfound slug first (high signal), then name-based
            wf_variants = [wf_slug, wf_slug.replace('-', '')]
            slugs = [s for s in wf_variants if s not in slugs] + slugs

        if not slugs:
            continue

        probed += 1
        result = probe_company(slugs)
        time.sleep(delay)

        if result:
            found += 1
            jobs_linked += info['count']
            sources_str = ','.join(sorted(info['sources']))
            action = "DRY-RUN" if dry_run else "FOUND"
            print(f"  [{idx + 1}/{len(remaining)}] {action}: {name} -> {result['provider']}/{result['token']} "
                  f"({result.get('job_count', '?')} ATS jobs, {info['count']} our jobs, {sources_str})")

            cid = find_or_create_company(result['provider'], result['token'], name, by_key, dry_run)
            link_jobs(cid, info['job_ids'], dry_run)
            completed.add(name)
            results.append({
                'company_name': name,
                'provider': result['provider'],
                'token': result['token'],
                'tier': 1,
                'job_count': info['count'],
                'ats_job_count': result.get('job_count', 0),
                'sources': list(info['sources']),
            })
        else:
            if info['count'] >= 3:
                print(f"  [{idx + 1}/{len(remaining)}] not found: {name} ({info['count']} jobs, {len(slugs)} slugs tried)")

        # Checkpoint every 50 companies
        if probed % 50 == 0:
            save_checkpoint(completed, results)

    save_checkpoint(completed, results)
    print(f"  Tier 1: {found} probed + {name_matched} name-matched = {found + name_matched} companies, {jobs_linked} jobs")
    return found + name_matched, jobs_linked


def tier2_extended_probing(companies, by_key, by_name, completed, results, dry_run, limit, delay, min_jobs=1):
    """Tier 2: Extended slug probing with creative patterns."""
    print(f"\n=== TIER 2: Extended Slug Probing (min_jobs={min_jobs}) ===")
    found = 0
    jobs_linked = 0
    probed = 0

    remaining = [(n, i) for n, i in companies.items() if n not in completed]
    remaining.sort(key=lambda x: -x[1]['count'])
    if limit:
        remaining = remaining[:limit]

    for idx, (name, info) in enumerate(remaining):
        if info['count'] < min_jobs:
            continue

        slugs = generate_extended_slugs(name)

        # Add wellfound-specific extended variants
        wf_slug = extract_wellfound_slug(info['sample_urls'])
        if wf_slug:
            wf_root = wf_slug.replace('-', '')
            extras = [
                wf_slug, wf_root,
                f'go{wf_root}', f'{wf_root}hq', f'join{wf_root}',
                f'{wf_root}careers', f'hire{wf_root}',
            ]
            slugs = [s for s in extras if s not in slugs] + slugs

        if not slugs:
            continue

        probed += 1
        result = probe_company(slugs)
        time.sleep(delay)

        if result:
            found += 1
            jobs_linked += info['count']
            sources_str = ','.join(sorted(info['sources']))
            action = "DRY-RUN" if dry_run else "FOUND"
            print(f"  [{idx + 1}/{len(remaining)}] {action}: {name} -> {result['provider']}/{result['token']} "
                  f"({result.get('job_count', '?')} ATS jobs, {info['count']} our jobs, {sources_str})")

            cid = find_or_create_company(result['provider'], result['token'], name, by_key, dry_run)
            link_jobs(cid, info['job_ids'], dry_run)
            completed.add(name)
            results.append({
                'company_name': name,
                'provider': result['provider'],
                'token': result['token'],
                'tier': 2,
                'job_count': info['count'],
                'ats_job_count': result.get('job_count', 0),
                'sources': list(info['sources']),
            })
        else:
            if info['count'] >= 5:
                print(f"  [{idx + 1}/{len(remaining)}] not found: {name} ({info['count']} jobs, {len(slugs)} slugs)")

        if probed % 50 == 0:
            save_checkpoint(completed, results)

    save_checkpoint(completed, results)
    print(f"  Tier 2: {found} companies, {jobs_linked} jobs")
    return found, jobs_linked


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def print_report(results, companies, completed):
    """Print summary stats."""
    total_companies = len(companies)
    total_linked = len([r for r in results if r['provider'] != 'skipped'])
    total_jobs = sum(r['job_count'] for r in results)
    not_found = total_companies - len(completed)

    print("\n" + "=" * 60)
    print("BACKFILL REPORT")
    print("=" * 60)
    print(f"Total companies scanned: {total_companies}")
    print(f"Companies linked:        {total_linked} ({total_linked * 100 // max(total_companies, 1)}%)")
    print(f"Jobs linked:             {total_jobs}")
    print(f"Not found:               {not_found}")

    # By tier
    by_tier = defaultdict(lambda: {'companies': 0, 'jobs': 0})
    for r in results:
        by_tier[r['tier']]['companies'] += 1
        by_tier[r['tier']]['jobs'] += r['job_count']
    print("\nBy tier:")
    for tier in sorted(by_tier):
        t = by_tier[tier]
        print(f"  Tier {tier}: {t['companies']} companies, {t['jobs']} jobs")

    # By provider
    by_provider = defaultdict(lambda: {'companies': 0, 'jobs': 0})
    for r in results:
        by_provider[r['provider']]['companies'] += 1
        by_provider[r['provider']]['jobs'] += r['job_count']
    print("\nBy provider:")
    for prov, t in sorted(by_provider.items(), key=lambda x: -x[1]['companies']):
        print(f"  {prov}: {t['companies']} companies, {t['jobs']} jobs")

    # Top not-found companies
    not_found_list = [(n, i) for n, i in companies.items() if n not in completed]
    not_found_list.sort(key=lambda x: -x[1]['count'])
    if not_found_list:
        print(f"\nTop unresolved companies ({min(20, len(not_found_list))} of {len(not_found_list)}):")
        for name, info in not_found_list[:20]:
            sources_str = ','.join(sorted(info['sources']))
            print(f"  {info['count']:3d} jobs | {name} ({sources_str})")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description='Backfill ATS slugs for unlinked companies')
    parser.add_argument('--dry-run', action='store_true', help='Preview only, no DB changes')
    parser.add_argument('--tier', default='all', choices=['0', '1', '2', 'all'],
                        help='Which tier(s) to run (default: all)')
    parser.add_argument('--source', default=None, help='Limit to a single source (e.g., wellfound)')
    parser.add_argument('--limit', type=int, default=None, help='Max companies to probe per tier')
    parser.add_argument('--resume', action='store_true', help='Resume from checkpoint')
    parser.add_argument('--delay', type=float, default=0.3, help='Delay between API probes (seconds)')
    parser.add_argument('--min-jobs', type=int, default=1,
                        help='Only probe companies with at least this many jobs (default: 1)')
    args = parser.parse_args()

    if args.dry_run:
        print("*** DRY RUN — no DB changes will be made ***\n")

    # 1. Fetch unlinked jobs
    print("Fetching unlinked jobs...")
    jobs = fetch_unlinked_jobs(source_filter=args.source)
    companies = group_by_company(jobs)
    print(f"Found {len(jobs)} unlinked jobs across {len(companies)} companies")

    # 2. Load existing companies
    print("Loading existing companies...")
    by_key, by_name = load_existing_companies()
    print(f"Loaded {len(by_key)} existing companies")

    # 3. Load checkpoint if resuming
    completed = set()
    results = []
    if args.resume:
        checkpoint = load_checkpoint()
        if checkpoint:
            completed = set(checkpoint['completed_companies'])
            results = checkpoint['results']
            print(f"Resumed from checkpoint: {len(completed)} companies already processed")

    # 4. Run tiers
    total_found = 0
    total_jobs_linked = 0

    if args.tier in ('0', 'all'):
        f, j = tier0_url_extraction(companies, by_key, by_name, completed, results, args.dry_run)
        total_found += f
        total_jobs_linked += j

    if args.tier in ('1', 'all'):
        f, j = tier1_slug_probing(companies, by_key, by_name, completed, results,
                                  args.dry_run, args.limit, args.delay, args.min_jobs)
        total_found += f
        total_jobs_linked += j

    if args.tier in ('2', 'all'):
        f, j = tier2_extended_probing(companies, by_key, by_name, completed, results,
                                      args.dry_run, args.limit, args.delay, args.min_jobs)
        total_found += f
        total_jobs_linked += j

    # 5. Report
    print_report(results, companies, completed)

    # Clean up checkpoint (all work is written to DB)
    if os.path.exists(CHECKPOINT_FILE):
        os.remove(CHECKPOINT_FILE)
        print(f"\nCheckpoint cleaned up: {CHECKPOINT_FILE}")


if __name__ == '__main__':
    main()
