"""Second-pass ATS probing with smarter slug generation for remaining companies."""
import requests
import os
import json
import re
import time
from dotenv import main as dotenv_main

dotenv_main.load_dotenv('.env')

SUPABASE_URL = os.environ['SUPABASE_URL']
SUPABASE_KEY = os.environ['SUPABASE_SERVICE_KEY']
SB_HEADERS = {'apikey': SUPABASE_KEY, 'Authorization': f'Bearer {SUPABASE_KEY}'}

GREENHOUSE_API = "https://boards-api.greenhouse.io/v1/boards/{}/jobs"
LEVER_API = "https://api.lever.co/v0/postings/{}"
ASHBY_API = "https://jobs.ashbyhq.com/api/non-user-graphql"


def probe_gh(slug):
    try:
        r = requests.get(GREENHOUSE_API.format(slug), timeout=5)
        if r.status_code == 200:
            data = r.json()
            jobs = data.get('jobs', [])
            if jobs:
                return {'provider': 'greenhouse', 'slug': slug, 'job_count': len(jobs)}
    except Exception:
        pass
    return None


def probe_lv(slug):
    try:
        r = requests.get(LEVER_API.format(slug), timeout=5)
        if r.status_code == 200:
            data = r.json()
            if isinstance(data, list) and data:
                return {'provider': 'lever', 'slug': slug, 'job_count': len(data)}
    except Exception:
        pass
    return None


def probe_ab(slug):
    try:
        r = requests.post(ASHBY_API, timeout=5, json={
            'operationName': 'ApiJobBoardWithTeams',
            'variables': {'organizationHostedJobsPageName': slug},
            'query': 'query ApiJobBoardWithTeams($organizationHostedJobsPageName: String!) { jobBoard: jobBoardWithTeams(organizationHostedJobsPageName: $organizationHostedJobsPageName) { teams { jobs { id } } } }'
        })
        if r.status_code == 200:
            data = r.json()
            jb = data.get('data', {}).get('jobBoard')
            if jb and jb.get('teams'):
                total = sum(len(t.get('jobs', [])) for t in jb['teams'])
                if total > 0:
                    return {'provider': 'ashby', 'slug': slug, 'job_count': total}
    except Exception:
        pass
    return None


def get_wf_slug(url):
    m = re.search(r'wellfound\.com/company/([^/]+)', url)
    return m.group(1) if m else None


def generate_extended_slugs(name, wf_slug):
    """Generate more slug candidates than pass 1."""
    slugs = set()
    if wf_slug:
        slugs.add(wf_slug)
        clean = re.sub(r'-\d+$', '', wf_slug)
        slugs.add(clean)
        slugs.add(clean.replace('-', ''))

    # Name-based
    name_lower = name.lower().strip()
    name_clean = re.sub(r'\s*\(.*?\)\s*', '', name_lower)
    name_clean = re.sub(r'[,.]', '', name_clean)
    name_clean = re.sub(r'\s+(inc|llc|ltd|corp|co|company)\s*$', '', name_clean).strip()

    name_dash = re.sub(r'[^a-z0-9]+', '-', name_clean).strip('-')
    name_nospace = re.sub(r'[^a-z0-9]', '', name_clean)
    slugs.add(name_dash)
    slugs.add(name_nospace)

    # Additional variations
    # Remove "technologies", "ai", "labs", "health", etc. from end
    for suffix in ['technologies', 'technology', 'ai', 'labs', 'health', 'inc', 'io', 'hq', 'app']:
        short = re.sub(rf'-?{suffix}$', '', name_dash).strip('-')
        if short and len(short) > 2:
            slugs.add(short)
            slugs.add(short.replace('-', ''))

    # Prefix variations: "join", "get", "use", "try", "with", "go"
    for prefix in ['join', 'get', 'use', 'try', 'with', 'go']:
        base = name_nospace
        if len(base) > 3:
            slugs.add(prefix + base)

    # First word only (for multi-word companies)
    words = name_dash.split('-')
    if len(words) > 1 and len(words[0]) > 3:
        slugs.add(words[0])

    slugs.discard('')
    return list(slugs)


def get_remaining_companies():
    all_jobs = []
    offset = 0
    while True:
        r = requests.get(f'{SUPABASE_URL}/rest/v1/jobs', headers=SB_HEADERS, params={
            'select': 'company_name,canonical_url,id',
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
    return by_company


def create_and_link(company_name, provider, slug, job_ids):
    headers = {**SB_HEADERS, 'Content-Type': 'application/json', 'Prefer': 'return=representation'}

    # Check existing
    check = requests.get(f'{SUPABASE_URL}/rest/v1/companies', headers=SB_HEADERS, params={
        'select': 'id,name',
        'ats_provider': f'eq.{provider}',
        'ats_token': f'eq.{slug}',
        'limit': 1
    })
    existing = check.json()

    if existing:
        company_id = existing[0]['id']
    else:
        create_resp = requests.post(f'{SUPABASE_URL}/rest/v1/companies', headers=headers, json={
            'name': company_name,
            'ats_provider': provider,
            'ats_token': slug,
            'is_active': True
        })
        if create_resp.status_code in (200, 201):
            company_id = create_resp.json()[0]['id']
        else:
            print(f"  ERROR creating {company_name}: {create_resp.status_code} {create_resp.text}")
            return False

    # Link jobs
    link_headers = {**SB_HEADERS, 'Content-Type': 'application/json', 'Prefer': 'return=minimal'}
    for i in range(0, len(job_ids), 50):
        batch = job_ids[i:i+50]
        ids_str = ','.join(batch)
        requests.patch(
            f'{SUPABASE_URL}/rest/v1/jobs',
            headers=link_headers,
            params={'id': f'in.({ids_str})'},
            json={'company_id': company_id}
        )
    return True


def main():
    print("Fetching remaining unlinked companies...")
    companies = get_remaining_companies()
    sorted_companies = sorted(companies.items(), key=lambda x: -x[1]['count'])

    print(f"Probing {len(sorted_companies)} companies with extended slug generation...")

    found_count = 0
    total_jobs_linked = 0

    for i, (name, info) in enumerate(sorted_companies):
        wf_slug = get_wf_slug(info['sample_url'])
        slugs = generate_extended_slugs(name, wf_slug)

        result = None
        for slug in slugs:
            # Try all 3 providers for each slug
            result = probe_gh(slug)
            if result:
                break
            result = probe_ab(slug)
            if result:
                break
            result = probe_lv(slug)
            if result:
                break
            time.sleep(0.08)

        if result:
            found_count += 1
            total_jobs_linked += info['count']
            print(f"  [{i+1}] FOUND: {name} -> {result['provider']}/{result['slug']} ({result['job_count']} ATS jobs, {info['count']} WF jobs)")
            create_and_link(name, result['provider'], result['slug'], info['job_ids'])
        else:
            if info['count'] >= 3:
                print(f"  [{i+1}] not found: {name} ({info['count']} jobs, tried {len(slugs)} slugs)")

    print(f"\n=== PASS 2 RESULTS ===")
    print(f"Found: {found_count} companies, linked {total_jobs_linked} jobs")


if __name__ == '__main__':
    main()
