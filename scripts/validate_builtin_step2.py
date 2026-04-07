"""Step 2: Check if BuiltIn job detail pages contain external ATS apply links.

The listing page URLs all point to builtinaustin.com. But the actual "Apply"
button on each job detail page may link to an external ATS URL.
"""

import sys
import os
import json
import time
import re
from collections import Counter
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

import requests
from bs4 import BeautifulSoup
from src.utils.token_extractor import extract_token

WORKDAY_RE = re.compile(r'([a-zA-Z0-9_-]+)\.myworkdayjobs\.com')

def extract_token_extended(url):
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


def main():
    session = requests.Session()
    session.headers.update({
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.5',
    })

    # First, get a sample of job listing URLs
    print("Fetching BuiltIn Austin jobs page...")
    base = 'https://www.builtinaustin.com/jobs'
    all_detail_urls = []

    for page in range(1, 4):
        url = base if page == 1 else f'{base}?page={page}'
        resp = session.get(url, timeout=15)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, 'lxml')

        # Get all job links
        links = soup.select('a[href*="/job/"]')
        for link in links:
            href = link.get('href', '')
            if href and '/job/' in href:
                if not href.startswith('http'):
                    href = f'https://www.builtinaustin.com{href}'
                title = link.get_text(strip=True)
                if title and href not in [u for u, _, _ in all_detail_urls]:
                    # Get company name from nearby elements
                    parent = link.find_parent('[data-id="job-card"]') or link.find_parent('div')
                    company = ''
                    if parent:
                        co_el = parent.select_one('[data-id="company-title"]') or parent.select_one('a[href*="/company/"]')
                        if co_el:
                            company = co_el.get_text(strip=True)
                    all_detail_urls.append((href, title, company))

        if page < 3:
            time.sleep(1.5)

    # Deduplicate
    seen = set()
    unique_urls = []
    for url, title, company in all_detail_urls:
        if url not in seen:
            seen.add(url)
            unique_urls.append((url, title, company))

    print(f"Found {len(unique_urls)} unique job detail URLs\n")

    # Now visit each job detail page and look for apply links
    print("Visiting job detail pages to find external apply links...")
    print("=" * 70)

    ats_found = []
    non_ats_external = []
    no_external = []
    all_external_domains = Counter()
    provider_counts = Counter()

    # Sample 30 pages (or all if fewer)
    sample = unique_urls[:30]

    for i, (detail_url, title, company) in enumerate(sample, 1):
        co = company[:20] if company else '???'
        print(f"  [{i:2d}/{len(sample)}] {co:20s} | {title[:40]:40s} ", end='', flush=True)

        try:
            resp = session.get(detail_url, timeout=15)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, 'lxml')

            # Look for apply buttons/links
            # Common patterns: "Apply", "Apply Now", data-id="apply-button"
            external_urls = set()

            # 1. Look for explicit apply buttons
            apply_links = soup.select('a[data-id*="apply"]') or \
                          soup.select('a[class*="apply"]') or \
                          soup.select('a[href*="apply"]')
            for a in apply_links:
                href = a.get('href', '')
                if href and href.startswith('http') and 'builtinaustin.com' not in href and 'builtin.com' not in href:
                    external_urls.add(href)

            # 2. Look for any links with "Apply" text
            for a in soup.find_all('a', string=re.compile(r'apply', re.I)):
                href = a.get('href', '')
                if href and href.startswith('http') and 'builtinaustin.com' not in href and 'builtin.com' not in href:
                    external_urls.add(href)

            # 3. Look for buttons that contain apply text
            for btn in soup.find_all(['a', 'button']):
                text = btn.get_text(strip=True).lower()
                if 'apply' in text:
                    href = btn.get('href', '')
                    if href and href.startswith('http') and 'builtinaustin.com' not in href and 'builtin.com' not in href:
                        external_urls.add(href)

            # 4. Also look for any links to known ATS domains anywhere on the page
            for a in soup.find_all('a', href=True):
                href = a['href']
                if any(d in href for d in ['greenhouse.io', 'lever.co', 'ashbyhq.com', 'myworkdayjobs.com', 'workday.com']):
                    external_urls.add(href)

            # 5. Check for links in onclick/data attributes or JavaScript
            for script in soup.find_all('script'):
                text = script.string or ''
                # Look for ATS URLs in inline scripts
                for m in re.finditer(r'https?://[^\s"\'<>]+(?:greenhouse|lever|ashby|workday)[^\s"\'<>]+', text):
                    external_urls.add(m.group())

            if external_urls:
                for eu in external_urls:
                    domain = urlparse(eu).netloc.lower()
                    all_external_domains[domain] += 1
                    ti = extract_token_extended(eu)
                    if ti:
                        ats_found.append({
                            'title': title,
                            'company': company,
                            'detail_url': detail_url,
                            'apply_url': eu,
                            'provider': ti['provider'],
                            'token': ti['token'],
                        })
                        provider_counts[ti['provider']] += 1
                        print(f"-> {ti['provider']}/{ti['token']}")
                    else:
                        non_ats_external.append({
                            'title': title,
                            'company': company,
                            'apply_url': eu,
                            'domain': domain,
                        })
                        print(f"-> {domain} (non-ATS)")
            else:
                no_external.append((title, company, detail_url))
                print("-> no external link found")

        except Exception as e:
            print(f"-> ERROR: {e}")

        time.sleep(1.0)

    # Results
    print("\n" + "=" * 70)
    print("RESULTS: Job Detail Page Analysis")
    print("=" * 70)
    print(f"Pages checked:         {len(sample)}")
    print(f"ATS apply links:       {len(ats_found)}")
    print(f"Non-ATS external:      {len(non_ats_external)}")
    print(f"No external link:      {len(no_external)}")

    if provider_counts:
        print(f"\nATS provider breakdown:")
        for p, c in provider_counts.most_common():
            print(f"  {p:12s}: {c}")

    if all_external_domains:
        print(f"\nAll external domains found:")
        for d, c in all_external_domains.most_common(20):
            print(f"  {d:45s}: {c}")

    if ats_found:
        print(f"\nATS companies discovered:")
        seen = set()
        for a in ats_found:
            key = (a['provider'], a['token'])
            if key not in seen:
                seen.add(key)
                print(f"  {a['company']:30s} {a['provider']:12s} {a['token']}")

        # Check which are new vs existing
        from src.storage.supabase_client import SupabaseClient
        db = SupabaseClient()
        existing = db.get_active_companies()
        existing_keys = {(c['ats_provider'], c['ats_token']) for c in existing}

        new = [(p, t) for (p, t) in seen if (p, t) not in existing_keys]
        old = [(p, t) for (p, t) in seen if (p, t) in existing_keys]

        print(f"\n  Already tracked: {len(old)}")
        print(f"  NEW companies:   {len(new)}")
        if new:
            print(f"\n  New companies:")
            for p, t in sorted(new):
                matching = [a for a in ats_found if a['provider'] == p and a['token'] == t]
                name = matching[0]['company'] if matching else '???'
                print(f"    {name:30s} {p:12s} {t}")

    if non_ats_external:
        print(f"\nNon-ATS external links (sample):")
        for item in non_ats_external[:10]:
            print(f"  {item['company']:25s} -> {item['domain']}")


if __name__ == '__main__':
    main()
