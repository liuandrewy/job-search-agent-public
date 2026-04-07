"""Alternative approach: Use company names from BuiltIn listing to probe ATS APIs directly.

Instead of visiting each detail page (which gets rate-limited), take the company
names from the listing page and try common slug patterns against Greenhouse/Lever/Ashby.
"""

import sys
import os
import json
import time
import re
from collections import Counter
from urllib.parse import urlparse, quote

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

import requests
from bs4 import BeautifulSoup
from src.storage.supabase_client import SupabaseClient


def slugify(name):
    """Generate possible ATS slugs from a company name."""
    name = name.lower().strip()
    # Remove common suffixes
    for suffix in [', inc.', ', inc', ' inc.', ' inc', ', llc', ' llc', ' co.', ' co',
                   ' solutions', ' software', ' technologies', ' technology',
                   ' interactive software', ' interactive']:
        if name.endswith(suffix):
            name = name[:-len(suffix)].strip()

    # Generate slug variants
    slugs = set()
    # Basic slug: lowercase, replace spaces with hyphens
    basic = re.sub(r'[^a-z0-9]+', '-', name).strip('-')
    slugs.add(basic)
    # No hyphens (concatenated)
    slugs.add(basic.replace('-', ''))
    # Underscores
    slugs.add(basic.replace('-', '_'))
    # Just first word
    if '-' in basic:
        slugs.add(basic.split('-')[0])

    # Special known mappings
    KNOWN = {
        'realtor.com': ['rdccareers'],
        'rigup': ['workrise'],
        'workrise': ['workrise'],
        'tapestry - coach and k': ['tapestry'],
        '2k': ['2k'],
    }
    for k, v in KNOWN.items():
        if k in name:
            slugs.update(v)

    return [s for s in slugs if len(s) >= 2]


def probe_greenhouse(slug, timeout=5):
    """Check if a Greenhouse board exists for this slug."""
    try:
        resp = requests.get(
            f'https://boards-api.greenhouse.io/v1/boards/{slug}/jobs',
            timeout=timeout
        )
        if resp.status_code == 200:
            data = resp.json()
            job_count = len(data.get('jobs', []))
            return job_count
    except Exception:
        pass
    return None


def probe_lever(slug, timeout=5):
    """Check if a Lever board exists for this slug."""
    try:
        resp = requests.get(
            f'https://api.lever.co/v0/postings/{slug}?mode=json',
            timeout=timeout
        )
        if resp.status_code == 200:
            data = resp.json()
            return len(data)
    except Exception:
        pass
    return None


def probe_ashby(slug, timeout=5):
    """Check if an Ashby board exists for this slug."""
    try:
        resp = requests.get(
            f'https://jobs.ashbyhq.com/{slug}',
            timeout=timeout,
            headers={'User-Agent': 'Mozilla/5.0'},
            allow_redirects=False
        )
        # Ashby returns 200 for valid boards, 404 or redirect for invalid
        if resp.status_code == 200 and 'jobPostings' in resp.text:
            return True
    except Exception:
        pass
    return None


def main():
    print("=" * 70)
    print("BUILTIN AUSTIN - ATS PROBE VALIDATION")
    print("=" * 70)

    # Step 1: Collect unique company names from listing pages
    print("\n== Step 1: Collect Company Names ==")
    session = requests.Session()
    session.headers.update({
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Accept': 'text/html,application/xhtml+xml',
        'Accept-Language': 'en-US,en;q=0.5',
    })

    companies = {}  # name -> list of job titles
    base = 'https://www.builtinaustin.com/jobs'

    for page in range(1, 6):
        url = base if page == 1 else f'{base}?page={page}'
        print(f"  Page {page}...", end=' ', flush=True)
        try:
            resp = session.get(url, timeout=15)
            resp.raise_for_status()
        except Exception as e:
            print(f"FAILED: {e}")
            break

        soup = BeautifulSoup(resp.text, 'lxml')
        cards = soup.select('[data-id="job-card"]')
        page_companies = set()

        for card in cards:
            co_el = card.select_one('[data-id="company-title"]') or card.select_one('a[href*="/company/"]')
            title_el = card.select_one('[data-id="job-card-title"]') or card.select_one('h2 a') or card.select_one('a[href*="/job/"]')

            if co_el and title_el:
                name = co_el.get_text(strip=True)
                title = title_el.get_text(strip=True)
                if name not in companies:
                    companies[name] = []
                companies[name].append(title)
                page_companies.add(name)

        print(f"{len(page_companies)} companies")
        if page < 5:
            time.sleep(1.5)

    print(f"\nTotal unique companies: {len(companies)}")
    for name, titles in sorted(companies.items()):
        print(f"  {name:35s} ({len(titles)} jobs)")

    # Step 2: Check which are already in our DB
    print(f"\n== Step 2: Check Against Existing Companies ==")
    db = SupabaseClient()
    existing = db.get_active_companies()
    existing_names = {c['name'].lower() for c in existing}
    existing_tokens = {c['ats_token'].lower() for c in existing}
    existing_keys = {(c['ats_provider'], c['ats_token']) for c in existing}

    matched_in_db = []
    not_in_db = []

    for name in sorted(companies.keys()):
        name_lower = name.lower()
        # Check by name or by common slug patterns
        slugs = slugify(name)
        is_tracked = name_lower in existing_names or any(s in existing_tokens for s in slugs)
        if is_tracked:
            matched_in_db.append(name)
        else:
            not_in_db.append(name)

    print(f"Already tracked (by name/slug): {len(matched_in_db)}")
    print(f"NOT in DB:                      {len(not_in_db)}")

    if not_in_db:
        print(f"\nCompanies NOT in our DB:")
        for name in not_in_db:
            print(f"  {name}")

    # Step 3: Probe ATS APIs for untracked companies
    print(f"\n== Step 3: Probe ATS APIs for {len(not_in_db)} Untracked Companies ==")

    found_ats = []

    for name in not_in_db:
        slugs = slugify(name)
        print(f"\n  {name} (trying: {', '.join(slugs[:4])})")

        found = False
        for slug in slugs:
            # Greenhouse
            result = probe_greenhouse(slug)
            if result is not None:
                print(f"    -> GREENHOUSE/{slug}: {result} jobs")
                found_ats.append({
                    'name': name,
                    'provider': 'greenhouse',
                    'token': slug,
                    'jobs': result,
                })
                found = True
                break

            # Lever
            result = probe_lever(slug)
            if result is not None:
                print(f"    -> LEVER/{slug}: {result} jobs")
                found_ats.append({
                    'name': name,
                    'provider': 'lever',
                    'token': slug,
                    'jobs': result,
                })
                found = True
                break

            # Ashby
            result = probe_ashby(slug)
            if result:
                print(f"    -> ASHBY/{slug}: found")
                found_ats.append({
                    'name': name,
                    'provider': 'ashby',
                    'token': slug,
                    'jobs': -1,  # unknown count
                })
                found = True
                break

            time.sleep(0.3)

        if not found:
            print(f"    -> not found on Greenhouse/Lever/Ashby")

    # Step 4: Filter to truly new companies
    print(f"\n== Step 4: Filter to Truly New Companies ==")

    truly_new = []
    for item in found_ats:
        key = (item['provider'], item['token'])
        if key not in existing_keys:
            truly_new.append(item)
        else:
            print(f"  {item['name']} ({item['provider']}/{item['token']}) - already in DB by token")

    print(f"\nTruly new ATS companies: {len(truly_new)}")
    for item in truly_new:
        print(f"  {item['name']:30s} {item['provider']:12s} {item['token']:20s} ({item['jobs']} jobs)")

    # Step 5: For new companies, check for relevant Austin jobs
    print(f"\n== Step 5: Check New Companies for Relevant Jobs ==")

    STRAT_OPS_KW = ['strategy', 'operations', 'bizops', 'biz ops', 'chief of staff',
                    'business operations', 'strategic', 'program manager',
                    'general manager', 'corporate development', 'planning', 'analyst']
    AUSTIN_KW = ['austin', 'texas', 'tx', 'remote']

    for item in truly_new:
        provider = item['provider']
        token = item['token']
        name = item['name']
        print(f"\n  {name} ({provider}/{token}):")

        try:
            jobs = []
            if provider == 'greenhouse':
                resp = requests.get(
                    f'https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true',
                    timeout=10
                )
                if resp.status_code == 200:
                    for j in resp.json().get('jobs', []):
                        loc = j.get('location', {})
                        loc_name = loc.get('name', '') if isinstance(loc, dict) else str(loc)
                        jobs.append((j.get('title', ''), loc_name))

            elif provider == 'lever':
                resp = requests.get(
                    f'https://api.lever.co/v0/postings/{token}?mode=json',
                    timeout=10
                )
                if resp.status_code == 200:
                    for j in resp.json():
                        cats = j.get('categories', {})
                        loc = cats.get('location', '') if isinstance(cats, dict) else ''
                        jobs.append((j.get('text', ''), loc))

            elif provider == 'ashby':
                resp = requests.get(f'https://jobs.ashbyhq.com/{token}', timeout=10,
                                   headers={'User-Agent': 'Mozilla/5.0'})
                if resp.status_code == 200:
                    nd_soup = BeautifulSoup(resp.text, 'lxml')
                    nd = nd_soup.find('script', id='__NEXT_DATA__')
                    if nd and nd.string:
                        data = json.loads(nd.string)
                        for j in data.get('props', {}).get('pageProps', {}).get('jobPostings', []):
                            jobs.append((j.get('title', ''), j.get('location', '')))

            total = len(jobs)
            austin = [(t, l) for t, l in jobs if any(k in (l or '').lower() for k in AUSTIN_KW)]
            relevant = [(t, l) for t, l in jobs if any(k in t.lower() for k in STRAT_OPS_KW)]
            relevant_austin = [(t, l) for t, l in jobs
                               if any(k in t.lower() for k in STRAT_OPS_KW)
                               and any(k in (l or '').lower() for k in AUSTIN_KW)]

            print(f"    Total jobs: {total}, Austin/Remote: {len(austin)}, Relevant: {len(relevant)}")
            if relevant_austin:
                print(f"    RELEVANT AUSTIN ROLES:")
                for t, l in relevant_austin[:5]:
                    print(f"      * {t} ({l})")
            elif relevant:
                print(f"    Relevant (any location):")
                for t, l in relevant[:5]:
                    print(f"      * {t} ({l})")

        except Exception as e:
            print(f"    ERROR: {e}")

        time.sleep(0.5)

    # FINAL SUMMARY
    print(f"\n{'='*70}")
    print("COMBINED RESULTS")
    print(f"{'='*70}")
    print(f"Companies on BuiltIn Austin:  {len(companies)}")
    print(f"Already in our DB:            {len(matched_in_db)}")
    print(f"Not in our DB:                {len(not_in_db)}")
    print(f"Found on Greenhouse/Lever/Ashby: {len(found_ats)}")
    print(f"Truly new (not in DB):        {len(truly_new)}")

    if truly_new:
        print(f"\nNew companies to add:")
        for item in truly_new:
            print(f"  {item['name']:30s} {item['provider']}/{item['token']}")


if __name__ == '__main__':
    main()
