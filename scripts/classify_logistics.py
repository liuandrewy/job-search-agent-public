import json, sys, os, re
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, os.getcwd())
from src.storage.supabase_client import SupabaseClient

db = SupabaseClient()

# Get ALL jobs scored 7+ with full descriptions
jobs = []
offset = 0
while True:
    result = db.client.table('jobs').select(
        'id, title, company_name, resume_fit_score, resume_industry_fit, resume_fit_reasoning, description_full, description_snippet'
    ).eq('triage_verdict', 'PASS').eq('is_hidden', False).is_('duplicate_of', 'null').range(offset, offset + 999).execute()
    jobs.extend(result.data)
    if len(result.data) < 1000:
        break
    offset += 1000

# For each company, extract the 'About' section and reasoning
companies = {}
for j in jobs:
    co = j['company_name']
    if co not in companies:
        companies[co] = {'jobs': [], 'about_texts': [], 'reasoning_texts': []}
    companies[co]['jobs'].append({
        'id': j['id'],
        'title': j['title'],
        'score': j['resume_fit_score'],
        'industry_fit': j['resume_industry_fit'],
    })

    desc = j.get('description_full') or j.get('description_snippet') or ''
    # Strip HTML tags for cleaner matching
    clean = re.sub(r'<[^>]+>', ' ', desc)
    clean = re.sub(r'&[a-z]+;', ' ', clean)
    clean = re.sub(r'\s+', ' ', clean).strip()

    # Take first 600 chars as company description
    about = clean[:600].lower()
    companies[co]['about_texts'].append(about)

    reasoning = (j.get('resume_fit_reasoning') or '')[:300].lower()
    companies[co]['reasoning_texts'].append(reasoning)

print(f'Total companies: {len(companies)}')
print(f'Total jobs: {len(jobs)}')

# Unambiguous phrase patterns for each tier
tier1_phrases = [
    r'logistics[\s-]+(company|platform|industry|provider|solution|startup|tech)',
    r'(freight|trucking|cargo)\s+(company|platform|industry|broker|market)',
    r'supply[\s-]+chain[\s-]+(management|platform|solution|tech|software|visibility|optimization)',
    r'last[\s-]+mile[\s-]+(delivery|logistics)',
    r'fleet[\s-]+(management|tracking|telematics|operations|optimization)',
    r'vehicle[\s-]+(management|tracking|telematics)',
    r'delivery[\s-]+(platform|network|marketplace|company|service)',
    r'courier[\s-]+(platform|service|network)',
    r'(autonomous|self[\s-]+driving)[\s-]+(truck|vehicle|driving|car)',
    r'warehouse[\s-]+(management|automation|operations)',
    r'fulfillment[\s-]+(center|automation|operations)',
    r'food[\s-]+delivery',
    r'ride[\s-]+(hail|share|sharing)',
    r'dispatch[\s-]+(software|platform|system|algorithm)',
    r'transportation[\s-]+(management|platform|tech|network|industry)',
    r'global[\s-]+supply[\s-]+chain',
    r'(parcel|package)[\s-]+(delivery|tracking|logistics)',
    r'(route|load)[\s-]+(optimization|planning|matching)',
    r'gig[\s-]+(economy|worker|platform)',
    r'three[\s-]+sided[\s-]+marketplace',
    r'delivery[\s-]+marketplace',
    r'freight[\s-]+(forward|broker|exchange|market)',
    r'transform[\s-]+logistics',
    r'logistics[\s-]+team',
    r'supply[\s-]+chain',
    r'\blogistics\b.*\b(automat|ai\b|agent)',
    r'\b(trucking|freight|fleet)\b',
]

tier2_phrases = [
    r'(online|digital|b2b|wholesale)[\s-]+marketplace',
    r'two[\s-]+sided[\s-]+(marketplace|platform)',
    r'multi[\s-]+sided[\s-]+(marketplace|platform)',
    r'home[\s-]+service',
    r'local[\s-]+service[\s-]+(marketplace|platform)',
    r'physical[\s-]+goods',
    r'retail[\s-]+(operation|tech|platform)',
    r'(grocery|food)[\s-]+(marketplace|platform)',
    r'(labor|staffing)[\s-]+(marketplace|platform)',
    r'(insurance|auto)[\s-]+(marketplace|platform|service)',
    r'(travel|hotel|lodging)[\s-]+(marketplace|platform|booking)',
    r'marketplace[\s-]+(growth|physics|dynamics)',
    r'marketplace[\s-]+adjacen',
    r'auto[\s-]+(insurance|service|repair|care)',
    r'\bmarketplace\b',
]

tier3_phrases = [
    r'robot(ic|s)\b',
    r'manufactur(ing|e)[\s-]+(automation|platform|solution)',
    r'construction[\s-]+(management|tech|platform|software)',
    r'energy[\s-]+(grid|management|platform|storage|transition)',
    r'(distributed|clean|renewable)[\s-]+energy',
    r'real[\s-]+estate[\s-]+(tech|platform|operation|management)',
    r'proptech',
    r'property[\s-]+manage',
    r'parking[\s-]+(platform|infrastructure|tech)',
    r'wearable[\s-]+(device|tech)',
    r'physical[\s-]+security',
    r'field[\s-]+(service|operation|technician)',
    r'workforce[\s-]+(management|platform|scheduling)',
    r'(restaurant|hospitality)[\s-]+(tech|management|platform|operation)',
    r'drone[\s-]+(delivery|platform|operation)',
    r'(solar|battery|ev[\s-]+charg)',
    r'smart[\s-]+home',
    r'(clinic|patient|healthcare)[\s-]+operation',
]

def classify_company(about_texts, reasoning_texts):
    # ONLY search the company about text — NOT the reasoning text.
    # The reasoning text describes the CANDIDATE's background
    # which causes false positives for non-logistics companies.
    combined_about = ' '.join(about_texts)

    t1_matches = []
    t2_matches = []
    t3_matches = []

    for pattern in tier1_phrases:
        m = re.search(pattern, combined_about)
        if m:
            t1_matches.append(m.group())

    for pattern in tier2_phrases:
        m = re.search(pattern, combined_about)
        if m:
            t2_matches.append(m.group())

    for pattern in tier3_phrases:
        m = re.search(pattern, combined_about)
        if m:
            t3_matches.append(m.group())

    return list(set(t1_matches)), list(set(t2_matches)), list(set(t3_matches))

results = {}
for co, data in companies.items():
    t1, t2, t3 = classify_company(data['about_texts'], data['reasoning_texts'])

    if t1 or t2 or t3:
        if t1:
            tier = 1
        elif t2:
            tier = 2
        else:
            tier = 3

        results[co] = {
            'tier': tier,
            't1_matches': t1,
            't2_matches': t2,
            't3_matches': t3,
            'jobs': data['jobs'],
        }

# Print results
for tier_num, tier_label in [
    (1, 'DIRECT LOGISTICS/TRANSPORT/FLEET/SUPPLY CHAIN'),
    (2, 'MARKETPLACE WITH PHYSICAL OPS'),
    (3, 'REAL-WORLD OPS / PHYSICAL ECONOMY'),
]:
    tier_cos = {co: r for co, r in results.items() if r['tier'] == tier_num}
    print(f'\n=== TIER {tier_num}: {tier_label} ({len(tier_cos)} companies) ===\n')
    for co in sorted(tier_cos.keys()):
        r = tier_cos[co]
        scores = [j['score'] for j in r['jobs']]
        titles = [j['title'] for j in r['jobs']]
        all_matches = list(set(r['t1_matches'] + r['t2_matches'] + r['t3_matches']))
        print(f'{co} | scores:{scores} | WHY: {all_matches}')
        for t in titles[:3]:
            print(f'  - {t}')

print(f'\n=== SUMMARY ===')
for t in [1, 2, 3]:
    count = sum(1 for r in results.values() if r['tier'] == t)
    job_count = sum(len(r['jobs']) for r in results.values() if r['tier'] == t)
    print(f'Tier {t}: {count} companies, {job_count} jobs')
print(f'Total tagged: {len(results)} / {len(companies)}')
print(f'Untagged: {len(companies) - len(results)}')

with open('tmp_logistics_classification_v2.json', 'w', encoding='utf-8') as f:
    json.dump(results, f, default=str, indent=2)
