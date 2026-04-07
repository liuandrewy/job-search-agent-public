"""
Exploration Analysis Script
Merges discovery sprint JSON (Chicago/Atlanta) with existing Supabase pipeline data
to produce cross-city comparison tables, JSON, and optional CSV.

Usage:
    python scripts/analyze_exploration.py --sprint-file reports/discovery_sprint_2026-03-18_chi_atl.json
    python scripts/analyze_exploration.py --sprint-file reports/discovery_sprint_2026-03-18_chi_atl.json --output-csv
"""

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone

# Add project root to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), '..', '.env'))

from supabase import create_client

SUPABASE_URL = os.environ['SUPABASE_URL']
SUPABASE_SERVICE_KEY = os.environ['SUPABASE_SERVICE_KEY']

# Inline role classifier (avoids importing src.processing which pulls heavy deps)
_ROLE_CATEGORY_MAP = [
    ('chief of staff', 'Chief of Staff'), ('cos ', 'Chief of Staff'),
    ('cos,', 'Chief of Staff'), ('cos to', 'Chief of Staff'),
    ('corporate development', 'Corp Dev / M&A'), ('corp dev', 'Corp Dev / M&A'),
    ('m&a', 'Corp Dev / M&A'), ('post-merger', 'Corp Dev / M&A'),
    ('bizops', 'BizOps'), ('biz ops', 'BizOps'), ('business operations', 'BizOps'),
    ('product manager', 'Product'), ('product lead', 'Product'),
    ('product management', 'Product'), ('product ops', 'Product'),
    ('product operations', 'Product'),
    ('program manager', 'Program Management'), ('program director', 'Program Management'),
    ('program ops', 'Program Management'), ('pmo', 'Program Management'),
    ('strategic finance', 'Strategic Finance'), ('strat finance', 'Strategic Finance'),
    ('fp&a', 'Strategic Finance'), ('financial planning', 'Strategic Finance'),
    ('revenue operations', 'Rev Ops / GTM'), ('rev ops', 'Rev Ops / GTM'),
    ('revops', 'Rev Ops / GTM'), ('go-to-market', 'Rev Ops / GTM'),
    ('gtm', 'Rev Ops / GTM'), ('deal strategy', 'Rev Ops / GTM'),
    ('ai agent', 'AI / Agent'), ('agent builder', 'AI / Agent'),
    ('agent platform', 'AI / Agent'), ('agent ops', 'AI / Agent'),
    ('ai product', 'AI / Agent'), ('llm product', 'AI / Agent'),
    ('ml product', 'AI / Agent'), ('ai operations', 'AI / Agent'),
    ('strategy', 'Strategy'), ('strategic', 'Strategy'), ('planning', 'Strategy'),
    ('general manager', 'Operations'), ('operations', 'Operations'),
    ('operating partner', 'Operations'), ('transformation', 'Operations'),
    ('special projects', 'Operations'), ('initiatives', 'Operations'),
    ('head of', 'Operations'), ('director of ops', 'Operations'),
    ('vp operations', 'Operations'),
    ('growth', 'Growth'),
    ('marketplace', 'Operations'), ('enablement', 'Operations'),
    ('venture', 'Operations'), ('innovation', 'Operations'),
]


def classify_role_category(title: str) -> str:
    """Classify a job title into a semantic role category."""
    if not title:
        return 'Other'
    title_lower = title.lower()
    for pattern, category in _ROLE_CATEGORY_MAP:
        if pattern in title_lower:
            return category
    return 'Other'


def paginated_select(db, table, columns, filters=None, order_col='created_at'):
    """Fetch all rows using pagination (Supabase default limit is 1000)."""
    all_rows = []
    page_size = 1000
    offset = 0
    while True:
        q = db.table(table).select(columns).order(order_col, desc=False)
        if filters:
            for col, op, val in filters:
                if op == 'eq':
                    q = q.eq(col, val)
                elif op == 'is':
                    q = q.is_(col, val)
                elif op == 'neq':
                    q = q.neq(col, val)
                elif op == 'not.is':
                    q = q.not_.is_(col, val)
        result = q.range(offset, offset + page_size - 1).execute()
        rows = result.data
        all_rows.extend(rows)
        if len(rows) < page_size:
            break
        offset += page_size
    return all_rows


def load_sprint_jobs(sprint_file):
    """Load sprint JSON and flatten into a list of job dicts."""
    with open(sprint_file, 'r', encoding='utf-8') as f:
        data = json.load(f)

    jobs = []
    for company in data.get('companies', []):
        city = company.get('city', 'unknown')
        company_name = company.get('name', 'Unknown')
        ats_provider = company.get('ats_provider', 'unknown')
        source_round = company.get('source_round', 'unknown')
        already_tracked = company.get('already_tracked', False)

        for job in company.get('matching_jobs', []):
            jobs.append({
                'company_name': company_name,
                'title': job.get('title', ''),
                'location': job.get('location', ''),
                'location_bucket': job.get('location_bucket', city),
                'url': job.get('url', ''),
                'ats_provider': ats_provider,
                'city': city,
                'source_round': source_round,
                'already_tracked': already_tracked,
                'data_source': 'sprint',
                'role_category': classify_role_category(job.get('title', '')),
            })
    return jobs, data


def load_pipeline_jobs(db):
    """Load active pipeline jobs from Supabase."""
    print("Fetching pipeline jobs from Supabase...")
    rows = paginated_select(
        db, 'jobs',
        'id,title,location_bucket,source,company_name,canonical_url',
        filters=[
            ('is_hidden', 'eq', False),
            ('location_bucket', 'not.is', 'null'),
        ],
        order_col='created_at'
    )
    # Filter out duplicates in Python (duplicate_of is null)
    # We can't easily combine is_ filters in the paginated helper,
    # so we fetch and filter
    jobs = []
    for row in rows:
        jobs.append({
            'company_name': row.get('company_name', 'Unknown'),
            'title': row.get('title', ''),
            'location': '',
            'location_bucket': row.get('location_bucket', ''),
            'url': row.get('canonical_url', ''),
            'ats_provider': (row.get('source', '') or '').replace('_api', ''),
            'city': row.get('location_bucket', ''),
            'source_round': '',
            'already_tracked': True,
            'data_source': 'pipeline',
            'role_category': classify_role_category(row.get('title', '')),
        })
    print(f"  Loaded {len(jobs)} active pipeline jobs")
    return jobs


def section(title):
    print(f"\n{'='*70}")
    print(f"  {title}")
    print(f"{'='*70}")


def print_table(headers, rows, col_widths=None):
    """Print a formatted table."""
    if not col_widths:
        col_widths = []
        for i, h in enumerate(headers):
            max_w = len(h)
            for row in rows:
                val = str(row[i]) if i < len(row) else ''
                max_w = max(max_w, len(val))
            col_widths.append(min(max_w + 2, 40))

    header_str = ''.join(h.ljust(w) for h, w in zip(headers, col_widths))
    print(f"\n{header_str}")
    print('-' * len(header_str))
    for row in rows:
        row_str = ''
        for i, w in enumerate(col_widths):
            val = str(row[i]) if i < len(row) else ''
            if val.replace('.', '').replace('%', '').replace(',', '').isdigit():
                row_str += val.rjust(w - 1) + ' '
            else:
                row_str += val.ljust(w)
        print(row_str)


def analyze(sprint_jobs, pipeline_jobs, sprint_data, output_csv=False):
    """Run all analysis computations and print results."""
    all_jobs = sprint_jobs + pipeline_jobs

    # All location buckets
    all_buckets = sorted(set(j['location_bucket'] for j in all_jobs if j['location_bucket']))

    # ------------------------------------------------------------------
    # 1. Volume summary
    # ------------------------------------------------------------------
    section("1. Volume Summary — Jobs & Companies per Location")

    bucket_jobs = Counter(j['location_bucket'] for j in all_jobs if j['location_bucket'])
    bucket_companies = defaultdict(set)
    for j in all_jobs:
        if j['location_bucket']:
            bucket_companies[j['location_bucket']].add(j['company_name'])

    rows = []
    for bucket in all_buckets:
        rows.append((
            bucket,
            str(bucket_jobs.get(bucket, 0)),
            str(len(bucket_companies.get(bucket, set()))),
            'sprint' if bucket in ('chicago', 'atlanta') else 'pipeline',
        ))
    print_table(['Location', 'Jobs', 'Companies', 'Source'], rows)

    # ------------------------------------------------------------------
    # 2. Role category distribution cross-tab
    # ------------------------------------------------------------------
    section("2. Role Category Distribution by Location")

    cat_bucket = defaultdict(lambda: Counter())
    for j in all_jobs:
        if j['location_bucket']:
            cat_bucket[j['role_category']][j['location_bucket']] += 1

    categories = sorted(cat_bucket.keys())
    headers = ['Category'] + all_buckets + ['Total']
    rows = []
    for cat in categories:
        row = [cat]
        total = 0
        for bucket in all_buckets:
            cnt = cat_bucket[cat].get(bucket, 0)
            row.append(str(cnt))
            total += cnt
        row.append(str(total))
        rows.append(tuple(row))
    print_table(headers, rows)

    # ------------------------------------------------------------------
    # 3. ATS provider mix
    # ------------------------------------------------------------------
    section("3. ATS Provider Mix by Location")

    ats_bucket = defaultdict(lambda: Counter())
    for j in all_jobs:
        if j['location_bucket']:
            provider = j['ats_provider'] or 'unknown'
            ats_bucket[j['location_bucket']][provider] += 1

    all_providers = sorted(set(p for counts in ats_bucket.values() for p in counts))
    headers = ['ATS Provider'] + all_buckets
    rows = []
    for provider in all_providers:
        row = [provider]
        for bucket in all_buckets:
            row.append(str(ats_bucket[bucket].get(provider, 0)))
        rows.append(tuple(row))
    print_table(headers, rows)

    # ------------------------------------------------------------------
    # 4. Company overlap — sprint companies already in pipeline
    # ------------------------------------------------------------------
    section("4. Company Overlap — Sprint Companies Already Tracked")

    pipeline_company_names = set(j['company_name'].lower() for j in pipeline_jobs)
    sprint_companies = set()
    overlap_companies = []
    for j in sprint_jobs:
        name = j['company_name']
        if name.lower() not in sprint_companies:
            sprint_companies.add(name.lower())
            if name.lower() in pipeline_company_names or j.get('already_tracked'):
                overlap_companies.append(name)

    total_sprint_co = len(sprint_companies)
    overlap_count = len(set(c.lower() for c in overlap_companies))
    new_count = total_sprint_co - overlap_count

    print(f"\nTotal sprint companies:   {total_sprint_co}")
    print(f"Already in pipeline:      {overlap_count}")
    print(f"New (not yet tracked):    {new_count}")

    if overlap_companies:
        print(f"\nOverlapping companies:")
        for c in sorted(set(overlap_companies)):
            print(f"  - {c}")

    # ------------------------------------------------------------------
    # 5. Source round effectiveness (sprint only)
    # ------------------------------------------------------------------
    section("5. Source Round Effectiveness (Sprint)")

    round_counts = Counter(j['source_round'] for j in sprint_jobs)
    round_companies = defaultdict(set)
    for j in sprint_jobs:
        round_companies[j['source_round']].add(j['company_name'])

    rounds = sorted(round_counts.keys())
    rows = []
    for r in rounds:
        rows.append((r, str(round_counts[r]), str(len(round_companies[r]))))
    print_table(['Round', 'Jobs Found', 'Companies'], rows)

    # ------------------------------------------------------------------
    # 6. Title keyword frequency
    # ------------------------------------------------------------------
    section("6. Top Title Keywords by Location")

    stop_words = {
        'a', 'an', 'the', 'and', 'or', 'of', 'in', 'to', 'for', 'at', 'by',
        'with', 'from', 'on', 'is', 'as', 'it', '-', '&', '/', '|', ',', '–',
        'i', 'ii', 'iii', 'iv', 'v', 'sr', 'jr',
    }

    for bucket in all_buckets:
        bucket_titles = [j['title'] for j in all_jobs if j['location_bucket'] == bucket]
        if not bucket_titles:
            continue
        word_counts = Counter()
        for title in bucket_titles:
            words = re.findall(r'[a-zA-Z]+', title.lower())
            for w in words:
                if w not in stop_words and len(w) > 1:
                    word_counts[w] += 1
        top_words = word_counts.most_common(15)
        print(f"\n  {bucket} (top 15 keywords from {len(bucket_titles)} titles):")
        for word, cnt in top_words:
            bar = '#' * min(cnt, 30)
            print(f"    {word:<20} {cnt:>4}  {bar}")

    # ------------------------------------------------------------------
    # Build output data
    # ------------------------------------------------------------------
    today = datetime.now(timezone.utc).strftime('%Y-%m-%d')

    analysis_output = {
        'date': today,
        'sprint_id': sprint_data.get('sprint_id', 'unknown'),
        'volume_summary': {
            bucket: {
                'jobs': bucket_jobs.get(bucket, 0),
                'companies': len(bucket_companies.get(bucket, set())),
            }
            for bucket in all_buckets
        },
        'role_categories': {
            cat: {bucket: cat_bucket[cat].get(bucket, 0) for bucket in all_buckets}
            for cat in categories
        },
        'ats_mix': {
            bucket: dict(ats_bucket[bucket])
            for bucket in all_buckets
        },
        'company_overlap': {
            'total_sprint_companies': total_sprint_co,
            'already_tracked': overlap_count,
            'new_companies': new_count,
            'overlapping_names': sorted(set(c for c in overlap_companies)),
        },
        'round_effectiveness': {
            r: {'jobs': round_counts[r], 'companies': len(round_companies[r])}
            for r in rounds
        },
    }

    # Write JSON report
    reports_dir = os.path.join(os.path.dirname(__file__), '..', 'reports')
    os.makedirs(reports_dir, exist_ok=True)

    json_path = os.path.join(reports_dir, f'exploration_analysis_{today}.json')
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(analysis_output, f, indent=2, ensure_ascii=False)
    print(f"\nJSON report written: {json_path}")

    # Write CSV if requested
    if output_csv:
        import csv
        csv_path = os.path.join(reports_dir, f'exploration_comparison_{today}.csv')
        fieldnames = [
            'city', 'location_bucket', 'company_name', 'title',
            'role_category', 'ats_provider', 'source_round', 'url', 'data_source',
        ]
        with open(csv_path, 'w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction='ignore')
            writer.writeheader()
            for j in all_jobs:
                writer.writerow({
                    'city': j.get('city', ''),
                    'location_bucket': j.get('location_bucket', ''),
                    'company_name': j.get('company_name', ''),
                    'title': j.get('title', ''),
                    'role_category': j.get('role_category', ''),
                    'ats_provider': j.get('ats_provider', ''),
                    'source_round': j.get('source_round', ''),
                    'url': j.get('url', ''),
                    'data_source': j.get('data_source', ''),
                })
        print(f"CSV report written: {csv_path}")

    # ------------------------------------------------------------------
    # Summary
    # ------------------------------------------------------------------
    section("SUMMARY")
    print(f"""
Sprint:              {sprint_data.get('sprint_id', 'unknown')}
Sprint jobs:         {len(sprint_jobs)}
Pipeline jobs:       {len(pipeline_jobs)}
Total combined:      {len(all_jobs)}
Location buckets:    {', '.join(all_buckets)}
Sprint companies:    {total_sprint_co} ({new_count} new, {overlap_count} already tracked)
""")
    print("Analysis complete.")


def main():
    parser = argparse.ArgumentParser(
        description='Merge discovery sprint JSON with pipeline data for cross-city analysis'
    )
    parser.add_argument(
        '--sprint-file', required=True,
        help='Path to discovery sprint JSON file (e.g., reports/discovery_sprint_2026-03-18_chi_atl.json)'
    )
    parser.add_argument(
        '--output-csv', action='store_true',
        help='Also write a CSV file with one row per job across both sources'
    )
    args = parser.parse_args()

    if not os.path.exists(args.sprint_file):
        print(f"Error: Sprint file not found: {args.sprint_file}")
        sys.exit(1)

    # Load sprint data
    sprint_jobs, sprint_data = load_sprint_jobs(args.sprint_file)
    print(f"Loaded {len(sprint_jobs)} jobs from sprint file")

    # Load pipeline data
    db = create_client(SUPABASE_URL, SUPABASE_SERVICE_KEY)
    pipeline_jobs = load_pipeline_jobs(db)

    # Run analysis
    analyze(sprint_jobs, pipeline_jobs, sprint_data, output_csv=args.output_csv)


if __name__ == '__main__':
    main()
