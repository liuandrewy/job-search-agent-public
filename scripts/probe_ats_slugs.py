"""
Probe all supported ATS APIs to discover company slugs.

Supports: Greenhouse, Lever, Ashby, Gem, Pinpoint, Recruitee,
SmartRecruiters, Workable, Workday.

Usage:
    python scripts/probe_ats_slugs.py --names-file _builtin_ats_probe_results.json --limit 100
    python scripts/probe_ats_slugs.py --wellfound --limit 100
    python scripts/probe_ats_slugs.py --dry-run
"""
import requests
import os
import json
import re
import time
import sys
from dotenv import main as dotenv_main

dotenv_main.load_dotenv('.env')

SUPABASE_URL = os.environ['SUPABASE_URL']
SUPABASE_KEY = os.environ['SUPABASE_SERVICE_KEY']
SB_HEADERS = {'apikey': SUPABASE_KEY, 'Authorization': f'Bearer {SUPABASE_KEY}'}

# ---------------------------------------------------------------------------
# ATS API endpoints
# ---------------------------------------------------------------------------
GREENHOUSE_API = "https://boards-api.greenhouse.io/v1/boards/{}/jobs"
LEVER_API = "https://api.lever.co/v0/postings/{}"
ASHBY_API = "https://jobs.ashbyhq.com/api/non-user-graphql"
GEM_API = "https://api.gem.com/job_board/v0/{}/job_posts/"
PINPOINT_API = "https://{}.pinpointhq.com/postings.json"
RECRUITEE_API = "https://{}.recruitee.com/api/offers"
SMARTRECRUITERS_API = "https://api.smartrecruiters.com/v1/companies/{}/postings"
WORKABLE_API = "https://apply.workable.com/api/v1/widget/accounts/{}"
# Workday needs special handling (POST + multiple wd numbers + site names)
WORKDAY_TEMPLATE = "https://{company}.wd{n}.myworkdayjobs.com/wday/cxs/{company}/{site}/jobs"

TIMEOUT = 4


# ---------------------------------------------------------------------------
# Slug generation
# ---------------------------------------------------------------------------
def generate_slug_candidates(name, wf_slug=None):
    """Generate possible ATS slugs from company name and optional wellfound slug."""
    slugs = set()
    if wf_slug:
        slugs.add(wf_slug)
        clean = re.sub(r'-\d+$', '', wf_slug)
        slugs.add(clean)
        slugs.add(clean.replace('-', ''))

    name_lower = name.lower().strip()
    name_clean = re.sub(r'\s*\(.*?\)\s*', '', name_lower)
    name_clean = re.sub(r'[,.]', '', name_clean)
    name_clean = re.sub(
        r'\s+(inc|llc|ltd|corp|co|company|technologies|technology|ai|the|group)\s*$',
        '', name_clean
    )
    name_clean = name_clean.strip()

    # slug form: all-lowercase-dashes
    name_dash = re.sub(r'[^a-z0-9]+', '-', name_clean).strip('-')
    slugs.add(name_dash)
    # no dashes
    name_nospace = re.sub(r'[^a-z0-9]', '', name_clean)
    slugs.add(name_nospace)

    slugs.discard('')
    return list(slugs)


# ---------------------------------------------------------------------------
# Individual ATS probers — each returns dict or None
# ---------------------------------------------------------------------------
def probe_greenhouse(slug):
    try:
        r = requests.get(GREENHOUSE_API.format(slug), timeout=TIMEOUT)
        if r.status_code == 200:
            jobs = r.json().get('jobs', [])
            if jobs:
                return {'provider': 'greenhouse', 'slug': slug, 'job_count': len(jobs)}
    except Exception:
        pass
    return None


def probe_lever(slug):
    try:
        r = requests.get(LEVER_API.format(slug), timeout=TIMEOUT)
        if r.status_code == 200:
            data = r.json()
            if isinstance(data, list) and data:
                return {'provider': 'lever', 'slug': slug, 'job_count': len(data)}
    except Exception:
        pass
    return None


def probe_ashby(slug):
    try:
        r = requests.post(ASHBY_API, timeout=TIMEOUT, json={
            "operationName": "ApiJobBoardWithTeams",
            "variables": {"organizationHostedJobsPageName": slug},
            "query": "query ApiJobBoardWithTeams($organizationHostedJobsPageName: String!) "
                     "{ jobBoard: jobBoardWithTeams(organizationHostedJobsPageName: "
                     "$organizationHostedJobsPageName) { teams { jobs { id title } } } }"
        })
        if r.status_code == 200:
            jb = r.json().get('data', {}).get('jobBoard')
            if jb and jb.get('teams'):
                total = sum(len(t.get('jobs', [])) for t in jb['teams'])
                if total > 0:
                    return {'provider': 'ashby', 'slug': slug, 'job_count': total}
    except Exception:
        pass
    return None


def probe_gem(slug):
    try:
        r = requests.get(GEM_API.format(slug), timeout=TIMEOUT)
        if r.status_code == 200:
            data = r.json()
            if isinstance(data, list) and data:
                return {'provider': 'gem', 'slug': slug, 'job_count': len(data)}
    except Exception:
        pass
    return None


def probe_pinpoint(slug):
    try:
        r = requests.get(PINPOINT_API.format(slug), timeout=TIMEOUT)
        if r.status_code == 200:
            data = r.json()
            postings = data.get('data', [])
            if postings:
                return {'provider': 'pinpoint', 'slug': slug, 'job_count': len(postings)}
    except Exception:
        pass
    return None


def probe_recruitee(slug):
    try:
        r = requests.get(RECRUITEE_API.format(slug), timeout=TIMEOUT)
        if r.status_code == 200:
            data = r.json()
            offers = data.get('offers', [])
            if offers:
                return {'provider': 'recruitee', 'slug': slug, 'job_count': len(offers)}
    except Exception:
        pass
    return None


def probe_smartrecruiters(slug):
    try:
        r = requests.get(SMARTRECRUITERS_API.format(slug), timeout=TIMEOUT,
                         params={'limit': 1})
        if r.status_code == 200:
            data = r.json()
            total = data.get('totalFound', 0)
            if total > 0:
                return {'provider': 'smartrecruiters', 'slug': slug, 'job_count': total}
    except Exception:
        pass
    return None


def probe_workable(slug):
    try:
        r = requests.get(WORKABLE_API.format(slug), timeout=TIMEOUT)
        if r.status_code == 200:
            data = r.json()
            jobs = data.get('jobs', [])
            if jobs:
                return {'provider': 'workable', 'slug': slug, 'job_count': len(jobs)}
    except Exception:
        pass
    return None


def probe_workday(slug):
    """Try most common Workday wd numbers and site names."""
    # Most common Workday site patterns (order by frequency)
    sites = ['External', 'careers', 'Jobs', 'ExternalSite',
             f'{slug}_External_Career', 'en-US/External']
    combos = [(n, s) for n in [1, 5, 3] for s in sites]
    for n, site in combos:
        url = WORKDAY_TEMPLATE.format(company=slug, n=n, site=site)
        try:
            r = requests.post(url, timeout=3, json={
                "appliedFacets": {}, "limit": 1, "offset": 0, "searchText": ""
            })
            if r.status_code == 200:
                data = r.json()
                total = data.get('total', 0)
                if total > 0:
                    return {
                        'provider': 'workday', 'slug': slug,
                        'job_count': total,
                        'careers_url': f"https://{slug}.wd{n}.myworkdayjobs.com/{site}"
                    }
        except Exception:
            pass
    return None


def probe_company(name, wf_slug=None):
    """Probe all ATS for a company. Returns match dict or None."""
    slugs = generate_slug_candidates(name, wf_slug)

    for slug in slugs:
        # Fast ATS first (GET, quick 404s)
        for prober in FAST_PROBERS:
            result = prober(slug)
            if result:
                result['company_name'] = name
                return result

    # Workday last — slowest (POST, multiple combos, DNS timeouts)
    for slug in slugs:
        result = probe_workday(slug)
        if result:
            result['company_name'] = name
            return result

    return None


FAST_PROBERS = [
    probe_greenhouse,
    probe_ashby,
    probe_lever,
    probe_gem,
    probe_smartrecruiters,
    probe_workable,
    probe_pinpoint,
    probe_recruitee,
]


# ---------------------------------------------------------------------------
# Wellfound helpers (kept for backward compat)
# ---------------------------------------------------------------------------
def get_unlinked_wellfound_companies():
    """Get wellfound companies without company_id."""
    all_jobs = []
    offset = 0
    while True:
        r = requests.get(f'{SUPABASE_URL}/rest/v1/jobs', headers=SB_HEADERS, params={
            'select': 'company_name,company_id,canonical_url,id',
            'source': 'eq.wellfound',
            'duplicate_of': 'is.null',
            'company_id': 'is.null',
            'limit': 1000,
            'offset': offset
        })
        batch = r.json()
        all_jobs.extend(batch)
        if len(batch) < 1000:
            break
        offset += 1000

    by_company = {}
    for j in all_jobs:
        cn = j['company_name']
        if cn not in by_company:
            by_company[cn] = {'count': 0, 'job_ids': [], 'sample_url': j['canonical_url']}
        by_company[cn]['count'] += 1
        by_company[cn]['job_ids'].append(j['id'])
        by_company[cn]['sample_url'] = j['canonical_url']

    return by_company


def get_wf_slug(url):
    """Extract wellfound company slug from URL."""
    m = re.search(r'wellfound\.com/company/([^/]+)', url)
    return m.group(1) if m else None


def create_and_link(results):
    """Create companies in DB and link wellfound jobs."""
    headers = {**SB_HEADERS, 'Content-Type': 'application/json', 'Prefer': 'return=representation'}

    for r in results:
        check = requests.get(f'{SUPABASE_URL}/rest/v1/companies', headers=SB_HEADERS, params={
            'select': 'id,name',
            'ats_provider': f'eq.{r["provider"]}',
            'ats_token': f'eq.{r["slug"]}',
            'limit': 1
        })
        existing = check.json()

        if existing:
            company_id = existing[0]['id']
            print(f"  {r['company_name']}: already exists as '{existing[0]['name']}' (id={company_id})")
        else:
            create_resp = requests.post(f'{SUPABASE_URL}/rest/v1/companies', headers=headers, json={
                'name': r['company_name'],
                'ats_provider': r['provider'],
                'ats_token': r['slug'],
                'is_active': True
            })
            if create_resp.status_code in (200, 201):
                company_id = create_resp.json()[0]['id']
                print(f"  {r['company_name']}: CREATED ({r['provider']}/{r['slug']}, id={company_id})")
            else:
                print(f"  {r['company_name']}: ERROR creating: {create_resp.status_code} {create_resp.text}")
                continue

        # Link wellfound jobs if present
        job_ids = r.get('job_ids', [])
        if job_ids:
            link_headers = {**SB_HEADERS, 'Content-Type': 'application/json', 'Prefer': 'return=minimal'}
            for i in range(0, len(job_ids), 50):
                batch = job_ids[i:i+50]
                ids_str = ','.join(batch)
                resp = requests.patch(
                    f'{SUPABASE_URL}/rest/v1/jobs',
                    headers=link_headers,
                    params={'id': f'in.({ids_str})'},
                    json={'company_id': company_id}
                )
                if resp.status_code not in (200, 204):
                    print(f"    ERROR linking jobs: {resp.status_code} {resp.text}")
            print(f"    Linked {len(job_ids)} jobs")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    limit = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 100
    dry_run = '--dry-run' in sys.argv
    wellfound_mode = '--wellfound' in sys.argv
    names_file = None
    for i, arg in enumerate(sys.argv):
        if arg == '--names-file' and i + 1 < len(sys.argv):
            names_file = sys.argv[i + 1]

    if names_file:
        # Load not_found names from a previous probe results file
        with open(names_file) as f:
            data = json.load(f)
        company_names = data.get('not_found', [])
        # Handle both formats: list of strings or list of [name, count] tuples
        if company_names and isinstance(company_names[0], list):
            company_names = [c[0] for c in company_names]
        company_names = company_names[:limit]
        print(f"Loaded {len(company_names)} not-found companies from {names_file}")

        results = []
        not_found = []
        for i, name in enumerate(company_names):
            print(f"  [{i+1}/{len(company_names)}] {name}...", end=' ', flush=True)
            match = probe_company(name)
            if match:
                results.append(match)
                print(f"FOUND: {match['provider']}/{match['slug']} ({match['job_count']} jobs)")
            else:
                not_found.append(name)
                print("not found")

    elif wellfound_mode:
        print("Fetching unlinked Wellfound companies...")
        companies = get_unlinked_wellfound_companies()
        print(f"Found {len(companies)} unlinked companies")
        sorted_companies = sorted(companies.items(), key=lambda x: -x[1]['count'])[:limit]
        print(f"Probing top {len(sorted_companies)} companies...")

        results = []
        not_found = []
        for i, (name, info) in enumerate(sorted_companies):
            wf_slug = get_wf_slug(info['sample_url'])
            print(f"  [{i+1}/{len(sorted_companies)}] {name} ({info['count']} jobs)...",
                  end=' ', flush=True)
            match = probe_company(name, wf_slug)
            if match:
                match['wf_job_count'] = info['count']
                match['job_ids'] = info['job_ids']
                results.append(match)
                print(f"FOUND: {match['provider']}/{match['slug']} ({match['job_count']} jobs)")
            else:
                not_found.append((name, info['count']))
                print("not found")
    else:
        print("Usage: --wellfound or --names-file <file>")
        return

    print(f"\n=== RESULTS ===")
    print(f"Found ATS for {len(results)}/{len(results)+len(not_found)} companies:")
    from collections import Counter
    for ats, cnt in Counter(r['provider'] for r in results).most_common():
        print(f"  {ats}: {cnt}")
    print()
    for r in results:
        extra = f" | careers: {r['careers_url']}" if r.get('careers_url') else ''
        print(f"  {r['company_name']:40s} -> {r['provider']}/{r['slug']} ({r['job_count']} jobs){extra}")

    if not dry_run and results:
        print(f"\nCreating companies and linking jobs...")
        create_and_link(results)

    with open('_ats_probe_results.json', 'w') as f:
        json.dump({'found': results, 'not_found': not_found}, f, indent=2)
    print(f"\nResults saved to _ats_probe_results.json")


if __name__ == '__main__':
    main()
