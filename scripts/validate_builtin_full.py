"""Full BuiltIn Austin validation: scrape detail pages, extract ATS links, check DB.

Fixes Workday regex, visits ALL detail pages, checks new companies against ATS APIs.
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
from bs4 import BeautifulSoup
from src.utils.token_extractor import extract_token
from src.storage.supabase_client import SupabaseClient

# Fixed Workday regex: {company}.wd{N}.myworkdayjobs.com
WORKDAY_RE = re.compile(r'https?://([a-zA-Z0-9_-]+)\.wd\d+\.myworkdayjobs\.com')

def extract_token_extended(url):
    """Try standard extract_token, then Workday."""
    result = extract_token(url)
    if result:
        return result
    if not url:
        return None
    m = WORKDAY_RE.search(url)
    if m:
        return {'provider': 'workday', 'token': m.group(1)}
    return None


def get_listing_urls(session, max_pages=5):
    """Get all job detail URLs from listing pages."""
    base = 'https://www.builtinaustin.com/jobs'
    urls = []
    seen = set()

    for page in range(1, max_pages + 1):
        url = base if page == 1 else f'{base}?page={page}'
        print(f"  Listing page {page}...", end=' ', flush=True)
        try:
            resp = session.get(url, timeout=15)
            resp.raise_for_status()
        except Exception as e:
            print(f"FAILED: {e}")
            break

        soup = BeautifulSoup(resp.text, 'lxml')

        # Get job cards with title + company
        cards = soup.select('[data-id="job-card"]')
        count = 0
        for card in cards:
            title_el = card.select_one('[data-id="job-card-title"]') or card.select_one('h2 a') or card.select_one('a[href*="/job/"]')
            if not title_el:
                continue
            title = title_el.get_text(strip=True)
            href = title_el.get('href', '')
            if not href:
                # Check parent a tag
                a = title_el.find_parent('a')
                if a:
                    href = a.get('href', '')
            if not href or '/job/' not in href:
                continue
            if not href.startswith('http'):
                href = f'https://www.builtinaustin.com{href}'

            co_el = card.select_one('[data-id="company-title"]') or card.select_one('a[href*="/company/"]')
            company = co_el.get_text(strip=True) if co_el else ''

            if href not in seen:
                seen.add(href)
                urls.append((href, title, company))
                count += 1

        # Fallback if no cards found: find all /job/ links
        if not cards:
            for a in soup.select('a[href*="/job/"]'):
                href = a.get('href', '')
                title = a.get_text(strip=True)
                if href and title and '/job/' in href:
                    if not href.startswith('http'):
                        href = f'https://www.builtinaustin.com{href}'
                    if href not in seen:
                        seen.add(href)
                        urls.append((href, title, ''))
                        count += 1

        print(f"{count} new jobs")
        if count == 0:
            break
        if page < max_pages:
            time.sleep(1.5)

    return urls


def extract_external_apply_links(soup):
    """Find all external apply links on a BuiltIn job detail page."""
    external_urls = set()

    # 1. Links with "apply" in data-id, class, or href
    for sel in ['a[data-id*="apply"]', 'a[class*="apply"]', 'a[href*="apply"]']:
        for a in soup.select(sel):
            href = a.get('href', '')
            if href and href.startswith('http') and 'builtin' not in href.lower():
                external_urls.add(href)

    # 2. Links with "Apply" in text
    for a in soup.find_all('a'):
        text = a.get_text(strip=True)
        if text and 'apply' in text.lower():
            href = a.get('href', '')
            if href and href.startswith('http') and 'builtin' not in href.lower():
                external_urls.add(href)

    # 3. Any link to known ATS domains
    ats_domains = ['greenhouse.io', 'lever.co', 'ashbyhq.com', 'myworkdayjobs.com', 'workday.com']
    for a in soup.find_all('a', href=True):
        href = a['href']
        if any(d in href for d in ats_domains):
            external_urls.add(href)

    # 4. ATS URLs in inline scripts
    for script in soup.find_all('script'):
        text = script.string or ''
        for pattern in [r'https?://[^\s"\'<>]*greenhouse\.io[^\s"\'<>]*',
                        r'https?://[^\s"\'<>]*lever\.co[^\s"\'<>]*',
                        r'https?://[^\s"\'<>]*ashbyhq\.com[^\s"\'<>]*',
                        r'https?://[^\s"\'<>]*myworkdayjobs\.com[^\s"\'<>]*']:
            for m in re.finditer(pattern, text):
                external_urls.add(m.group())

    return external_urls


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

def is_austin_or_remote(loc):
    return any(kw in (loc or '').lower() for kw in AUSTIN_KEYWORDS)


def check_ats_jobs(provider, token):
    """Fetch jobs from an ATS API. Returns list of (title, location) tuples."""
    jobs = []
    try:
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
            resp = requests.get(
                f'https://jobs.ashbyhq.com/{token}',
                timeout=10,
                headers={'User-Agent': 'Mozilla/5.0'}
            )
            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, 'lxml')
                nd = soup.find('script', id='__NEXT_DATA__')
                if nd and nd.string:
                    data = json.loads(nd.string)
                    for j in data.get('props', {}).get('pageProps', {}).get('jobPostings', []):
                        jobs.append((j.get('title', ''), j.get('location', '')))
    except Exception as e:
        print(f"    API error {provider}/{token}: {e}")

    return jobs


def main():
    print("=" * 70)
    print("BUILTIN AUSTIN - FULL COMPANY DISCOVERY VALIDATION")
    print("=" * 70)

    session = requests.Session()
    session.headers.update({
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.5',
    })

    # STEP 1: Get all job detail URLs
    print("\n== STEP 1: Collect Job Listings ==")
    listing_urls = get_listing_urls(session, max_pages=5)
    print(f"\nTotal unique job URLs: {len(listing_urls)}")

    if not listing_urls:
        print("FATAL: No jobs found. Exiting.")
        return

    # STEP 2: Visit each detail page and extract apply links
    print(f"\n== STEP 2: Visit Detail Pages ({len(listing_urls)} jobs) ==")

    all_ats = []          # (company, title, provider, token)
    all_workday = []      # (company, title, workday_tenant)
    no_external = []      # (company, title)
    other_external = []   # (company, title, domain)
    provider_counts = Counter()
    domain_counts = Counter()

    for i, (detail_url, title, company) in enumerate(listing_urls, 1):
        co = (company or '???')[:22]
        ti = title[:35]
        print(f"  [{i:2d}/{len(listing_urls)}] {co:22s} | {ti:35s} ", end='', flush=True)

        try:
            resp = session.get(detail_url, timeout=15)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, 'lxml')
            ext_urls = extract_external_apply_links(soup)

            if ext_urls:
                found_ats = False
                for eu in ext_urls:
                    ti_info = extract_token_extended(eu)
                    domain = urlparse(eu).netloc.lower()
                    domain_counts[domain] += 1

                    if ti_info and not found_ats:
                        found_ats = True
                        all_ats.append((company, title, ti_info['provider'], ti_info['token']))
                        provider_counts[ti_info['provider']] += 1
                        print(f"-> {ti_info['provider']}/{ti_info['token']}")

                if not found_ats:
                    # Just record the first domain
                    first_domain = urlparse(list(ext_urls)[0]).netloc.lower()
                    other_external.append((company, title, first_domain))
                    print(f"-> {first_domain} (unknown)")
            else:
                no_external.append((company, title))
                print("-> (none)")

        except Exception as e:
            print(f"-> ERROR: {e}")

        time.sleep(1.0)

    # STEP 2 Results
    total = len(listing_urls)
    print(f"\n== STEP 2 Results ==")
    print(f"Total pages checked:   {total}")
    print(f"ATS links found:       {len(all_ats)} ({100*len(all_ats)/total:.0f}%)")
    print(f"Unknown external:      {len(other_external)} ({100*len(other_external)/total:.0f}%)")
    print(f"No external link:      {len(no_external)} ({100*len(no_external)/total:.0f}%)")

    print(f"\nATS provider breakdown:")
    for p, c in provider_counts.most_common():
        print(f"  {p:12s}: {c}")

    print(f"\nAll external domains:")
    for d, c in domain_counts.most_common(20):
        print(f"  {d:45s}: {c}")

    # STEP 3: Dedupe and check against DB
    print(f"\n== STEP 3: Check Against Existing Companies ==")

    db = SupabaseClient()
    existing = db.get_active_companies()
    existing_keys = {(c['ats_provider'], c['ats_token']) for c in existing}
    print(f"Companies in DB: {len(existing)}")

    # Build unique (provider, token) -> company_name mapping
    unique_discovered = {}
    for company, title, provider, token in all_ats:
        key = (provider, token)
        if key not in unique_discovered:
            unique_discovered[key] = company

    already_tracked = {}
    new_companies = {}
    for key, name in unique_discovered.items():
        if key in existing_keys:
            already_tracked[key] = name
        else:
            new_companies[key] = name

    print(f"\nUnique (provider, token) pairs: {len(unique_discovered)}")
    print(f"Already tracked:               {len(already_tracked)}")
    print(f"NEW companies:                 {len(new_companies)}")

    if already_tracked:
        print(f"\nAlready tracked:")
        for (p, t), name in sorted(already_tracked.items()):
            print(f"  {(name or t):30s} {p:12s} {t}")

    if new_companies:
        print(f"\nNEW companies:")
        for (p, t), name in sorted(new_companies.items()):
            print(f"  {(name or t):30s} {p:12s} {t}")

    # STEP 4: Check new companies for relevant jobs
    print(f"\n== STEP 4: Check New Companies for Relevant Jobs ==")

    if not new_companies:
        print("No new companies to check.")
    else:
        results = []
        for (provider, token), name in sorted(new_companies.items()):
            print(f"\n  {name or token} ({provider}/{token})...", end=' ', flush=True)
            api_jobs = check_ats_jobs(provider, token)
            total_jobs = len(api_jobs)
            austin_jobs = [(t, l) for t, l in api_jobs if is_austin_or_remote(l)]
            relevant_jobs = [(t, l) for t, l in api_jobs if is_relevant_title(t)]
            relevant_austin = [(t, l) for t, l in api_jobs if is_relevant_title(t) and is_austin_or_remote(l)]

            print(f"{total_jobs} total, {len(austin_jobs)} Austin/Remote, {len(relevant_jobs)} relevant titles")
            results.append({
                'name': name or token,
                'provider': provider,
                'token': token,
                'total': total_jobs,
                'austin': len(austin_jobs),
                'relevant': len(relevant_jobs),
                'relevant_austin': len(relevant_austin),
                'relevant_titles': relevant_austin[:5],
            })

            if relevant_austin:
                for t, l in relevant_austin[:5]:
                    print(f"    * {t} ({l})")

            time.sleep(0.5)

        print(f"\n  Summary:")
        print(f"  {'Company':30s} {'Provider':10s} {'Total':>6s} {'Austin':>7s} {'Relevant':>9s}")
        print(f"  {'-'*30} {'-'*10} {'-'*6} {'-'*7} {'-'*9}")
        for r in results:
            print(f"  {r['name']:30s} {r['provider']:10s} {r['total']:6d} {r['austin']:7d} {r['relevant']:9d}")

    # Companies with no external link - what are they?
    if no_external:
        print(f"\n== Jobs with NO external apply link ({len(no_external)}) ==")
        for company, title in no_external[:15]:
            print(f"  {(company or '???'):25s} | {title}")

    # FINAL VERDICT
    total_new = len(new_companies)
    total_with_relevant = sum(1 for r in (results if new_companies else []) if r['relevant'] > 0)

    print(f"\n{'='*70}")
    print("FINAL VERDICT")
    print(f"{'='*70}")
    print(f"Jobs checked:                {total}")
    print(f"Had external ATS link:       {len(all_ats)} ({100*len(all_ats)/total:.0f}%)")
    print(f"Unique ATS companies:        {len(unique_discovered)}")
    print(f"Already tracked:             {len(already_tracked)}")
    print(f"NEW companies:               {total_new}")
    if new_companies:
        print(f"New with relevant roles:     {total_with_relevant}")

    if total_new >= 5:
        print(f"\nVERDICT: STRONGLY VALIDATED")
    elif total_new >= 2:
        print(f"\nVERDICT: VALIDATED (moderate yield)")
    elif total_new >= 1:
        print(f"\nVERDICT: MARGINAL (low but non-zero yield)")
    else:
        print(f"\nVERDICT: NOT VALIDATED")


if __name__ == '__main__':
    main()
