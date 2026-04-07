"""Validate BuiltIn Austin as a company discovery source.

Fetches jobs from BuiltIn Austin, analyzes apply URLs for ATS patterns,
checks against existing companies in Supabase, and tests redirect chains.
"""

import sys
import os
import json
import time
import re
from collections import Counter, defaultdict
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

import requests
from src.utils.token_extractor import extract_token
from src.storage.supabase_client import SupabaseClient


# ── Workday pattern (not in token_extractor.py yet) ──────────────────────
WORKDAY_RE = re.compile(r'([a-zA-Z0-9_-]+)\.myworkdayjobs\.com')

def extract_token_extended(url: str):
    """Try standard extract_token, then check Workday pattern."""
    result = extract_token(url)
    if result:
        return result
    if not url:
        return None
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    m = WORKDAY_RE.match(host)
    if m:
        return {'provider': 'workday', 'token': m.group(1)}
    return None


def fetch_builtin_pages(max_pages=5):
    """Fetch BuiltIn Austin job listings, returning raw HTML per page."""
    session = requests.Session()
    session.headers.update({
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.5',
    })

    all_jobs = []
    base = 'https://www.builtinaustin.com/jobs'

    for page in range(1, max_pages + 1):
        url = base if page == 1 else f'{base}?page={page}'
        print(f"  Fetching page {page}... ", end='', flush=True)

        try:
            resp = session.get(url, timeout=15)
            resp.raise_for_status()
        except Exception as e:
            print(f"FAILED: {e}")
            break

        from bs4 import BeautifulSoup
        soup = BeautifulSoup(resp.text, 'lxml')

        # Try JSON-LD first
        page_jobs = []
        for script in soup.find_all('script', type='application/ld+json'):
            try:
                data = json.loads(script.string)
                items = data if isinstance(data, list) else [data]
                for item in items:
                    if item.get('@type') == 'JobPosting':
                        org = item.get('hiringOrganization', {})
                        company = org.get('name', '') if isinstance(org, dict) else str(org)
                        apply_url = item.get('url', '') or item.get('directApply', '')
                        page_jobs.append({
                            'title': item.get('title', ''),
                            'company': company,
                            'apply_url': apply_url,
                            'source': 'jsonld',
                        })
            except (json.JSONDecodeError, TypeError):
                continue

        # Fallback to HTML
        if not page_jobs:
            cards = soup.select('[data-id="job-card"]')
            if not cards:
                cards = soup.select('.job-card') or soup.select('article[class*="job"]')
            for card in cards:
                title_el = card.select_one('[data-id="job-card-title"]') or card.select_one('a[href*="/job/"]') or card.select_one('h2 a')
                if not title_el:
                    continue
                title = title_el.get_text(strip=True)
                href = title_el.get('href', '')
                if href and not href.startswith('http'):
                    href = f'https://www.builtinaustin.com{href}'
                company_el = card.select_one('[data-id="company-title"]') or card.select_one('a[href*="/company/"]')
                company = company_el.get_text(strip=True) if company_el else ''
                page_jobs.append({
                    'title': title,
                    'company': company,
                    'apply_url': href,
                    'source': 'html',
                })

        print(f"{len(page_jobs)} jobs")
        if not page_jobs:
            print("  No jobs on this page, stopping.")
            break
        all_jobs.extend(page_jobs)

        if page < max_pages:
            time.sleep(1.5)

    return all_jobs, session


def follow_redirect(url, session, timeout=10):
    """Follow redirects and return final URL."""
    try:
        resp = session.head(url, allow_redirects=True, timeout=timeout)
        return resp.url
    except Exception:
        try:
            resp = session.get(url, allow_redirects=True, timeout=timeout, stream=True)
            final = resp.url
            resp.close()
            return final
        except Exception:
            return None


def check_ats_api(provider, token):
    """Hit the ATS API and return job list for a company."""
    try:
        if provider == 'greenhouse':
            resp = requests.get(
                f'https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true',
                timeout=10
            )
            if resp.status_code == 200:
                data = resp.json()
                return data.get('jobs', [])
        elif provider == 'lever':
            resp = requests.get(
                f'https://api.lever.co/v0/postings/{token}?mode=json',
                timeout=10
            )
            if resp.status_code == 200:
                return resp.json()
        elif provider == 'ashby':
            resp = requests.get(
                f'https://jobs.ashbyhq.com/{token}',
                timeout=10,
                headers={'User-Agent': 'Mozilla/5.0'}
            )
            if resp.status_code == 200:
                from bs4 import BeautifulSoup
                soup = BeautifulSoup(resp.text, 'lxml')
                for script in soup.find_all('script'):
                    text = script.string or ''
                    if '__appData' in text or 'jobPostingData' in text:
                        m = re.search(r'window\.__appData\s*=\s*({.*?});', text, re.DOTALL)
                        if not m:
                            m = re.search(r'({.*"jobPostings?".*})', text, re.DOTALL)
                        if m:
                            data = json.loads(m.group(1))
                            postings = data.get('jobBoard', {}).get('jobPostings', [])
                            return postings
                # Try __NEXT_DATA__
                nd = soup.find('script', id='__NEXT_DATA__')
                if nd and nd.string:
                    data = json.loads(nd.string)
                    postings = data.get('props', {}).get('pageProps', {}).get('jobPostings', [])
                    if postings:
                        return postings
                return []
    except Exception as e:
        print(f"    API error for {provider}/{token}: {e}")
    return []


STRATEGY_OPS_KEYWORDS = [
    'strategy', 'operations', 'bizops', 'biz ops', 'chief of staff',
    'business operations', 'strategic', 'program manager', 'project manager',
    'general manager', 'gm,', 'corporate development', 'corp dev',
    'management consultant', 'analyst', 'planning',
]

AUSTIN_KEYWORDS = ['austin', 'texas', 'tx', 'remote']

def is_relevant_title(title):
    t = title.lower()
    return any(kw in t for kw in STRATEGY_OPS_KEYWORDS)

def is_austin_or_remote(location):
    loc = (location or '').lower()
    return any(kw in loc for kw in AUSTIN_KEYWORDS)


def main():
    print("=" * 70)
    print("BUILTIN AUSTIN COMPANY DISCOVERY VALIDATION")
    print("=" * 70)

    # STEP 1
    print("\n-- STEP 1: Fetch BuiltIn Austin Results --")
    jobs, session = fetch_builtin_pages(max_pages=5)
    print(f"\nTotal jobs fetched: {len(jobs)}")

    if not jobs:
        print("\nFATAL: No jobs fetched. BuiltIn may have changed their HTML or is blocking us.")
        print("Cannot proceed with validation.")
        return

    # Show sample
    print("\nSample jobs (first 5):")
    for j in jobs[:5]:
        print(f"  {j['title']} @ {j['company']}")
        print(f"    URL: {j['apply_url'][:80]}")

    # STEP 2
    print("\n\n-- STEP 2: Analyze Apply URLs --")

    ats_jobs = []       # (job, token_info)
    non_ats_jobs = []   # jobs with no ATS match
    provider_counts = Counter()
    url_domains = Counter()

    for job in jobs:
        url = job['apply_url']
        token_info = extract_token_extended(url)

        parsed = urlparse(url)
        domain = parsed.netloc.lower()
        url_domains[domain] += 1

        if token_info:
            ats_jobs.append((job, token_info))
            provider_counts[token_info['provider']] += 1
        else:
            non_ats_jobs.append(job)

    total = len(jobs)
    ats_count = len(ats_jobs)
    non_ats_count = len(non_ats_jobs)

    print(f"\nTotal jobs:          {total}")
    print(f"ATS URL matches:     {ats_count} ({100*ats_count/total:.1f}%)")
    print(f"Non-ATS URLs:        {non_ats_count} ({100*non_ats_count/total:.1f}%)")

    print(f"\nBreakdown by ATS provider:")
    for provider, count in provider_counts.most_common():
        print(f"  {provider:12s}: {count:3d} ({100*count/total:.1f}%)")

    print(f"\nTop URL domains (all jobs):")
    for domain, count in url_domains.most_common(15):
        marker = " <-- ATS" if any(d in domain for d in ['greenhouse', 'lever', 'ashby', 'workday']) else ""
        print(f"  {domain:45s}: {count:3d}{marker}")

    # STEP 3
    print("\n\n-- STEP 3: Check for Net-New Companies --")

    db = SupabaseClient()
    existing_companies = db.get_active_companies()
    existing_keys = {(c['ats_provider'], c['ats_token']) for c in existing_companies}

    print(f"Existing companies in DB: {len(existing_companies)}")

    seen_tokens = {}
    for job, token_info in ats_jobs:
        key = (token_info['provider'], token_info['token'])
        if key not in seen_tokens:
            seen_tokens[key] = job['company']

    already_tracked = {}
    new_companies = {}
    for key, company_name in seen_tokens.items():
        if key in existing_keys:
            already_tracked[key] = company_name
        else:
            new_companies[key] = company_name

    print(f"\nUnique (provider, token) pairs found: {len(seen_tokens)}")
    print(f"Already in DB:     {len(already_tracked)}")
    print(f"NEW (not in DB):   {len(new_companies)}")

    if new_companies:
        print(f"\nNew companies discovered:")
        for (provider, token), name in sorted(new_companies.items()):
            print(f"  {name:35s}  {provider:12s}  {token}")

    if already_tracked:
        print(f"\nAlready tracked companies ({len(already_tracked)}):")
        for (provider, token), name in sorted(already_tracked.items()):
            print(f"  {name:35s}  {provider:12s}  {token}")

    # STEP 4
    print("\n\n-- STEP 4: Check New Companies for Relevant Jobs --")

    if not new_companies:
        print("No new companies to check.")
    else:
        total_jobs_found = 0
        total_austin_or_remote = 0
        total_relevant = 0
        company_details = []

        for (provider, token), name in sorted(new_companies.items()):
            print(f"\n  Checking {name} ({provider}/{token})...", end=' ', flush=True)
            api_jobs = check_ats_api(provider, token)
            print(f"{len(api_jobs)} jobs")
            total_jobs_found += len(api_jobs)

            austin_count = 0
            relevant_count = 0
            relevant_titles = []

            for aj in api_jobs:
                # Normalize location field
                if provider == 'greenhouse':
                    loc = aj.get('location', {}).get('name', '') if isinstance(aj.get('location'), dict) else str(aj.get('location', ''))
                    title = aj.get('title', '')
                elif provider == 'lever':
                    loc = aj.get('categories', {}).get('location', '') if isinstance(aj.get('categories'), dict) else ''
                    title = aj.get('text', '')
                elif provider == 'ashby':
                    loc = aj.get('location', '') or aj.get('locationName', '')
                    title = aj.get('title', '') or aj.get('name', '')
                else:
                    loc = str(aj.get('location', ''))
                    title = aj.get('title', '')

                if is_austin_or_remote(loc):
                    austin_count += 1
                if is_relevant_title(title):
                    relevant_count += 1
                    relevant_titles.append(f"{title} ({loc})")

            total_austin_or_remote += austin_count
            total_relevant += relevant_count

            company_details.append({
                'name': name,
                'provider': provider,
                'token': token,
                'total_jobs': len(api_jobs),
                'austin_or_remote': austin_count,
                'relevant': relevant_count,
                'relevant_titles': relevant_titles,
            })

            time.sleep(0.5)

        print(f"\n  Summary across all {len(new_companies)} new companies:")
        print(f"    Total jobs:          {total_jobs_found}")
        print(f"    Austin/Remote:       {total_austin_or_remote}")
        print(f"    Relevant titles:     {total_relevant}")

        if any(c['relevant'] > 0 for c in company_details):
            print(f"\n  Companies with relevant roles:")
            for c in company_details:
                if c['relevant'] > 0:
                    print(f"    {c['name']} ({c['provider']}/{c['token']}): {c['relevant']} relevant / {c['total_jobs']} total")
                    for t in c['relevant_titles'][:5]:
                        print(f"      - {t}")

    # STEP 5
    print("\n\n-- STEP 5: Follow Redirect Chains on Non-ATS URLs --")

    # Take up to 15 non-ATS URLs (some may be builtin internal)
    # Skip obvious builtinaustin.com internal links
    external_non_ats = [
        j for j in non_ats_jobs
        if 'builtinaustin.com' not in j['apply_url'] and 'builtin.com' not in j['apply_url']
    ]
    builtin_internal = [
        j for j in non_ats_jobs
        if 'builtinaustin.com' in j['apply_url'] or 'builtin.com' in j['apply_url']
    ]

    print(f"Non-ATS URLs total:    {len(non_ats_jobs)}")
    print(f"  BuiltIn internal:    {len(builtin_internal)}")
    print(f"  External non-ATS:    {len(external_non_ats)}")

    # Follow redirects on BuiltIn internal URLs (these are the interesting ones)
    test_urls = builtin_internal[:15]
    redirects_to_ats = 0
    redirect_results = []

    if test_urls:
        print(f"\nFollowing redirects on {len(test_urls)} BuiltIn internal URLs...")
        for job in test_urls:
            url = job['apply_url']
            co = job['company'][:25]
            print(f"  {co:25s} {url[:60]}...", end=' ', flush=True)

            final_url = follow_redirect(url, session)
            if final_url:
                token_info = extract_token_extended(final_url)
                if token_info:
                    redirects_to_ats += 1
                    redirect_results.append((job, final_url, token_info))
                    print(f"-> {token_info['provider']}/{token_info['token']}")
                else:
                    final_domain = urlparse(final_url).netloc
                    print(f"-> {final_domain} (no ATS)")
                    redirect_results.append((job, final_url, None))
            else:
                print("-> FAILED to follow")
                redirect_results.append((job, None, None))
            time.sleep(0.5)

    # Also test a few external non-ATS URLs
    external_test = external_non_ats[:10]
    if external_test:
        print(f"\nFollowing redirects on {len(external_test)} external non-ATS URLs...")
        for job in external_test:
            url = job['apply_url']
            co = job['company'][:25]
            print(f"  {co:25s} {url[:60]}...", end=' ', flush=True)

            final_url = follow_redirect(url, session)
            if final_url:
                token_info = extract_token_extended(final_url)
                if token_info:
                    redirects_to_ats += 1
                    redirect_results.append((job, final_url, token_info))
                    print(f"-> {token_info['provider']}/{token_info['token']}")
                else:
                    final_domain = urlparse(final_url).netloc
                    print(f"-> {final_domain} (no ATS)")
                    redirect_results.append((job, final_url, None))
            else:
                print("-> FAILED to follow")
            time.sleep(0.5)

    tested_total = len(test_urls) + len(external_test)
    print(f"\nRedirect analysis:")
    print(f"  URLs tested:         {tested_total}")
    print(f"  Resolved to ATS:     {redirects_to_ats} ({100*redirects_to_ats/max(tested_total,1):.1f}%)")

    # Check if any redirect-discovered tokens are new
    if redirects_to_ats > 0:
        redirect_new = []
        for job, final_url, token_info in redirect_results:
            if token_info:
                key = (token_info['provider'], token_info['token'])
                if key not in existing_keys and key not in seen_tokens:
                    redirect_new.append((job['company'], token_info))
        if redirect_new:
            print(f"  Additional NEW companies from redirects: {len(redirect_new)}")
            for name, ti in redirect_new:
                print(f"    {name:30s} {ti['provider']}/{ti['token']}")

    # FINAL SUMMARY
    print("\n\n" + "=" * 70)
    print("FINAL SUMMARY")
    print("=" * 70)
    print(f"Jobs fetched:              {total}")
    print(f"Direct ATS URL match:      {ats_count} ({100*ats_count/total:.1f}%)")
    print(f"Unique companies (ATS):    {len(seen_tokens)}")
    print(f"  Already tracked:         {len(already_tracked)}")
    print(f"  NEW companies:           {len(new_companies)}")
    print(f"Additional from redirects: {redirects_to_ats}")
    print(f"\nVerdict: ", end='')
    if len(new_companies) >= 5:
        print(f"VALIDATED - {len(new_companies)} new companies discovered. BuiltIn is a meaningful discovery channel.")
    elif len(new_companies) >= 1:
        print(f"MARGINAL - Only {len(new_companies)} new companies. May be worth it if run regularly.")
    else:
        print(f"NOT VALIDATED - No new companies found. BuiltIn only surfaces companies we already track.")


if __name__ == '__main__':
    main()
