"""Export all CRM applications with job/location/scoring data to CSV."""
import os, csv, json
from dotenv import load_dotenv
load_dotenv()
import requests

url = os.environ['SUPABASE_URL']
key = os.environ['SUPABASE_SERVICE_KEY']
headers = {'apikey': key, 'Authorization': f'Bearer {key}'}

# Get all applications
resp = requests.get(f'{url}/rest/v1/applications?select=*&order=created_at.desc&limit=500', headers=headers)
apps = resp.json()

job_ids = list(set(a['job_id'] for a in apps if a.get('job_id')))

# Fetch jobs
jobs_map = {}
for i in range(0, len(job_ids), 30):
    chunk = job_ids[i:i+30]
    ids_str = ','.join(f'"{jid}"' for jid in chunk)
    resp2 = requests.get(
        f'{url}/rest/v1/jobs?select=id,company_name,title,location,location_normalized,location_bucket,is_remote,source,canonical_url,salary_min,salary_max,salary_text,department,team,resume_fit_score,posted_at,first_seen_at&id=in.({ids_str})',
        headers=headers
    )
    data = resp2.json()
    if isinstance(data, list):
        for j in data:
            jobs_map[j['id']] = j

# Requirement matches
rm_map = {}
for i in range(0, len(job_ids), 30):
    chunk = job_ids[i:i+30]
    ids_str = ','.join(f'"{jid}"' for jid in chunk)
    resp3 = requests.get(
        f'{url}/rest/v1/requirement_matches?select=job_id,model,strong_match_count,match_count,partial_count,gap_count,industry_fit,industry_overlap,company_domain,summary&job_id=in.({ids_str})',
        headers=headers
    )
    data = resp3.json()
    if isinstance(data, list):
        for rm in data:
            s = rm.get('strong_match_count', 0) or 0
            m = rm.get('match_count', 0) or 0
            p = rm.get('partial_count', 0) or 0
            g = rm.get('gap_count', 0) or 0
            total = s + m + p + g
            if total > 0:
                raw = (s * 1.0 + m * 0.75 + p * 0.4) / total * 100
                rm['coverage_pct'] = round(raw, 1)
            else:
                rm['coverage_pct'] = ''
            rm_map[rm['job_id']] = rm

# Judge reviews
jr_map = {}
for i in range(0, len(job_ids), 30):
    chunk = job_ids[i:i+30]
    ids_str = ','.join(f'"{jid}"' for jid in chunk)
    resp4 = requests.get(
        f'{url}/rest/v1/judge_reviews?select=job_id,verdict,confidence,adjusted_coverage,one_liner&job_id=in.({ids_str})',
        headers=headers
    )
    data = resp4.json()
    if isinstance(data, list):
        for jr in data:
            jr_map[jr['job_id']] = jr

print(f'Apps: {len(apps)}, Jobs: {len(jobs_map)}, Req matches: {len(rm_map)}, Judge reviews: {len(jr_map)}')

# Write CSV
import sys
outpath = sys.argv[1] if len(sys.argv) > 1 else 'crm_applications_export.csv'
fields = [
    'company_name', 'role_title', 'stage', 'applied_at', 'rejected_at', 'created_at',
    'recruiter_name', 'recruiter_email', 'hiring_manager_name', 'salary_offer',
    'resume_version', 'notes_summary',
    'job_location', 'location_normalized', 'location_bucket', 'location_bucket_split', 'is_remote',
    'job_source', 'job_url', 'salary_min', 'salary_max', 'salary_text',
    'department', 'team', 'posted_at', 'first_seen_at', 'resume_fit_score',
    'jd_coverage_pct', 'jd_model', 'jd_strong', 'jd_match', 'jd_partial', 'jd_gap',
    'industry_fit', 'industry_overlap', 'company_domain', 'jd_summary',
    'judge_verdict', 'judge_confidence', 'judge_adjusted_coverage', 'judge_one_liner',
]

with open(outpath, 'w', newline='', encoding='utf-8') as f:
    w = csv.DictWriter(f, fieldnames=fields)
    w.writeheader()
    for app in apps:
        job = jobs_map.get(app.get('job_id'), {})
        rm = rm_map.get(app.get('job_id'), {})
        jr = jr_map.get(app.get('job_id'), {})

        industry_overlap = rm.get('industry_overlap')
        if isinstance(industry_overlap, list):
            industry_overlap = '; '.join(industry_overlap)
        company_domain = rm.get('company_domain')
        if isinstance(company_domain, list):
            company_domain = '; '.join(company_domain)

        w.writerow({
            'company_name': app['company_name'],
            'role_title': app['role_title'],
            'stage': app['stage'],
            'applied_at': app.get('applied_at') or '',
            'rejected_at': app.get('rejected_at') or '',
            'created_at': app.get('created_at') or '',
            'recruiter_name': app.get('recruiter_name') or '',
            'recruiter_email': app.get('recruiter_email') or '',
            'hiring_manager_name': app.get('hiring_manager_name') or '',
            'salary_offer': app.get('salary_offer') or '',
            'resume_version': app.get('resume_version') or '',
            'notes_summary': app.get('notes_summary') or '',
            'job_location': job.get('location') or '',
            'location_normalized': job.get('location_normalized') or '',
            'location_bucket': job.get('location_bucket') or '',
            'location_bucket_split': job.get('location_bucket') or '',
            'is_remote': job.get('is_remote', ''),
            'job_source': job.get('source') or '',
            'job_url': job.get('canonical_url') or app.get('apply_url') or '',
            'salary_min': job.get('salary_min') or '',
            'salary_max': job.get('salary_max') or '',
            'salary_text': job.get('salary_text') or '',
            'department': job.get('department') or '',
            'team': job.get('team') or '',
            'posted_at': job.get('posted_at') or '',
            'first_seen_at': job.get('first_seen_at') or '',
            'resume_fit_score': job.get('resume_fit_score') or '',
            'jd_coverage_pct': rm.get('coverage_pct', ''),
            'jd_model': rm.get('model') or '',
            'jd_strong': rm.get('strong_match_count') or '',
            'jd_match': rm.get('match_count') or '',
            'jd_partial': rm.get('partial_count') or '',
            'jd_gap': rm.get('gap_count') or '',
            'industry_fit': rm.get('industry_fit') or '',
            'industry_overlap': industry_overlap or '',
            'company_domain': company_domain or '',
            'jd_summary': rm.get('summary') or '',
            'judge_verdict': jr.get('verdict') or '',
            'judge_confidence': jr.get('confidence') or '',
            'judge_adjusted_coverage': jr.get('adjusted_coverage') or '',
            'judge_one_liner': jr.get('one_liner') or '',
        })

print(f'Wrote {len(apps)} rows to {outpath}')

# Sanity check
with open(outpath, 'r', encoding='utf-8') as f:
    reader = csv.DictReader(f)
    rows = list(reader)
    with_rm = sum(1 for r in rows if r['jd_coverage_pct'])
    with_jr = sum(1 for r in rows if r['judge_verdict'])
    with_loc = sum(1 for r in rows if r['location_normalized'])
    print(f'Rows with JD coverage: {with_rm}, judge verdict: {with_jr}, location: {with_loc}')
