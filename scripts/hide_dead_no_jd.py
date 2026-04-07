#!/usr/bin/env python3
"""Hide confirmed-dead jobs that show as "no JD" on the JD Match page.

These are jobs that:
  1. Pass all JD Match eligibility filters (triage PASS, title filter, not hidden, etc.)
  2. Have NULL description_full (no JD to grade)
  3. Have a prior enrichment failure starting with "Closed:"

Before hiding, the script re-verifies each job against its ATS API to confirm
the posting is genuinely dead. Jobs with live ATS postings are enriched instead
of hidden.

For Ashby/Greenhouse jobs, the script also searches the company's current board
for fuzzy title matches — catching cases where a job was re-posted under a new ID.

Usage:
    py scripts/hide_dead_no_jd.py                  # Dry run (report only)
    py scripts/hide_dead_no_jd.py --commit          # Hide dead jobs + enrich found ones
    py scripts/hide_dead_no_jd.py --commit --all    # Include jobs without prior failure reason
"""

import argparse
import os
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from difflib import SequenceMatcher

import dotenv
import requests

dotenv.load_dotenv()

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from supabase import create_client

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

FUZZY_MATCH_THRESHOLD = 0.70   # title similarity to consider a re-posted match

# Words that distinguish fundamentally different roles — if one title has
# the word and the other doesn't, reject the match even if the ratio is high.
ROLE_DISTINGUISHING_WORDS = {
    'marketing', 'engineer', 'designer', 'recruiter', 'sales',
    'intern', 'analyst', 'scientist', 'counsel', 'legal',
}
MIN_DESCRIPTION_LENGTH = 200   # minimum chars for a valid description
ATS_REQUEST_DELAY = 0.3        # seconds between ATS API calls

# ---------------------------------------------------------------------------
# ATS API helpers
# ---------------------------------------------------------------------------

def try_ashby_posting(token: str, job_id: str) -> str | None:
    """Try to fetch a single Ashby posting by ID. Returns description or None."""
    try:
        r = requests.post('https://jobs.ashbyhq.com/api/non-user-graphql', json={
            'operationName': 'ApiJobPosting',
            'variables': {'organizationHostedJobsPageName': token, 'jobPostingId': job_id},
            'query': '''query ApiJobPosting($o: String!, $j: String!) {
                jobPosting(organizationHostedJobsPageName: $o, jobPostingId: $j) {
                    descriptionHtml descriptionPlain title
                }
            }'''.replace('$o', '$organizationHostedJobsPageName').replace('$j', '$jobPostingId'),
        }, timeout=10)
        if r.status_code == 200:
            posting = (r.json().get('data') or {}).get('jobPosting')
            if posting:
                return posting.get('descriptionHtml') or posting.get('descriptionPlain')
    except Exception:
        pass
    return None


def list_ashby_board(token: str) -> list[dict]:
    """List all postings on an Ashby company board."""
    try:
        r = requests.post('https://jobs.ashbyhq.com/api/non-user-graphql', json={
            'operationName': 'ApiJobBoardWithTeams',
            'variables': {'organizationHostedJobsPageName': token},
            'query': '''query ApiJobBoardWithTeams($organizationHostedJobsPageName: String!) {
                jobBoard(organizationHostedJobsPageName: $organizationHostedJobsPageName) {
                    jobPostings { id title descriptionPlain descriptionHtml }
                }
            }'''
        }, timeout=15)
        if r.status_code == 200:
            board = (r.json().get('data') or {}).get('jobBoard')
            return board.get('jobPostings', []) if board else []
    except Exception:
        pass
    return []


def try_greenhouse_posting(token: str, job_id: str) -> str | None:
    """Try to fetch a single Greenhouse posting. Returns description or None."""
    try:
        r = requests.get(
            f'https://boards-api.greenhouse.io/v1/boards/{token}/jobs/{job_id}?content=true',
            timeout=10,
        )
        if r.status_code == 200:
            return r.json().get('content')
    except Exception:
        pass
    return None


def list_greenhouse_board(token: str) -> list[dict]:
    """List all postings on a Greenhouse company board."""
    try:
        r = requests.get(
            f'https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true',
            timeout=15,
        )
        if r.status_code == 200:
            return r.json().get('jobs', [])
    except Exception:
        pass
    return []


def try_lever_posting(token: str, job_id: str) -> str | None:
    """Try to fetch a single Lever posting. Returns description or None."""
    try:
        r = requests.get(
            f'https://api.lever.co/v0/postings/{token}/{job_id}',
            timeout=10,
        )
        if r.status_code == 200:
            return r.json().get('description')
    except Exception:
        pass
    return None


# ---------------------------------------------------------------------------
# URL parsers
# ---------------------------------------------------------------------------

def parse_ashby_url(url: str):
    m = re.search(r'jobs\.ashbyhq\.com/([^/?]+)/([a-f0-9-]+)', url or '')
    return (m.group(1), m.group(2)) if m else (None, None)

def parse_ashby_token(url: str):
    m = re.search(r'jobs\.ashbyhq\.com/([^/?]+)', url or '')
    return m.group(1) if m else None

def parse_greenhouse_url(url: str):
    m = re.search(r'(?:boards|job-boards)\.greenhouse\.io/([^/]+)/jobs/(\d+)', url or '')
    return (m.group(1), m.group(2)) if m else (None, None)

def parse_greenhouse_token(url: str):
    m = re.search(r'(?:boards|job-boards)\.greenhouse\.io/([^/]+)', url or '')
    return m.group(1) if m else None

def parse_lever_url(url: str):
    m = re.search(r'jobs\.lever\.co/([^/]+)/([a-f0-9-]+)', url or '')
    return (m.group(1), m.group(2)) if m else (None, None)


# ---------------------------------------------------------------------------
# Fuzzy matching
# ---------------------------------------------------------------------------

def _role_word_guard(title_a: str, title_b: str) -> bool:
    """Return True if a distinguishing word appears in one title but not the other."""
    words_a = set(title_a.lower().split())
    words_b = set(title_b.lower().split())
    for w in ROLE_DISTINGUISHING_WORDS:
        if (w in words_a) != (w in words_b):
            return True
    return False


def fuzzy_title_match(target_title: str, postings: list[dict], key='title') -> dict | None:
    """Find best title match above threshold. Returns posting dict or None."""
    best, best_ratio = None, 0
    target_lower = target_title.lower().strip()
    for p in postings:
        # Skip if a distinguishing word mismatch (e.g. "Product Manager" vs "Product Marketing Manager")
        if _role_word_guard(target_title, p[key]):
            continue
        ratio = SequenceMatcher(None, target_lower, p[key].lower().strip()).ratio()
        if ratio > best_ratio:
            best_ratio = ratio
            best = p
    if best_ratio >= FUZZY_MATCH_THRESHOLD:
        best['_match_ratio'] = best_ratio
        return best
    return None


# ---------------------------------------------------------------------------
# Main logic
# ---------------------------------------------------------------------------

def get_no_jd_match_jobs(sb, include_no_failure=False) -> list[dict]:
    """Query jobs that appear as 'no JD' on the JD Match page."""
    jobs = []
    offset = 0
    while True:
        q = (sb.table('jobs')
            .select('id, title, company_name, canonical_url, enrichment_failure_reason, enriched_at')
            .eq('triage_verdict', 'PASS')
            .eq('passes_title_filter', True)
            .is_('description_full', 'null')
            .eq('is_hidden', False)
            .is_('duplicate_of', 'null')
            .not_.is_('location_bucket', 'null')
            .not_.is_('resume_fit_score', 'null')
            .order('resume_fit_score', desc=True)
            .range(offset, offset + 999))
        page = q.execute()
        jobs.extend(page.data)
        if len(page.data) < 1000:
            break
        offset += 1000

    if not include_no_failure:
        # Only process jobs that already have a "Closed:" failure — these are verified dead
        jobs = [j for j in jobs if (j.get('enrichment_failure_reason') or '').startswith('Closed')]

    return jobs


def verify_and_classify(jobs: list[dict]) -> dict:
    """Re-verify each job against its ATS. Returns classification dict."""
    results = {
        'enriched': [],       # [(job, description, source)]
        'confirmed_dead': [], # [(job, reason)]
        'uncertain': [],      # [(job, reason)]
    }

    # Group by ATS + company token for efficient board lookups
    ashby_groups = defaultdict(list)
    greenhouse_groups = defaultdict(list)

    for j in jobs:
        url = j['canonical_url'] or ''

        # --- Ashby ---
        token, jid = parse_ashby_url(url)
        if token and jid:
            # Try direct posting first
            desc = try_ashby_posting(token, jid)
            if desc and len(desc) > MIN_DESCRIPTION_LENGTH:
                results['enriched'].append((j, desc, f'ashby_api_direct'))
                print(f"  [ENRICHED] {j['company_name']} - {j['title']} ({len(desc)} chars via Ashby API)")
                time.sleep(ATS_REQUEST_DELAY)
                continue
            ashby_groups[token].append(j)
            time.sleep(ATS_REQUEST_DELAY)
            continue

        # Ashby homepage URL (no job ID)
        ashby_token = parse_ashby_token(url)
        if ashby_token and 'ashbyhq.com' in url:
            ashby_groups[ashby_token].append(j)
            continue

        # --- Greenhouse ---
        gh_token, gh_id = parse_greenhouse_url(url)
        if gh_token and gh_id:
            desc = try_greenhouse_posting(gh_token, gh_id)
            if desc and len(desc) > MIN_DESCRIPTION_LENGTH:
                results['enriched'].append((j, desc, f'greenhouse_api_direct'))
                print(f"  [ENRICHED] {j['company_name']} - {j['title']} ({len(desc)} chars via Greenhouse API)")
                time.sleep(ATS_REQUEST_DELAY)
                continue
            greenhouse_groups[gh_token].append(j)
            time.sleep(ATS_REQUEST_DELAY)
            continue

        # Greenhouse with token but no parseable ID
        gh_token_only = parse_greenhouse_token(url)
        if gh_token_only:
            greenhouse_groups[gh_token_only].append(j)
            continue

        # --- Lever ---
        lv_token, lv_id = parse_lever_url(url)
        if lv_token and lv_id:
            desc = try_lever_posting(lv_token, lv_id)
            if desc and len(desc) > MIN_DESCRIPTION_LENGTH:
                results['enriched'].append((j, desc, f'lever_api_direct'))
                print(f"  [ENRICHED] {j['company_name']} - {j['title']} ({len(desc)} chars via Lever API)")
            else:
                results['confirmed_dead'].append((j, 'Lever posting 404 or empty'))
                print(f"  [DEAD] {j['company_name']} - {j['title']} (Lever 404)")
            time.sleep(ATS_REQUEST_DELAY)
            continue

        # --- Other ATS (Google, Uber, Meta, Workday, etc.) ---
        results['confirmed_dead'].append((j, j.get('enrichment_failure_reason') or 'Non-ATS URL, no API available'))
        print(f"  [DEAD] {j['company_name']} - {j['title']} (non-ATS, prior: {(j.get('enrichment_failure_reason') or '')[:60]})")

    # --- Batch: Ashby board searches ---
    print(f"\n  Searching {len(ashby_groups)} Ashby boards for title matches...")
    for token, group_jobs in ashby_groups.items():
        postings = list_ashby_board(token)
        if not postings:
            for j in group_jobs:
                results['confirmed_dead'].append((j, f'Ashby board {token} has 0 postings'))
                print(f"    [DEAD] {j['company_name']} - {j['title']} (board empty)")
            time.sleep(ATS_REQUEST_DELAY)
            continue

        for j in group_jobs:
            match = fuzzy_title_match(j['title'], postings)
            if match:
                desc = match.get('descriptionHtml') or match.get('descriptionPlain') or ''
                if len(desc) > MIN_DESCRIPTION_LENGTH:
                    results['enriched'].append((j, desc, f'ashby_board_fuzzy_{match["_match_ratio"]:.0%}'))
                    print(f"    [ENRICHED] {j['company_name']} - '{j['title']}' matched '{match['title']}' ({match['_match_ratio']:.0%})")
                else:
                    results['confirmed_dead'].append((j, f'Ashby match found but desc too short ({len(desc)} chars)'))
            else:
                results['confirmed_dead'].append((j, f'Ashby board {token} has {len(postings)} postings but no title match'))
                print(f"    [DEAD] {j['company_name']} - {j['title']} (no match in {len(postings)} postings)")
        time.sleep(ATS_REQUEST_DELAY)

    # --- Batch: Greenhouse board searches ---
    print(f"\n  Searching {len(greenhouse_groups)} Greenhouse boards for title matches...")
    for token, group_jobs in greenhouse_groups.items():
        postings = list_greenhouse_board(token)
        if not postings:
            for j in group_jobs:
                results['confirmed_dead'].append((j, f'Greenhouse board {token} has 0 postings or 404'))
                print(f"    [DEAD] {j['company_name']} - {j['title']} (board empty/404)")
            time.sleep(ATS_REQUEST_DELAY)
            continue

        for j in group_jobs:
            match = fuzzy_title_match(j['title'], postings)
            if match:
                desc = match.get('content') or ''
                if len(desc) > MIN_DESCRIPTION_LENGTH:
                    results['enriched'].append((j, desc, f'greenhouse_board_fuzzy_{match["_match_ratio"]:.0%}'))
                    print(f"    [ENRICHED] {j['company_name']} - '{j['title']}' matched '{match['title']}' ({match['_match_ratio']:.0%})")
                else:
                    # Try fetching full content
                    full = try_greenhouse_posting(token, str(match['id']))
                    if full and len(full) > MIN_DESCRIPTION_LENGTH:
                        results['enriched'].append((j, full, f'greenhouse_board_fuzzy_{match["_match_ratio"]:.0%}'))
                        print(f"    [ENRICHED] {j['company_name']} - '{j['title']}' matched '{match['title']}' ({len(full)} chars)")
                    else:
                        results['confirmed_dead'].append((j, f'Greenhouse match but desc too short'))
            else:
                results['confirmed_dead'].append((j, f'Greenhouse board {token} has {len(postings)} postings but no title match'))
                print(f"    [DEAD] {j['company_name']} - {j['title']} (no match in {len(postings)} postings)")
        time.sleep(ATS_REQUEST_DELAY)

    return results


def apply_results(sb, results: dict, commit: bool):
    """Write results to database."""
    now = datetime.now(timezone.utc).isoformat()
    today = datetime.now().strftime('%Y-%m-%d')

    if results['enriched']:
        print(f"\n{'Writing' if commit else 'Would write'} {len(results['enriched'])} enriched jobs:")
        for j, desc, source in results['enriched']:
            print(f"  [{j['company_name']}] {j['title']} ({len(desc)} chars via {source})")
            if commit:
                sb.table('jobs').update({
                    'description_full': desc[:50000],
                    'enriched_at': now,
                    'enrichment_failure_reason': None,
                }).eq('id', j['id']).execute()

    if results['confirmed_dead']:
        print(f"\n{'Hiding' if commit else 'Would hide'} {len(results['confirmed_dead'])} confirmed-dead jobs:")
        for j, reason in results['confirmed_dead']:
            print(f"  [{j['company_name']}] {j['title']}")
            if commit:
                sb.table('jobs').update({
                    'is_hidden': True,
                    'enrichment_failure_reason': f"Closed: {reason} (auto-hidden {today})",
                    'enriched_at': now,
                }).eq('id', j['id']).execute()

    if results['uncertain']:
        print(f"\nUncertain ({len(results['uncertain'])} jobs — not touched):")
        for j, reason in results['uncertain']:
            print(f"  [{j['company_name']}] {j['title']} — {reason}")


def main():
    parser = argparse.ArgumentParser(description='Hide dead no-JD jobs from JD Match page')
    parser.add_argument('--commit', action='store_true', help='Actually write changes to DB')
    parser.add_argument('--all', action='store_true', help='Include jobs without prior "Closed:" failure')
    parser.add_argument('--limit', type=int, default=0, help='Max jobs to process (0 = all)')
    args = parser.parse_args()

    sb = create_client(os.environ['SUPABASE_URL'], os.environ['SUPABASE_SERVICE_KEY'])

    print("=== Hide Dead No-JD Jobs ===\n")
    print(f"Mode: {'COMMIT' if args.commit else 'DRY RUN'}")
    print(f"Include no-failure jobs: {args.all}\n")

    jobs = get_no_jd_match_jobs(sb, include_no_failure=args.all)
    if args.limit:
        jobs = jobs[:args.limit]

    print(f"Found {len(jobs)} no-JD jobs on JD Match page\n")

    if not jobs:
        print("Nothing to do!")
        return

    # Classify by ATS
    ats_counts = Counter()
    for j in jobs:
        url = j['canonical_url'] or ''
        if 'ashbyhq.com' in url:
            ats_counts['ashby'] += 1
        elif 'greenhouse.io' in url:
            ats_counts['greenhouse'] += 1
        elif 'lever.co' in url:
            ats_counts['lever'] += 1
        else:
            ats_counts['other'] += 1

    print(f"ATS breakdown: {dict(ats_counts)}\n")
    print("--- Verifying against ATS APIs ---\n")

    results = verify_and_classify(jobs)

    print(f"\n=== Summary ===")
    print(f"Enriched (JD found):  {len(results['enriched'])}")
    print(f"Confirmed dead:       {len(results['confirmed_dead'])}")
    print(f"Uncertain:            {len(results['uncertain'])}")

    apply_results(sb, results, commit=args.commit)

    if not args.commit and (results['enriched'] or results['confirmed_dead']):
        print(f"\nRun with --commit to apply changes.")


if __name__ == '__main__':
    main()
