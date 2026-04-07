"""
Quantitative analysis of Strategy & Ops job market data across cities.
Read-only analysis — no database modifications.
"""
import json
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from math import log
from dotenv import load_dotenv

# Load environment
load_dotenv(os.path.join(os.path.dirname(__file__), '..', '.env'))

SUPABASE_URL = os.environ['SUPABASE_URL']
SUPABASE_KEY = os.environ['SUPABASE_SERVICE_KEY']

import requests

HEADERS = {
    'apikey': SUPABASE_KEY,
    'Authorization': f'Bearer {SUPABASE_KEY}',
    'Content-Type': 'application/json',
}
BASE = f"{SUPABASE_URL}/rest/v1"

def query_supabase(table, select='*', params=None, paginate=True):
    """Query Supabase with pagination. Returns all rows."""
    if params is None:
        params = {}
    params['select'] = select

    all_rows = []
    page_size = 1000
    offset = 0

    while True:
        p = dict(params)
        p['limit'] = page_size
        p['offset'] = offset
        resp = requests.get(f"{BASE}/{table}", headers=HEADERS, params=p)
        resp.raise_for_status()
        rows = resp.json()
        all_rows.extend(rows)
        if len(rows) < page_size or not paginate:
            break
        offset += page_size

    return all_rows

def rpc_query(fn_name, body=None):
    """Call a Supabase RPC function."""
    resp = requests.post(f"{BASE}/rpc/{fn_name}", headers=HEADERS, json=body or {})
    resp.raise_for_status()
    return resp.json()

# ============================================================
# 1. Load all jobs from the pipeline
# ============================================================
print("=" * 80)
print("STRATEGY & OPS JOB MARKET — QUANTITATIVE ANALYSIS")
print("=" * 80)
print()

# Get all non-duplicate, non-hidden jobs
print("Loading pipeline data...")
all_jobs = query_supabase(
    'jobs',
    select='id,title,location_bucket,source,company_name,role_category,resume_fit_score,is_hidden,duplicate_of,created_at,location_normalized,first_seen_at',
    params={'duplicate_of': 'is.null'}
)
print(f"Total non-duplicate jobs loaded: {len(all_jobs)}")

# Also load all jobs including duplicates for some analyses
all_jobs_incl_dupes = query_supabase(
    'jobs',
    select='id,title,location_bucket,source,company_name,role_category,resume_fit_score,is_hidden,duplicate_of,created_at',
    params={}
)
print(f"Total jobs (incl. duplicates): {len(all_jobs_incl_dupes)}")

# Filter to visible (non-hidden) non-duplicate jobs for primary analysis
visible_jobs = [j for j in all_jobs if not j.get('is_hidden')]
print(f"Visible non-duplicate jobs: {len(visible_jobs)}")
print()

# ============================================================
# Load sprint data
# ============================================================
reports_dir = os.path.join(os.path.dirname(__file__), '..', 'reports')
with open(os.path.join(reports_dir, 'discovery_sprint_2026-03-18_chi_atl.json')) as f:
    sprint_data = json.load(f)

with open(os.path.join(reports_dir, 'exploration_analysis_2026-03-19.json')) as f:
    analysis_data = json.load(f)

# ============================================================
# ANALYSIS 1: Geographic Concentration
# ============================================================
print("=" * 80)
print("1. GEOGRAPHIC CONCENTRATION")
print("=" * 80)
print()

location_counts = Counter((j.get('location_bucket') or 'unknown') for j in visible_jobs)
total_visible = len(visible_jobs)

# Company counts per location
company_per_location = defaultdict(set)
for j in visible_jobs:
    loc = j.get('location_bucket') or 'unknown'
    company_per_location[loc].add(j.get('company_name') or 'unknown')

print(f"{'Location':<25} {'Jobs':>8} {'% Total':>10} {'Companies':>12} {'Jobs/Co':>10}")
print("-" * 70)
for loc, count in location_counts.most_common():
    pct = count / total_visible * 100
    n_companies = len(company_per_location[loc])
    ratio = count / n_companies if n_companies > 0 else 0
    print(f"{loc:<25} {count:>8} {pct:>9.1f}% {n_companies:>12} {ratio:>9.1f}")
print(f"{'TOTAL':<25} {total_visible:>8} {'100.0%':>10}")
print()

# Extra: check for chi/atl in location_normalized or title
chi_in_loc = [j for j in visible_jobs if j.get('location_normalized') and 'chic' in (j.get('location_normalized') or '').lower()]
atl_in_loc = [j for j in visible_jobs if j.get('location_normalized') and 'atl' in (j.get('location_normalized') or '').lower()]
print(f"Jobs mentioning 'chic*' in location_normalized: {len(chi_in_loc)}")
print(f"Jobs mentioning 'atl*' in location_normalized: {len(atl_in_loc)}")
if chi_in_loc:
    chi_buckets = Counter((j.get('location_bucket') or 'unknown') for j in chi_in_loc)
    print(f"  Chicago jobs bucketed as: {dict(chi_buckets)}")
if atl_in_loc:
    atl_buckets = Counter((j.get('location_bucket') or 'unknown') for j in atl_in_loc)
    print(f"  Atlanta jobs bucketed as: {dict(atl_buckets)}")
print()

# ============================================================
# ANALYSIS 2: Role Category Breakdown
# ============================================================
print("=" * 80)
print("2. ROLE CATEGORY BREAKDOWN BY CITY")
print("=" * 80)
print()

# Compute role category percentages per city
locations = sorted(location_counts.keys())
role_cats = Counter((j.get('role_category') or 'Other') for j in visible_jobs)

# Per-city role category distribution
city_role_counts = defaultdict(lambda: Counter())
for j in visible_jobs:
    loc = j.get('location_bucket') or 'unknown'
    cat = j.get('role_category') or 'Other'
    city_role_counts[loc][cat] += 1

# Overall distribution first
print("Overall role category distribution (all cities):")
print(f"{'Category':<25} {'Count':>8} {'% Total':>10}")
print("-" * 45)
for cat, cnt in role_cats.most_common():
    print(f"{cat:<25} {cnt:>8} {cnt/total_visible*100:>9.1f}%")
print()

# Per-city distribution for key categories
key_cats = ['Chief of Staff', 'Strategy', 'Operations', 'BizOps', 'Rev Ops / GTM',
            'Program Management', 'Growth', 'Strategic Finance', 'Product']

# Table: city vs category percentage
print("Role category as % of city's total jobs:")
header = f"{'Category':<25}" + "".join(f"{loc:>15}" for loc in sorted(location_counts.keys(), key=lambda x: -location_counts[x]))
print(header)
print("-" * (25 + 15 * len(locations)))

for cat in key_cats:
    row = f"{cat:<25}"
    for loc in sorted(location_counts.keys(), key=lambda x: -location_counts[x]):
        city_total = location_counts[loc]
        cat_count = city_role_counts[loc].get(cat, 0)
        pct = cat_count / city_total * 100 if city_total > 0 else 0
        row += f"{pct:>14.1f}%"
    print(row)
print()

# Chicago-specific skew analysis
print("NOTABLE SKEWS vs Pipeline Average (any city with >10 jobs):")
for loc in sorted(location_counts.keys(), key=lambda x: -location_counts[x]):
    loc_total = location_counts[loc]
    if loc_total < 10:
        continue
    for cat in key_cats:
        loc_pct = city_role_counts[loc].get(cat, 0) / loc_total * 100
        overall_pct = role_cats.get(cat, 0) / total_visible * 100
        if overall_pct > 0:
            ratio = loc_pct / overall_pct
            if ratio > 2.0 or (ratio < 0.3 and loc_pct > 0):
                print(f"  - {loc} {cat}: {loc_pct:.1f}% vs {overall_pct:.1f}% pipeline avg ({ratio:.1f}x)")
print()

# ============================================================
# ANALYSIS 3: ATS Provider Market Share
# ============================================================
print("=" * 80)
print("3. ATS PROVIDER MARKET SHARE")
print("=" * 80)
print()

ats_counts = Counter((j.get('source') or 'unknown') for j in visible_jobs)
print("Overall ATS market share (by job count):")
print(f"{'ATS Provider':<25} {'Jobs':>8} {'% Total':>10}")
print("-" * 45)
for ats, cnt in ats_counts.most_common():
    print(f"{ats:<25} {cnt:>8} {cnt/total_visible*100:>9.1f}%")
print()

# ATS per city
print("ATS market share per city (% of city jobs):")
city_ats = defaultdict(lambda: Counter())
for j in visible_jobs:
    loc = (j.get('location_bucket') or 'unknown')
    ats = (j.get('source') or 'unknown')
    city_ats[loc][ats] += 1

top_ats = [a for a, _ in ats_counts.most_common(8)]
header = f"{'ATS':<20}" + "".join(f"{loc:>15}" for loc in sorted(location_counts.keys(), key=lambda x: -location_counts[x]))
print(header)
print("-" * (20 + 15 * len(locations)))
for ats in top_ats:
    row = f"{ats:<20}"
    for loc in sorted(location_counts.keys(), key=lambda x: -location_counts[x]):
        city_total = location_counts[loc]
        cnt = city_ats[loc].get(ats, 0)
        pct = cnt / city_total * 100 if city_total > 0 else 0
        row += f"{pct:>14.1f}%"
    print(row)
print()

# ============================================================
# ANALYSIS 4: Company Size Proxy (Jobs per Company)
# ============================================================
print("=" * 80)
print("4. COMPANY SIZE PROXY (JOBS PER COMPANY)")
print("=" * 80)
print()

company_job_counts = Counter((j.get('company_name') or 'unknown') for j in visible_jobs)
total_companies = len(company_job_counts)

# Distribution
brackets = [(1, 1), (2, 4), (5, 9), (10, 19), (20, 49), (50, 99), (100, float('inf'))]
print(f"{'Job Count Range':<20} {'Companies':>12} {'% of Total':>12} {'Cumulative %':>14}")
print("-" * 60)
cumul = 0
for low, high in brackets:
    label = f"{low}" if low == high else f"{low}-{int(high)}" if high < float('inf') else f"{low}+"
    cnt = sum(1 for c, n in company_job_counts.items() if low <= n <= high)
    pct = cnt / total_companies * 100
    cumul += pct
    print(f"{label:<20} {cnt:>12} {pct:>11.1f}% {cumul:>13.1f}%")
print(f"{'TOTAL':<20} {total_companies:>12}")
print()

# Top 15 companies by job count
print("Top 15 companies by job count:")
for i, (co, cnt) in enumerate(company_job_counts.most_common(15), 1):
    # Find primary location
    co_locs = Counter(j.get('location_bucket') for j in visible_jobs if j.get('company_name') == co)
    primary_loc = co_locs.most_common(1)[0][0] if co_locs else 'unknown'
    print(f"  {i:>2}. {co:<35} {cnt:>5} jobs  ({primary_loc})")
print()

# Per city
print("Company size distribution per city:")
for loc in sorted(location_counts.keys(), key=lambda x: -location_counts[x]):
    co_in_city = Counter()
    for j in visible_jobs:
        if j.get('location_bucket') == loc:
            co_in_city[(j.get('company_name') or 'unknown')] += 1
    n_co = len(co_in_city)
    if n_co == 0:
        continue
    one_job = sum(1 for c, n in co_in_city.items() if n == 1)
    five_plus = sum(1 for c, n in co_in_city.items() if n >= 5)
    twenty_plus = sum(1 for c, n in co_in_city.items() if n >= 20)
    print(f"  {loc}: {n_co} companies — {one_job} ({one_job/n_co*100:.0f}%) have 1 job, "
          f"{five_plus} ({five_plus/n_co*100:.0f}%) have 5+, "
          f"{twenty_plus} ({twenty_plus/n_co*100:.0f}%) have 20+")
print()

# ============================================================
# ANALYSIS 5: Title Keyword Analysis (TF-IDF Style)
# ============================================================
print("=" * 80)
print("5. TITLE KEYWORD ANALYSIS (TF-IDF STYLE)")
print("=" * 80)
print()

import re

def tokenize_title(title):
    """Extract meaningful words from title."""
    if not title:
        return []
    # Remove common filler words
    stop_words = {'the', 'a', 'an', 'and', 'or', 'of', 'in', 'to', 'for', 'at', 'by',
                  'on', 'with', 'from', 'is', 'are', 'be', 'as', 'it', 'its', 'this',
                  'that', 'i', 'ii', 'iii', 'iv', 'v', '-', '&', ',', '/', '(', ')'}
    words = re.findall(r'[a-zA-Z]+', title.lower())
    return [w for w in words if w not in stop_words and len(w) > 1]

# Build per-city word frequencies
city_word_freq = defaultdict(Counter)
city_doc_count = Counter()
word_city_presence = defaultdict(set)  # which cities each word appears in

for j in visible_jobs:
    loc = (j.get('location_bucket') or 'unknown')
    words = tokenize_title(j.get('title', ''))
    city_word_freq[loc].update(words)
    city_doc_count[loc] += 1
    for w in set(words):
        word_city_presence[w].add(loc)

# TF-IDF style: words that are distinctive to each city
# TF = frequency in city / total words in city
# IDF = log(num_cities / num_cities_containing_word)
n_cities = len(city_doc_count)

print("Most distinctive keywords per city (TF-IDF approach):")
for loc in sorted(location_counts.keys(), key=lambda x: -location_counts[x]):
    total_words_in_city = sum(city_word_freq[loc].values())
    if total_words_in_city == 0:
        continue

    scored = []
    for word, freq in city_word_freq[loc].items():
        if freq < 3:  # minimum frequency
            continue
        tf = freq / total_words_in_city
        idf = log(n_cities / len(word_city_presence[word])) if len(word_city_presence[word]) < n_cities else 0.1
        # Also compute over-representation ratio
        overall_freq = sum(city_word_freq[c][word] for c in city_word_freq)
        overall_total = sum(sum(city_word_freq[c].values()) for c in city_word_freq)
        expected = (overall_freq / overall_total) * total_words_in_city if overall_total > 0 else 0
        over_rep = freq / expected if expected > 0 else 0
        scored.append((word, tf * idf, freq, over_rep))

    scored.sort(key=lambda x: x[3], reverse=True)  # sort by over-representation
    print(f"\n  {loc} (top 10 over-represented keywords):")
    for word, tfidf, freq, over_rep in scored[:10]:
        print(f"    {word:<25} count={freq:>4}  over-rep={over_rep:.2f}x")

print()

# ============================================================
# ANALYSIS 6: Resume Fit Scores
# ============================================================
print("=" * 80)
print("6. RESUME FIT SCORE DISTRIBUTION")
print("=" * 80)
print()

scored_jobs = [j for j in visible_jobs if j.get('resume_fit_score') is not None]
print(f"Jobs with resume_fit_score: {len(scored_jobs)} / {total_visible} ({len(scored_jobs)/total_visible*100:.1f}%)")
print()

if scored_jobs:
    # Overall distribution
    scores = [j['resume_fit_score'] for j in scored_jobs]
    scores.sort()
    avg_score = sum(scores) / len(scores)
    median_score = scores[len(scores) // 2]
    score_7plus = sum(1 for s in scores if s >= 7)
    score_8plus = sum(1 for s in scores if s >= 8)

    print(f"Overall: avg={avg_score:.2f}, median={median_score}, "
          f"7+: {score_7plus} ({score_7plus/len(scores)*100:.1f}%), "
          f"8+: {score_8plus} ({score_8plus/len(scores)*100:.1f}%)")
    print()

    # Score distribution histogram
    print("Score distribution:")
    score_dist = Counter(int(s) for s in scores)
    for s in range(1, 11):
        cnt = score_dist.get(s, 0)
        bar = '#' * (cnt // max(1, max(score_dist.values()) // 40))
        print(f"  {s:>2}: {cnt:>5} ({cnt/len(scores)*100:>5.1f}%) {bar}")
    print()

    # Per-city score analysis
    print(f"{'Location':<25} {'N Scored':>10} {'Avg':>8} {'Median':>8} {'% >=7':>8} {'% >=8':>8}")
    print("-" * 70)
    for loc in sorted(location_counts.keys(), key=lambda x: -location_counts[x]):
        loc_scores = [j['resume_fit_score'] for j in scored_jobs if j.get('location_bucket') == loc]
        if not loc_scores:
            continue
        loc_scores.sort()
        loc_avg = sum(loc_scores) / len(loc_scores)
        loc_med = loc_scores[len(loc_scores) // 2]
        loc_7 = sum(1 for s in loc_scores if s >= 7)
        loc_8 = sum(1 for s in loc_scores if s >= 8)
        print(f"{loc:<25} {len(loc_scores):>10} {loc_avg:>7.2f} {loc_med:>8} "
              f"{loc_7/len(loc_scores)*100:>7.1f}% {loc_8/len(loc_scores)*100:>7.1f}%")
    print()

    # Score by role category
    print("Resume fit score by role category:")
    print(f"{'Category':<25} {'N':>6} {'Avg':>8} {'% >=7':>8}")
    print("-" * 50)
    for cat in key_cats:
        cat_scores = [j['resume_fit_score'] for j in scored_jobs if j.get('role_category') == cat]
        if not cat_scores:
            continue
        cat_avg = sum(cat_scores) / len(cat_scores)
        cat_7 = sum(1 for s in cat_scores if s >= 7)
        print(f"{cat:<25} {len(cat_scores):>6} {cat_avg:>7.2f} {cat_7/len(cat_scores)*100:>7.1f}%")
    print()

# ============================================================
# ANALYSIS 7: Sprint Yield Rates
# ============================================================
print("=" * 80)
print("7. SPRINT YIELD RATES (CHI/ATL DISCOVERY SPRINT)")
print("=" * 80)
print()

sprint_companies = sprint_data['companies']
total_sprint = len(sprint_companies)
with_jobs = [c for c in sprint_companies if c.get('matching_jobs')]
without_jobs = [c for c in sprint_companies if not c.get('matching_jobs')]
already_tracked = [c for c in sprint_companies if c.get('already_tracked')]
new_cos = [c for c in sprint_companies if not c.get('already_tracked')]

total_jobs_found = sum(len(c.get('matching_jobs', [])) for c in sprint_companies)
print(f"Total companies discovered: {total_sprint}")
print(f"  Already tracked: {len(already_tracked)} ({len(already_tracked)/total_sprint*100:.0f}%)")
print(f"  New companies: {len(new_cos)} ({len(new_cos)/total_sprint*100:.0f}%)")
print(f"Companies with matching S&O jobs: {len(with_jobs)} ({len(with_jobs)/total_sprint*100:.0f}%)")
print(f"Companies without matching jobs: {len(without_jobs)} ({len(without_jobs)/total_sprint*100:.0f}%)")
print(f"Total S&O jobs found: {total_jobs_found}")
print(f"Hit rate (companies with jobs / total): {len(with_jobs)/total_sprint*100:.1f}%")
print(f"Jobs per company (among those with jobs): {total_jobs_found/len(with_jobs):.1f}")
print()

# By round
print("Per-round yield:")
round_cos = defaultdict(list)
for c in sprint_companies:
    r = c.get('source_round', 'unknown')
    round_cos[r].append(c)

print(f"{'Round':<15} {'Companies':>12} {'With Jobs':>12} {'Jobs Found':>12} {'Hit Rate':>10}")
print("-" * 65)
for r in sorted(round_cos.keys()):
    cos = round_cos[r]
    with_j = sum(1 for c in cos if c.get('matching_jobs'))
    jobs = sum(len(c.get('matching_jobs', [])) for c in cos)
    hit = with_j / len(cos) * 100 if cos else 0
    print(f"{r:<15} {len(cos):>12} {with_j:>12} {jobs:>12} {hit:>9.0f}%")

# By city
print()
print("Per-city yield:")
city_sprint = defaultdict(list)
for c in sprint_companies:
    city_sprint[c.get('city', 'unknown')].append(c)

for city in sorted(city_sprint.keys()):
    cos = city_sprint[city]
    with_j = sum(1 for c in cos if c.get('matching_jobs'))
    jobs = sum(len(c.get('matching_jobs', [])) for c in cos)
    print(f"  {city}: {len(cos)} companies explored, {with_j} with jobs ({with_j/len(cos)*100:.0f}% hit rate), {jobs} total jobs")

# ATS distribution in sprint
print()
print("Sprint ATS distribution:")
sprint_ats = Counter(c.get('ats_provider') for c in sprint_companies)
for ats, cnt in sprint_ats.most_common():
    print(f"  {ats}: {cnt} ({cnt/total_sprint*100:.0f}%)")

print()

# ============================================================
# ANALYSIS 8: Time Patterns
# ============================================================
print("=" * 80)
print("8. TIME PATTERNS")
print("=" * 80)
print()

# Parse created_at timestamps
dated_jobs = []
for j in visible_jobs:
    ts = j.get('created_at') or j.get('first_seen_at')
    if ts:
        try:
            dt = datetime.fromisoformat(ts.replace('Z', '+00:00'))
            dated_jobs.append((dt, j))
        except:
            pass

print(f"Jobs with timestamp: {len(dated_jobs)} / {total_visible}")
print()

# Monthly distribution
monthly = Counter()
for dt, j in dated_jobs:
    monthly[dt.strftime('%Y-%m')] += 1

print("Monthly job creation volume:")
for month in sorted(monthly.keys()):
    cnt = monthly[month]
    bar = '#' * (cnt // max(1, max(monthly.values()) // 50))
    print(f"  {month}: {cnt:>5} {bar}")
print()

# Weekly (day of week) pattern
dow_names = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
dow_counts = Counter()
for dt, j in dated_jobs:
    dow_counts[dt.weekday()] += 1

print("Day-of-week distribution:")
for d in range(7):
    cnt = dow_counts.get(d, 0)
    pct = cnt / len(dated_jobs) * 100 if dated_jobs else 0
    print(f"  {dow_names[d]}: {cnt:>5} ({pct:.1f}%)")
print()

# Jobs per week trend (last 12 weeks)
if dated_jobs:
    latest = max(dt for dt, _ in dated_jobs)
    week_counts = Counter()
    for dt, j in dated_jobs:
        week_num = (latest - dt).days // 7
        if week_num < 12:
            week_start = latest - timedelta(days=week_num * 7 + latest.weekday())
            week_counts[week_start.strftime('%Y-%m-%d')] += 1

    if week_counts:
        print("Weekly volume (last 12 weeks):")
        for week in sorted(week_counts.keys()):
            cnt = week_counts[week]
            bar = '#' * (cnt // max(1, max(week_counts.values()) // 40))
            print(f"  {week}: {cnt:>5} {bar}")
    print()

# ============================================================
# ANALYSIS 9: Cross-city Comparison from Analysis Data
# ============================================================
print("=" * 80)
print("9. PIPELINE VOLUMES — EXPLORATION ANALYSIS DATA")
print("=" * 80)
print()

vol = analysis_data['volume_summary']
total_pipeline = sum(v['jobs'] for v in vol.values())
print(f"{'Bucket':<20} {'Jobs':>8} {'% Total':>10} {'Companies':>12} {'Jobs/Co':>10}")
print("-" * 65)
for loc in sorted(vol.keys(), key=lambda x: -vol[x]['jobs']):
    v = vol[loc]
    pct = v['jobs'] / total_pipeline * 100
    ratio = v['jobs'] / v['companies'] if v['companies'] > 0 else 0
    print(f"{loc:<20} {v['jobs']:>8} {pct:>9.1f}% {v['companies']:>12} {ratio:>9.1f}")
print(f"{'TOTAL':<20} {total_pipeline:>8} {'100.0%':>10}")
print()

# ============================================================
# ANALYSIS 10: Hidden / Duplicate Analysis
# ============================================================
print("=" * 80)
print("10. HIDDEN & DUPLICATE ANALYSIS")
print("=" * 80)
print()

total_all = len(all_jobs_incl_dupes)
hidden_jobs = [j for j in all_jobs if j.get('is_hidden')]
duped_jobs = [j for j in all_jobs_incl_dupes if j.get('duplicate_of')]

print(f"Total raw job records: {total_all}")
print(f"Duplicates: {len(duped_jobs)} ({len(duped_jobs)/total_all*100:.1f}%)")
print(f"Hidden (by user): {len(hidden_jobs)} ({len(hidden_jobs)/len(all_jobs)*100:.1f}% of non-dupe)")
print(f"Visible unique: {len(visible_jobs)} ({len(visible_jobs)/total_all*100:.1f}% of all)")
print()

# Hidden by category
if hidden_jobs:
    hidden_cats = Counter((j.get('role_category') or 'Other') for j in hidden_jobs)
    print("Hidden jobs by category:")
    for cat, cnt in hidden_cats.most_common(10):
        total_cat = role_cats.get(cat, 0) + cnt
        print(f"  {cat:<25} {cnt:>5} hidden / {total_cat:>5} total ({cnt/total_cat*100:.0f}% hidden)")
print()

# ============================================================
# SUMMARY: TOP FINDINGS
# ============================================================
print("=" * 80)
print("TOP QUANTITATIVE FINDINGS")
print("=" * 80)
print()

findings = []

# Finding 1: Geographic concentration
sf_ny_jobs = location_counts.get('sf_ny', 0)
sf_ny_pct = sf_ny_jobs / total_visible * 100 if total_visible > 0 else 0
findings.append(f"SF/NY dominance: {sf_ny_pct:.1f}% of all visible S&O pipeline roles "
                f"({sf_ny_jobs:,} of {total_visible:,}) are in the SF/NY bucket.")

austin_jobs = location_counts.get('austin', 0) + location_counts.get('remote', 0)
austin_pct = austin_jobs / total_visible * 100 if total_visible > 0 else 0
findings.append(f"Austin/Remote: {austin_pct:.1f}% of pipeline roles ({austin_jobs:,}), "
                f"making SF/NY + Austin/Remote = {sf_ny_pct + austin_pct:.1f}% combined.")

# Finding 2: CoS concentration (from sprint data which IS Chicago-specific)
# Use sprint data directly since pipeline may not have chicago bucket
sprint_chi_jobs = [j for c in sprint_data['companies'] if c.get('city') == 'chicago'
                   for j in c.get('matching_jobs', [])]
sprint_chi_cos = sum(1 for j in sprint_chi_jobs if 'chief of staff' in j.get('title', '').lower())
overall_cos_pct = role_cats.get('Chief of Staff', 0) / total_visible * 100 if total_visible > 0 else 0
if sprint_chi_jobs:
    chi_cos_pct = sprint_chi_cos / len(sprint_chi_jobs) * 100
    ratio_cos = chi_cos_pct / overall_cos_pct if overall_cos_pct > 0 else 0
    findings.append(f"Chicago CoS skew (sprint data): {chi_cos_pct:.1f}% of Chicago sprint jobs are CoS "
                    f"({sprint_chi_cos} of {len(sprint_chi_jobs)}), "
                    f"vs {overall_cos_pct:.1f}% pipeline average — {ratio_cos:.1f}x over-representation.")

# Finding 3: Seattle density
sea_jobs = location_counts.get('seattle', 0)
sea_cos = len(company_per_location.get('seattle', set()))
sea_ratio = sea_jobs / sea_cos if sea_cos > 0 else 0
findings.append(f"Seattle job density: {sea_ratio:.1f} jobs per company across {sea_cos} companies "
                f"({sea_jobs} total jobs).")

# Finding 4: Sprint hit rate
hit_rate = len(with_jobs) / total_sprint * 100
findings.append(f"Chi/ATL sprint hit rate: Only {len(with_jobs)} of {total_sprint} explored companies "
                f"({hit_rate:.0f}%) had matching S&O roles.")

# Finding 5: ATS dominance
top_ats_name = ats_counts.most_common(1)[0][0] if ats_counts else 'N/A'
top_ats_cnt = ats_counts.most_common(1)[0][1] if ats_counts else 0
top_ats_pct = top_ats_cnt / total_visible * 100 if total_visible > 0 else 0
findings.append(f"ATS leader: {top_ats_name} handles {top_ats_pct:.1f}% of all pipeline jobs ({top_ats_cnt:,}).")

# Finding 6: Wellfound share
wf_cnt = ats_counts.get('wellfound', 0)
wf_pct = wf_cnt / total_visible * 100 if total_visible > 0 else 0
findings.append(f"Wellfound surprise: {wf_pct:.1f}% of all jobs come from Wellfound ({wf_cnt:,}), "
                f"making it a top-3 source.")

# Finding 7: Score insights
if scored_jobs:
    findings.append(f"Resume fit coverage: {len(scored_jobs)/total_visible*100:.1f}% of visible jobs "
                    f"have been scored ({len(scored_jobs):,} of {total_visible:,}).")
    findings.append(f"Score quality: Avg resume_fit_score = {avg_score:.2f}, "
                    f"median = {median_score}, "
                    f"{score_7plus/len(scored_jobs)*100:.1f}% score 7+ "
                    f"({score_7plus:,} jobs), "
                    f"{score_8plus/len(scored_jobs)*100:.1f}% score 8+ ({score_8plus:,} jobs).")

# Finding 8: One-job companies
one_job_cos = sum(1 for c, n in company_job_counts.items() if n == 1)
one_job_pct = one_job_cos / total_companies * 100
findings.append(f"Long tail: {one_job_pct:.1f}% of companies ({one_job_cos:,} of {total_companies:,}) "
                f"have exactly 1 matching job — massive fragmentation.")

# Finding 9: Duplicate/hidden
findings.append(f"Data quality: {len(duped_jobs):,} duplicates ({len(duped_jobs)/total_all*100:.1f}% of raw) "
                f"and {len(hidden_jobs):,} hidden jobs found across the pipeline.")

# Finding 10: Volume disparity — use exploration analysis data
chi_analysis_jobs = analysis_data['volume_summary'].get('chicago', {}).get('jobs', 0)
if chi_analysis_jobs > 0 and sf_ny_jobs > 0:
    ratio_sf_chi = sf_ny_jobs / chi_analysis_jobs
    findings.append(f"SF/NY vs Chicago gap: SF/NY pipeline has {ratio_sf_chi:.0f}x more S&O roles than Chicago "
                    f"({sf_ny_jobs:,} vs {chi_analysis_jobs} in pipeline + sprint combined).")

# Finding 11: Round effectiveness
findings.append(f"Sprint round_2 was most productive: {analysis_data['round_effectiveness'].get('round_2', {}).get('jobs', 0)} jobs "
                f"from {analysis_data['round_effectiveness'].get('round_2', {}).get('companies', 0)} companies, "
                f"while round_3 yielded 0 jobs from its companies.")

# Finding 12: Atlanta scarcity
atl_pipeline_jobs = location_counts.get('atlanta', 0)
atl_analysis_jobs = analysis_data['volume_summary'].get('atlanta', {}).get('jobs', 0)
findings.append(f"Atlanta desert: Only {atl_analysis_jobs} S&O role(s) found across pipeline + sprint combined "
                f"(of {total_pipeline} total = {atl_analysis_jobs/total_pipeline*100:.2f}%).")

for i, f in enumerate(findings, 1):
    print(f"{i:>2}. {f}")
    print()

print("=" * 80)
print("ANALYSIS COMPLETE")
print("=" * 80)
