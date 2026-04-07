"""
Job Quality Analysis Script
Queries Supabase to understand the quality of jobs being inserted by discovery sprints.
"""

import os
import sys
from datetime import datetime, timezone, timedelta
from collections import defaultdict

# Add project root to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), '..', '.env'))

from supabase import create_client

SUPABASE_URL = os.environ['SUPABASE_URL']
SUPABASE_SERVICE_KEY = os.environ['SUPABASE_SERVICE_KEY']

db = create_client(SUPABASE_URL, SUPABASE_SERVICE_KEY)

# Date range: last 30 days
now = datetime.now(timezone.utc)
thirty_days_ago = (now - timedelta(days=30)).isoformat()

def paginated_select(table, columns, filters=None, gte_col=None, gte_val=None, order_col='created_at'):
    """Fetch all rows using pagination (Supabase default limit is 1000)."""
    all_rows = []
    page_size = 1000
    offset = 0
    while True:
        q = db.table(table).select(columns).order(order_col, desc=False)
        if gte_col and gte_val:
            q = q.gte(gte_col, gte_val)
        if filters:
            for col, val in filters:
                q = q.eq(col, val)
        result = q.range(offset, offset + page_size - 1).execute()
        rows = result.data
        all_rows.extend(rows)
        if len(rows) < page_size:
            break
        offset += page_size
    return all_rows


def section(title):
    print(f"\n{'='*70}")
    print(f"  {title}")
    print(f"{'='*70}")


# ============================================================
# 1. Jobs inserted in last 30 days, grouped by source and week
# ============================================================
section("1. Jobs Inserted (Last 30 Days) — by Source & Week")

jobs_recent = paginated_select(
    'jobs',
    'id,source,created_at,is_hidden,duplicate_of,passes_title_filter,resume_fit_score,is_applied,jd_requirements,location_bucket',
    gte_col='created_at',
    gte_val=thirty_days_ago
)

print(f"\nTotal jobs inserted in last 30 days: {len(jobs_recent)}")

# Group by source and ISO week
source_week = defaultdict(lambda: defaultdict(int))
source_totals = defaultdict(int)
for job in jobs_recent:
    src = job.get('source', 'unknown')
    created = job['created_at']
    # Parse date and get ISO week
    try:
        dt = datetime.fromisoformat(created.replace('Z', '+00:00'))
        week_key = f"{dt.isocalendar()[0]}-W{dt.isocalendar()[1]:02d}"
    except Exception:
        week_key = 'unknown'
    source_week[src][week_key] += 1
    source_totals[src] += 1

# Get all weeks sorted
all_weeks = sorted(set(w for weeks in source_week.values() for w in weeks))

# Print table
sources_sorted = sorted(source_totals.keys(), key=lambda s: -source_totals[s])
header = f"{'Source':<20}" + "".join(f"{w:>10}" for w in all_weeks) + f"{'Total':>10}"
print(f"\n{header}")
print("-" * len(header))
for src in sources_sorted:
    row = f"{src:<20}"
    for w in all_weeks:
        row += f"{source_week[src].get(w, 0):>10}"
    row += f"{source_totals[src]:>10}"
    print(row)

# Totals row
row = f"{'TOTAL':<20}"
for w in all_weeks:
    row += f"{sum(source_week[s].get(w, 0) for s in sources_sorted):>10}"
row += f"{sum(source_totals.values()):>10}"
print("-" * len(header))
print(row)


# ============================================================
# 2. Jobs that passed title filtering (not hidden, not duplicates)
# ============================================================
section("2. Jobs Passing Filters (not hidden, not duplicates)")

total = len(jobs_recent)
not_hidden = [j for j in jobs_recent if not j.get('is_hidden')]
not_dup = [j for j in jobs_recent if j.get('duplicate_of') is None]
active = [j for j in jobs_recent if not j.get('is_hidden') and j.get('duplicate_of') is None]
passes_title = [j for j in jobs_recent if j.get('passes_title_filter') is True]
has_location = [j for j in jobs_recent if j.get('location_bucket') is not None]

print(f"\nTotal inserted:              {total}")
print(f"Not hidden:                  {len(not_hidden)} ({len(not_hidden)/max(total,1)*100:.1f}%)")
print(f"Not duplicate:               {len(not_dup)} ({len(not_dup)/max(total,1)*100:.1f}%)")
print(f"Active (not hidden+not dup): {len(active)} ({len(active)/max(total,1)*100:.1f}%)")
print(f"Passes title filter:         {len(passes_title)} ({len(passes_title)/max(total,1)*100:.1f}%)")
print(f"Has location_bucket:         {len(has_location)} ({len(has_location)/max(total,1)*100:.1f}%)")

# Breakdown by source for active jobs
print(f"\nActive jobs by source:")
active_by_source = defaultdict(int)
for j in active:
    active_by_source[j.get('source', 'unknown')] += 1
for src in sorted(active_by_source.keys(), key=lambda s: -active_by_source[s]):
    pct = active_by_source[src] / source_totals.get(src, 1) * 100
    print(f"  {src:<20} {active_by_source[src]:>5}  ({pct:.0f}% of source total)")


# ============================================================
# 3. Distribution of resume_fit_scores
# ============================================================
section("3. Resume Fit Score Distribution (Last 30 Days)")

scored = [j for j in jobs_recent if j.get('resume_fit_score') is not None]
unscored = [j for j in jobs_recent if j.get('resume_fit_score') is None]

print(f"\nScored:   {len(scored)} ({len(scored)/max(total,1)*100:.1f}%)")
print(f"Unscored: {len(unscored)} ({len(unscored)/max(total,1)*100:.1f}%)")

if scored:
    score_dist = defaultdict(int)
    for j in scored:
        score_dist[j['resume_fit_score']] += 1
    print(f"\nScore  Count    %")
    print("-" * 30)
    for score in sorted(score_dist.keys()):
        pct = score_dist[score] / len(scored) * 100
        bar = '#' * int(pct / 2)
        print(f"  {score:>3}   {score_dist[score]:>5}  {pct:>5.1f}%  {bar}")


# ============================================================
# 4. Jobs with JD requirements / requirement_matches
# ============================================================
section("4. JD Grading Status (Last 30 Days)")

has_jd_reqs = [j for j in jobs_recent if j.get('jd_requirements') is not None]
print(f"\nJobs with jd_requirements (JSONB): {len(has_jd_reqs)} ({len(has_jd_reqs)/max(total,1)*100:.1f}%)")

# Now check requirement_matches table
# Get all job IDs from last 30 days
recent_ids = [j['id'] for j in jobs_recent]

# Fetch requirement_matches for recent jobs (paginated)
all_rm = []
batch_size = 50  # supabase .in_() has limits
for i in range(0, len(recent_ids), batch_size):
    batch = recent_ids[i:i+batch_size]
    result = db.table('requirement_matches').select(
        'job_id,model,strong_match_count,match_count,partial_count,gap_count,industry_fit'
    ).in_('job_id', batch).execute()
    all_rm.extend(result.data)

print(f"Jobs with requirement_matches rows: {len(set(rm['job_id'] for rm in all_rm))}")

# By model
models = defaultdict(int)
for rm in all_rm:
    models[rm.get('model', 'unknown')] += 1
if models:
    print(f"\nBy model:")
    for m, cnt in sorted(models.items(), key=lambda x: -x[1]):
        print(f"  {m:<25} {cnt:>5} rows")


# ============================================================
# 5. Coverage distribution for JD-graded jobs
# ============================================================
section("5. Coverage Distribution (JD-Graded Jobs, Last 30 Days)")

INDUSTRY_ADJ = {'strong': 5, 'moderate': 0, 'weak': -20}

coverages = []
for rm in all_rm:
    strong = rm.get('strong_match_count', 0) or 0
    match = rm.get('match_count', 0) or 0
    partial = rm.get('partial_count', 0) or 0
    gap = rm.get('gap_count', 0) or 0
    total_reqs = strong + match + partial + gap
    if total_reqs == 0:
        continue
    raw = (strong * 1.0 + match * 0.75 + partial * 0.4) / total_reqs * 100
    adj = INDUSTRY_ADJ.get(rm.get('industry_fit', 'moderate'), 0)
    coverage = max(0, min(100, round(raw + adj)))
    coverages.append({
        'job_id': rm['job_id'],
        'model': rm.get('model', '?'),
        'coverage': coverage,
        'industry_fit': rm.get('industry_fit', '?')
    })

if coverages:
    # Bucket into ranges
    buckets = {'0-29': 0, '30-49': 0, '50-69': 0, '70-84': 0, '85-100': 0}
    for c in coverages:
        cov = c['coverage']
        if cov < 30:
            buckets['0-29'] += 1
        elif cov < 50:
            buckets['30-49'] += 1
        elif cov < 70:
            buckets['50-69'] += 1
        elif cov < 85:
            buckets['70-84'] += 1
        else:
            buckets['85-100'] += 1

    avg_cov = sum(c['coverage'] for c in coverages) / len(coverages)
    median_cov = sorted(c['coverage'] for c in coverages)[len(coverages)//2]
    print(f"\nTotal JD-graded entries: {len(coverages)}")
    print(f"Average coverage:       {avg_cov:.1f}%")
    print(f"Median coverage:        {median_cov}%")
    print(f"\nCoverage Range    Count    %")
    print("-" * 40)
    for bucket, cnt in buckets.items():
        pct = cnt / len(coverages) * 100
        bar = '#' * int(pct / 2)
        print(f"  {bucket:<12}  {cnt:>5}  {pct:>5.1f}%  {bar}")

    # Industry fit breakdown
    print(f"\nBy industry_fit:")
    ind_counts = defaultdict(list)
    for c in coverages:
        ind_counts[c['industry_fit']].append(c['coverage'])
    for ind in sorted(ind_counts.keys()):
        vals = ind_counts[ind]
        avg = sum(vals) / len(vals)
        print(f"  {ind:<12}  {len(vals):>5} jobs, avg coverage {avg:.1f}%")
else:
    print("\nNo coverage data computed (no requirement_matches with grade counts).")


# ============================================================
# 6. Recent applied jobs
# ============================================================
section("6. Applied Jobs (Last 30 Days)")

applied_jobs = [j for j in jobs_recent if j.get('is_applied')]
print(f"\nJobs marked is_applied in last 30 days: {len(applied_jobs)}")

# Also check applications table
apps = paginated_select(
    'applications',
    'id,job_id,company_name,role_title,stage,created_at',
    gte_col='created_at',
    gte_val=thirty_days_ago,
    order_col='created_at'
)
print(f"Application records in last 30 days:   {len(apps)}")
if apps:
    stage_counts = defaultdict(int)
    for a in apps:
        stage_counts[a.get('stage', 'unknown')] += 1
    print(f"\nBy stage:")
    for stage in sorted(stage_counts.keys(), key=lambda s: -stage_counts[s]):
        print(f"  {stage:<20} {stage_counts[stage]:>5}")


# ============================================================
# 7. Top sources producing jobs with coverage >= 70
# ============================================================
section("7. Top Sources for High-Coverage Jobs (coverage >= 70%)")

high_cov_job_ids = set(c['job_id'] for c in coverages if c['coverage'] >= 70)
job_source_lookup = {j['id']: j.get('source', 'unknown') for j in jobs_recent}

source_high_cov = defaultdict(int)
for jid in high_cov_job_ids:
    src = job_source_lookup.get(jid, 'unknown')
    source_high_cov[src] += 1

if source_high_cov:
    print(f"\nTotal high-coverage jobs (>=70%): {len(high_cov_job_ids)}")
    print(f"\n{'Source':<20} {'High-Cov Jobs':>15} {'% of Source Total':>18}")
    print("-" * 55)
    for src in sorted(source_high_cov.keys(), key=lambda s: -source_high_cov[s]):
        total_src = source_totals.get(src, 0)
        pct = source_high_cov[src] / max(total_src, 1) * 100
        print(f"  {src:<18} {source_high_cov[src]:>13} {pct:>16.1f}%")
else:
    # Try looking beyond just recent jobs - check all requirement_matches with coverage >= 70
    print("\nNo high-coverage jobs found among last-30-day inserts.")
    print("Checking all-time requirement_matches...")

    all_rm_global = paginated_select(
        'requirement_matches',
        'job_id,model,strong_match_count,match_count,partial_count,gap_count,industry_fit',
        order_col='job_id'
    )

    high_cov_global = []
    for rm in all_rm_global:
        strong = rm.get('strong_match_count', 0) or 0
        match = rm.get('match_count', 0) or 0
        partial = rm.get('partial_count', 0) or 0
        gap = rm.get('gap_count', 0) or 0
        total_reqs = strong + match + partial + gap
        if total_reqs == 0:
            continue
        raw = (strong * 1.0 + match * 0.75 + partial * 0.4) / total_reqs * 100
        adj = INDUSTRY_ADJ.get(rm.get('industry_fit', 'moderate'), 0)
        coverage = max(0, min(100, round(raw + adj)))
        if coverage >= 70:
            high_cov_global.append(rm['job_id'])

    if high_cov_global:
        # Look up sources for these jobs
        high_cov_unique = list(set(high_cov_global))
        src_lookup = {}
        for i in range(0, len(high_cov_unique), batch_size):
            batch = high_cov_unique[i:i+batch_size]
            result = db.table('jobs').select('id,source').in_('id', batch).execute()
            for j in result.data:
                src_lookup[j['id']] = j.get('source', 'unknown')

        source_hc = defaultdict(int)
        for jid in high_cov_unique:
            source_hc[src_lookup.get(jid, 'unknown')] += 1

        print(f"\nAll-time high-coverage jobs (>=70%): {len(high_cov_unique)}")
        print(f"\n{'Source':<20} {'High-Cov Jobs':>15}")
        print("-" * 40)
        for src in sorted(source_hc.keys(), key=lambda s: -source_hc[s]):
            print(f"  {src:<18} {source_hc[src]:>13}")


# ============================================================
# Summary
# ============================================================
section("SUMMARY")

print(f"""
Reporting period: Last 30 days (since {thirty_days_ago[:10]})
Total jobs inserted:        {len(jobs_recent)}
Active (not hidden/dup):    {len(active)} ({len(active)/max(len(jobs_recent),1)*100:.1f}%)
Passes title filter:        {len(passes_title)} ({len(passes_title)/max(len(jobs_recent),1)*100:.1f}%)
Resume-scored:              {len(scored)} ({len(scored)/max(len(jobs_recent),1)*100:.1f}%)
Has JD requirements:        {len(has_jd_reqs)} ({len(has_jd_reqs)/max(len(jobs_recent),1)*100:.1f}%)
JD-graded (req matches):    {len(set(rm['job_id'] for rm in all_rm))}
Applied (is_applied):       {len(applied_jobs)}
Application records:        {len(apps)}
High-coverage (>=70%):      {len(high_cov_job_ids)} of {len(coverages)} graded
""")

print("Analysis complete.")
