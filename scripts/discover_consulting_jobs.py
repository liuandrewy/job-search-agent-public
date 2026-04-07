#!/usr/bin/env python3
"""Discover consulting roles from Greenhouse/Lever firms and insert matches."""

import re
import sys
import os
import time

# Fix Windows console encoding
sys.stdout.reconfigure(encoding='utf-8', errors='replace')

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.discovery.greenhouse import fetch_jobs as gh_fetch
from src.discovery.lever import fetch_jobs as lever_fetch
from src.storage.supabase_client import SupabaseClient
from src.processing.deduplication import deduplicate_jobs
from src.utils.url_normalizer import normalize_url

# ── Consulting firms to scrape ──────────────────────────────────────────
CONSULTING_FIRMS = [
    # Greenhouse firms
    {'name': 'West Monroe', 'ats_provider': 'greenhouse', 'ats_token': 'westmonroe4',
     'careers_url': 'https://www.westmonroe.com/careers'},
    {'name': 'Teneo', 'ats_provider': 'greenhouse', 'ats_token': 'teneo',
     'careers_url': 'https://www.teneo.com/careers/'},
    {'name': 'Charles River Associates', 'ats_provider': 'greenhouse', 'ats_token': 'charlesriverassociates',
     'careers_url': 'https://www.crai.com/careers/'},
    {'name': 'Capco', 'ats_provider': 'greenhouse', 'ats_token': 'capco',
     'careers_url': 'https://www.capco.com/Careers'},
    {'name': 'Attain Partners', 'ats_provider': 'greenhouse', 'ats_token': 'attainpartners',
     'careers_url': 'https://attain.com/careers/'},

    # Lever firms
    {'name': 'CrossCountry Consulting', 'ats_provider': 'lever', 'ats_token': 'crosscountry-consulting',
     'careers_url': 'https://crosscountry-consulting.com/careers/'},
    {'name': 'Point B', 'ats_provider': 'lever', 'ats_token': 'pointb',
     'careers_url': 'https://www.pointb.com/careers/'},
    {'name': 'Riveron', 'ats_provider': 'lever', 'ats_token': 'riveron',
     'careers_url': 'https://riveron.com/careers/'},
]

# ── Title filters — focused on S&O / consulting relevance ───────────────
# Must match at least one GOOD pattern (strategy/ops/supply chain focus)
GOOD_TITLE_PATTERNS = [
    r'strateg',                          # strategy, strategic
    r'operations(?!\s+(?:engineer|tech))',  # operations (not ops engineer)
    r'bizops', r'biz\s*ops',
    r'chief\s+of\s+staff',
    r'supply\s*chain', r'logistics',
    r'procurement', r'sourcing',
    r'transformation', r'value\s+creation',
    r'performance\s+improvement',
    r'management\s+consult',
    r'mergers?\s*[&+]\s*acquisitions?', r'm\s*&\s*a\b',
    r'due\s+diligence',
    r'outsourc',
    r'organization.*change', r'org\s+design',
]

# Exclude titles that are clearly outside S&O scope
BAD_TITLE_PATTERNS = [
    r'\bengineer', r'\bdevelop', r'\bsoftware', r'\bdata\s+scien',
    r'\bmachine\s+learn', r'\bdesign(?:er)?\b', r'\bux\b', r'\bui\b',
    r'\baccountant', r'\btax\b', r'\baudit(?:or)?\b', r'\blegal',
    r'\bnurse', r'\bphysic', r'\bclinical', r'\bmedical',
    r'\bsales\s+rep', r'\baccount\s+exec', r'\bbdr\b', r'\bsdr\b',
    r'\brecruit', r'\bhr\b', r'\bhuman\s+resource',
    r'\bintern\b', r'\bco-?op\b',
    r'\bcyber', r'\bsecurity\s+(?:engineer|analyst)',
    r'\bnetsuite\b', r'\bsalesforce\b', r'\bsap\b', r'\berp\b',
    r'\bcloud\b', r'\binfrastructure\b', r'\bnetwork\b',
    r'\bgis\b', r'\bmetering\b', r'\bappliance\b', r'\bregulatory\b',
    r'\bbanking\b', r'\binsurance\b',
    r'\bparalegal', r'\bcoordinator\b',
    r'costa\s+rica', r'\blondon\b',  # exclude non-US locations in title
]


def title_matches(title: str) -> bool:
    """Check if a job title matches our consulting S&O criteria."""
    t = title.lower()
    # First: exclude bad titles
    for pat in BAD_TITLE_PATTERNS:
        if re.search(pat, t):
            return False
    # Then: require at least one good pattern
    for pat in GOOD_TITLE_PATTERNS:
        if re.search(pat, t):
            return True
    return False


def assign_location_bucket(location: str, is_remote: bool) -> str:
    """Assign a location bucket based on location string."""
    loc = location.lower()
    if is_remote or 'remote' in loc:
        return 'remote'
    if 'austin' in loc or 'texas' in loc or ', tx' in loc:
        return 'austin'
    return 'other_us'


def main():
    client = SupabaseClient()
    total_inserted = 0
    total_scraped = 0
    total_matched = 0

    # ── Step 1: Upsert companies ────────────────────────────────────────
    print("=== Upserting consulting companies ===")
    company_ids = {}
    for firm in CONSULTING_FIRMS:
        result = client.upsert_company(firm)
        company_ids[firm['ats_token']] = result['id']
        print(f"  {firm['name']}: {result['id']}")

    # ── Step 2: Fetch jobs from each firm ───────────────────────────────
    print("\n=== Fetching jobs from consulting firms ===")
    all_matched_jobs = []

    for firm in CONSULTING_FIRMS:
        token = firm['ats_token']
        provider = firm['ats_provider']
        print(f"\n--- {firm['name']} ({provider}/{token}) ---")

        if provider == 'greenhouse':
            raw_jobs = gh_fetch(token)
        elif provider == 'lever':
            raw_jobs = lever_fetch(token)
        else:
            continue

        total_scraped += len(raw_jobs)
        print(f"  Fetched {len(raw_jobs)} total jobs")

        # Filter for relevant titles
        matched = []
        for job in raw_jobs:
            title = job.get('title', '')
            if title_matches(title):
                job['_firm'] = firm['name']
                job['company_name'] = firm['name']
                job['company_id'] = company_ids[token]
                matched.append(job)

        total_matched += len(matched)
        all_matched_jobs.extend(matched)

        if matched:
            print(f"  Matched {len(matched)} relevant titles:")
            for j in matched:
                print(f"    - {j['title']} ({j.get('location', 'N/A')})")
        else:
            print(f"  No matching titles found")

        time.sleep(0.5)  # Rate limit between companies

    # ── Step 3: Deduplicate and insert ──────────────────────────────────
    print(f"\n=== Inserting {len(all_matched_jobs)} matched jobs ===")

    for job in all_matched_jobs:
        # Build canonical URL — prefer greenhouse/lever board URLs with job IDs
        apply_url = job.get('apply_url', '')
        raw_payload = job.get('raw_payload', {})
        source = job.get('source', '')

        # For Greenhouse: use boards-api URL pattern with job ID in path
        if source == 'greenhouse_api' and raw_payload.get('id'):
            token = job.get('company_token', job.get('source_identifier', ''))
            job_id = raw_payload['id']
            canonical_url = f'https://boards.greenhouse.io/{token}/jobs/{job_id}'
        # For Lever: hostedUrl is already clean
        elif source == 'lever_api':
            canonical_url = normalize_url(apply_url) if apply_url else apply_url
        else:
            canonical_url = normalize_url(apply_url) if apply_url else apply_url

        if not canonical_url:
            print(f"  SKIP (no URL): {job['title']}")
            continue

        location = job.get('location', '')
        is_remote = job.get('is_remote', False)
        bucket = assign_location_bucket(location, is_remote)

        job_data = {
            'canonical_url': canonical_url,
            'title': job['title'],
            'company_name': job['company_name'],
            'company_id': job['company_id'],
            'source': job.get('source', 'manual'),
            'location': location,
            'description_snippet': job.get('description_snippet', ''),
            'description_html': job.get('description_html', ''),
            'department': job.get('department', ''),
            'team': job.get('team', ''),
            'employment_type': job.get('employment_type', 'Full-time'),
            'is_remote': is_remote,
            'posted_at': job.get('posted_at'),
            'salary_min': job.get('salary_min'),
            'salary_max': job.get('salary_max'),
            'salary_currency': job.get('salary_currency'),
            'salary_text': job.get('salary_text'),
            'passes_title_filter': True,
            'role_tier': 'primary',
            'location_bucket': bucket,
            'search_track': 'consulting',
        }

        try:
            result = client.upsert_job(job_data)
            total_inserted += 1
            print(f"  + {result['title']} @ {job['company_name']} ({location})")
        except Exception as e:
            print(f"  FAIL: {job['title']} @ {job['company_name']}: {e}")

    # ── Summary ─────────────────────────────────────────────────────────
    print(f"\n{'='*60}")
    print(f"=== SUMMARY ===")
    print(f"  Companies added: {len(CONSULTING_FIRMS)}")
    print(f"  Total jobs scraped: {total_scraped}")
    print(f"  Title-matched: {total_matched}")
    print(f"  Inserted to DB: {total_inserted}")
    print(f"{'='*60}")


if __name__ == '__main__':
    main()
