"""
Deep-dive supplementary analysis — fills gaps from first pass.
Read-only.
"""
import json
import os
from collections import Counter, defaultdict
from datetime import datetime
from dotenv import load_dotenv
import requests

load_dotenv(os.path.join(os.path.dirname(__file__), '..', '.env'))

SUPABASE_URL = os.environ['SUPABASE_URL']
SUPABASE_KEY = os.environ['SUPABASE_SERVICE_KEY']
HEADERS = {
    'apikey': SUPABASE_KEY,
    'Authorization': f'Bearer {SUPABASE_KEY}',
    'Content-Type': 'application/json',
}
BASE = f"{SUPABASE_URL}/rest/v1"

def query_supabase(table, select='*', params=None):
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
        if len(rows) < page_size:
            break
        offset += page_size
    return all_rows

# ============================================================
# Load all jobs (non-duplicate)
# ============================================================
all_jobs = query_supabase(
    'jobs',
    select='id,title,location_bucket,source,company_name,role_category,resume_fit_score,is_hidden,duplicate_of,created_at,location_normalized',
    params={'duplicate_of': 'is.null'}
)

visible = [j for j in all_jobs if not j.get('is_hidden')]
hidden = [j for j in all_jobs if j.get('is_hidden')]

print("=" * 80)
print("DEEP-DIVE SUPPLEMENTARY ANALYSIS")
print("=" * 80)
print()

# ============================================================
# A. Full universe (hidden + visible) — what does the UNFILTERED market look like?
# ============================================================
print("A. UNFILTERED MARKET (hidden + visible non-duplicate jobs)")
print("-" * 60)
print(f"Total non-duplicate: {len(all_jobs)}")
print(f"  Visible: {len(visible)} ({len(visible)/len(all_jobs)*100:.1f}%)")
print(f"  Hidden:  {len(hidden)} ({len(hidden)/len(all_jobs)*100:.1f}%)")
print()

# Location distribution for ALL jobs (hidden + visible)
all_loc = Counter((j.get('location_bucket') or 'unknown') for j in all_jobs)
vis_loc = Counter((j.get('location_bucket') or 'unknown') for j in visible)
hid_loc = Counter((j.get('location_bucket') or 'unknown') for j in hidden)

print(f"{'Location':<20} {'All':>8} {'Visible':>10} {'Hidden':>10} {'Hide %':>10}")
print("-" * 60)
for loc in sorted(all_loc.keys(), key=lambda x: -all_loc[x]):
    a = all_loc[loc]
    v = vis_loc.get(loc, 0)
    h = hid_loc.get(loc, 0)
    print(f"{loc:<20} {a:>8} {v:>10} {h:>10} {h/a*100:>9.1f}%")
print()

# ============================================================
# B. Role category hide rates — which categories get hidden most?
# ============================================================
print("B. ROLE CATEGORY HIDE RATES")
print("-" * 60)

all_cat = Counter((j.get('role_category') or 'Other') for j in all_jobs)
vis_cat = Counter((j.get('role_category') or 'Other') for j in visible)

print(f"{'Category':<25} {'All':>7} {'Visible':>9} {'Hide %':>8} {'Vis Share':>10}")
print("-" * 62)
for cat in sorted(all_cat.keys(), key=lambda x: -all_cat[x]):
    a = all_cat[cat]
    v = vis_cat.get(cat, 0)
    h_pct = (a - v) / a * 100 if a > 0 else 0
    vis_share = v / len(visible) * 100
    print(f"{cat:<25} {a:>7} {v:>9} {h_pct:>7.1f}% {vis_share:>9.1f}%")
print()

# ============================================================
# C. Score distribution — detailed breakdown
# ============================================================
print("C. RESUME FIT SCORE DEEP DIVE")
print("-" * 60)

scored = [j for j in visible if j.get('resume_fit_score') is not None]
unscored = [j for j in visible if j.get('resume_fit_score') is None]

print(f"Scored: {len(scored)}, Unscored: {len(unscored)}")
print()

# Unscored breakdown by source
unscored_src = Counter((j.get('source') or 'unknown') for j in unscored)
scored_src = Counter((j.get('source') or 'unknown') for j in scored)
print("Scoring coverage by source:")
print(f"{'Source':<25} {'Scored':>8} {'Unscored':>10} {'Coverage':>10}")
print("-" * 55)
all_src = set(list(unscored_src.keys()) + list(scored_src.keys()))
for src in sorted(all_src, key=lambda x: -(scored_src.get(x, 0) + unscored_src.get(x, 0))):
    s = scored_src.get(src, 0)
    u = unscored_src.get(src, 0)
    cov = s / (s + u) * 100 if (s + u) > 0 else 0
    print(f"{src:<25} {s:>8} {u:>10} {cov:>9.1f}%")
print()

# Score 7+ jobs — top companies
score7_jobs = [j for j in scored if j['resume_fit_score'] >= 7]
score8_jobs = [j for j in scored if j['resume_fit_score'] >= 8]

print(f"Score 7+ jobs: {len(score7_jobs)} ({len(score7_jobs)/len(scored)*100:.1f}% of scored)")
print(f"Score 8+ jobs: {len(score8_jobs)} ({len(score8_jobs)/len(scored)*100:.1f}% of scored)")
print()

# Top companies with score 7+ jobs
co_7plus = Counter((j.get('company_name') or 'unknown') for j in score7_jobs)
print("Top 15 companies by # of score 7+ jobs:")
for i, (co, cnt) in enumerate(co_7plus.most_common(15), 1):
    co_total = sum(1 for j in scored if (j.get('company_name') or '') == co)
    pct = cnt / co_total * 100 if co_total > 0 else 0
    print(f"  {i:>2}. {co:<35} {cnt:>4} of {co_total:>4} ({pct:.0f}%)")
print()

# Score 8+ jobs detail
if score8_jobs:
    print(f"All {len(score8_jobs)} score 8+ jobs:")
    for j in sorted(score8_jobs, key=lambda x: -x['resume_fit_score']):
        print(f"  [{j['resume_fit_score']}] {j.get('title','?'):<55} @ {(j.get('company_name') or '?'):<25} ({(j.get('location_bucket') or '?')})")
    print()

# ============================================================
# D. CoS (Chief of Staff) Deep Dive
# ============================================================
print("D. CHIEF OF STAFF MARKET DEEP DIVE")
print("-" * 60)

cos_all = [j for j in all_jobs if (j.get('role_category') or '') == 'Chief of Staff']
cos_visible = [j for j in cos_all if not j.get('is_hidden')]
cos_scored = [j for j in cos_visible if j.get('resume_fit_score') is not None]

print(f"Total CoS roles (non-dupe): {len(cos_all)}")
print(f"  Visible: {len(cos_visible)} ({len(cos_visible)/len(cos_all)*100:.0f}%)")
print(f"  Scored: {len(cos_scored)}")
print()

# CoS by location
cos_loc = Counter((j.get('location_bucket') or 'unknown') for j in cos_visible)
print("CoS roles by location:")
for loc, cnt in cos_loc.most_common():
    print(f"  {loc}: {cnt}")
print()

# CoS by source
cos_src = Counter((j.get('source') or 'unknown') for j in cos_visible)
print("CoS roles by source:")
for src, cnt in cos_src.most_common():
    print(f"  {src}: {cnt}")
print()

# CoS scores
if cos_scored:
    cos_scores = [j['resume_fit_score'] for j in cos_scored]
    avg_cos = sum(cos_scores) / len(cos_scores)
    cos_7 = sum(1 for s in cos_scores if s >= 7)
    cos_8 = sum(1 for s in cos_scores if s >= 8)
    print(f"CoS score: avg={avg_cos:.2f}, 7+: {cos_7} ({cos_7/len(cos_scores)*100:.0f}%), "
          f"8+: {cos_8} ({cos_8/len(cos_scores)*100:.0f}%)")
    print()

# Top CoS companies
cos_cos = Counter((j.get('company_name') or 'unknown') for j in cos_visible)
print("Companies with most CoS listings:")
for co, cnt in cos_cos.most_common(10):
    print(f"  {co}: {cnt}")
print()

# ============================================================
# E. "Unknown" bucket investigation
# ============================================================
print("E. 'UNKNOWN' LOCATION BUCKET — WHAT'S IN THERE?")
print("-" * 60)

unk = [j for j in visible if (j.get('location_bucket') or 'unknown') == 'unknown']
print(f"Total 'unknown' bucket jobs: {len(unk)}")

# Location_normalized values
unk_loc_norm = Counter((j.get('location_normalized') or 'N/A') for j in unk)
print(f"\nTop 20 location_normalized values in 'unknown' bucket:")
for loc, cnt in unk_loc_norm.most_common(20):
    print(f"  {loc:<50} {cnt:>5}")
print()

# Source distribution of unknown
unk_src = Counter((j.get('source') or 'N/A') for j in unk)
print("Source distribution in 'unknown' bucket:")
for src, cnt in unk_src.most_common():
    print(f"  {src}: {cnt} ({cnt/len(unk)*100:.1f}%)")
print()

# ============================================================
# F. Pipeline concentration — Pareto analysis
# ============================================================
print("F. PIPELINE CONCENTRATION (PARETO ANALYSIS)")
print("-" * 60)

co_counts = Counter((j.get('company_name') or 'unknown') for j in visible)
total_cos = len(co_counts)
total_jobs = len(visible)

# Sort companies by job count descending
sorted_cos = co_counts.most_common()
cumul_jobs = 0
for i, (co, cnt) in enumerate(sorted_cos, 1):
    cumul_jobs += cnt
    pct_cos = i / total_cos * 100
    pct_jobs = cumul_jobs / total_jobs * 100
    if pct_cos <= 5 or pct_cos <= 10 or pct_cos <= 20 or pct_cos <= 50:
        if abs(pct_cos - 5) < 0.5 or abs(pct_cos - 10) < 0.5 or abs(pct_cos - 20) < 0.5 or abs(pct_cos - 50) < 0.5:
            print(f"  Top {pct_cos:.0f}% of companies ({i} cos) = {pct_jobs:.1f}% of jobs ({cumul_jobs})")

# Manual breakpoints
for pct_threshold in [5, 10, 20, 50]:
    n = max(1, int(total_cos * pct_threshold / 100))
    top_n_jobs = sum(cnt for _, cnt in sorted_cos[:n])
    print(f"  Top {pct_threshold}% ({n} companies) account for {top_n_jobs/total_jobs*100:.1f}% of jobs ({top_n_jobs})")
print()

# ============================================================
# G. Multi-city companies
# ============================================================
print("G. MULTI-CITY COMPANIES")
print("-" * 60)

co_cities = defaultdict(set)
for j in visible:
    co = j.get('company_name') or 'unknown'
    loc = j.get('location_bucket') or 'unknown'
    co_cities[co].add(loc)

multi = {co: locs for co, locs in co_cities.items() if len(locs) > 1}
print(f"Companies present in multiple location buckets: {len(multi)} of {total_cos} ({len(multi)/total_cos*100:.1f}%)")
print()
# Show top ones by job count
multi_by_jobs = sorted(multi.items(), key=lambda x: -co_counts[x[0]])
for co, locs in multi_by_jobs[:15]:
    loc_detail = ", ".join(f"{l}({sum(1 for j in visible if (j.get('company_name') or '')==co and (j.get('location_bucket') or 'unknown')==l)})" for l in sorted(locs))
    print(f"  {co:<30} {co_counts[co]:>3} jobs — {loc_detail}")
print()

# ============================================================
# H. Bimodal score distribution analysis
# ============================================================
print("H. BIMODAL SCORE DISTRIBUTION ANALYSIS")
print("-" * 60)
print()
print("The score histogram shows a striking bimodal distribution:")
score_dist = Counter(int(j['resume_fit_score']) for j in scored)
low = sum(v for k, v in score_dist.items() if k <= 5)
mid = sum(v for k, v in score_dist.items() if 6 <= k <= 6)
high = sum(v for k, v in score_dist.items() if k >= 7)
print(f"  Scores 1-5 ('poor fit'): {low} ({low/len(scored)*100:.1f}%)")
print(f"  Score 6 ('borderline'):   {mid} ({mid/len(scored)*100:.1f}%)")
print(f"  Scores 7-10 ('good fit'): {high} ({high/len(scored)*100:.1f}%)")
print()
print(f"  Score 7 alone: {score_dist.get(7, 0)} ({score_dist.get(7, 0)/len(scored)*100:.1f}%)")
print(f"  Score 7 is {score_dist.get(7, 0) / max(1, high) * 100:.1f}% of all 'good fit' scores")
print()

# ============================================================
# I. Scoring by category — which roles fit resume best?
# ============================================================
print("I. BEST-FIT CATEGORIES (sorted by avg score)")
print("-" * 60)

cat_scores = defaultdict(list)
for j in scored:
    cat = j.get('role_category') or 'Other'
    cat_scores[cat].append(j['resume_fit_score'])

sorted_cats = sorted(cat_scores.items(), key=lambda x: -(sum(x[1])/len(x[1])))
print(f"{'Category':<25} {'N':>6} {'Avg':>7} {'Median':>8} {'7+%':>8} {'8+%':>8}")
print("-" * 65)
for cat, scores_list in sorted_cats:
    scores_list.sort()
    n = len(scores_list)
    avg = sum(scores_list) / n
    med = scores_list[n // 2]
    s7 = sum(1 for s in scores_list if s >= 7) / n * 100
    s8 = sum(1 for s in scores_list if s >= 8) / n * 100
    print(f"{cat:<25} {n:>6} {avg:>6.2f} {med:>8} {s7:>7.1f}% {s8:>7.1f}%")
print()

# ============================================================
# J. Time-of-week posting patterns
# ============================================================
print("J. POSTING PATTERNS BY DAY OF WEEK AND SOURCE")
print("-" * 60)

dow_names = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
src_dow = defaultdict(lambda: Counter())
for j in visible:
    ts = j.get('created_at')
    if not ts:
        continue
    try:
        dt = datetime.fromisoformat(ts.replace('Z', '+00:00'))
        src = j.get('source') or 'unknown'
        src_dow[src][dt.weekday()] += 1
    except:
        pass

# Show for top 4 sources
print(f"{'Source':<25}" + "".join(f"{d:>6}" for d in dow_names))
print("-" * (25 + 6 * 7))
top4_src = ['wellfound', 'greenhouse_api', 'ashby_api', 'lever_api']
for src in top4_src:
    row = f"{src:<25}"
    total_src_dow = sum(src_dow[src].values())
    for d in range(7):
        cnt = src_dow[src].get(d, 0)
        pct = cnt / total_src_dow * 100 if total_src_dow > 0 else 0
        row += f"{pct:>5.0f}%"
    print(row)
print()

print("=" * 80)
print("DEEP-DIVE COMPLETE")
print("=" * 80)
