import json, sys
sys.stdout.reconfigure(encoding='utf-8')

with open('tmp_logistics_manual_classification.json', 'r', encoding='utf-8') as f:
    classification = json.load(f)

with open('tmp_companies_7plus.json', 'r', encoding='utf-8') as f:
    companies = json.load(f)

grand_total_jobs = 0

for tier_key, tier_label in [
    ('tier1_direct_logistics', 'TIER 1: DIRECT LOGISTICS / TRANSPORTATION / FLEET'),
    ('tier2_physical_marketplace', 'TIER 2: MARKETPLACE WITH PHYSICAL OPS'),
    ('tier3_physical_economy', 'TIER 3: REAL-WORLD OPS / PHYSICAL ECONOMY'),
]:
    tier = classification[tier_key]
    # Deduplicate: skip entries that say "Same as" or "duplicate"
    unique_cos = {}
    dupes = {}  # maps canonical name -> list of variant names
    for co_name, desc in tier['companies'].items():
        if 'Same as' in desc or 'duplicate' in desc.lower():
            # Find which canonical name this is a dupe of
            for canon_name in tier['companies']:
                if canon_name != co_name and canon_name.lower() in desc.lower():
                    if canon_name not in dupes:
                        dupes[canon_name] = []
                    dupes[canon_name].append(co_name)
                    break
        else:
            unique_cos[co_name] = desc

    tier_jobs = 0
    print(f'\n=== {tier_label} ({len(unique_cos)} unique companies) ===')
    print(f'{tier["description"]}\n')

    for co_name in sorted(unique_cos.keys(), key=str.lower):
        desc = unique_cos[co_name]
        # Collect jobs from this company + any duplicate name variants
        all_names = [co_name] + dupes.get(co_name, [])
        co_jobs = []
        for name in all_names:
            co_jobs.extend(companies.get(name, []))

        scores = sorted([j['score'] for j in co_jobs], reverse=True)
        titles = [j['title'] for j in co_jobs]
        tier_jobs += len(co_jobs)

        name_note = ''
        if len(all_names) > 1:
            name_note = f' (also: {", ".join(all_names[1:])})'

        print(f'  {co_name}{name_note} — {desc}')
        print(f'    {len(co_jobs)} jobs | scores: {scores}')
        for t in titles[:3]:
            print(f'    - {t}')
        if len(titles) > 3:
            print(f'    ... +{len(titles)-3} more')
        print()

    grand_total_jobs += tier_jobs
    print(f'  --- Subtotal: {len(unique_cos)} companies, {tier_jobs} jobs ---')

# Grand totals
all_tagged_names = set(classification['tier1_direct_logistics']['companies'].keys())
all_tagged_names |= set(classification['tier2_physical_marketplace']['companies'].keys())
all_tagged_names |= set(classification['tier3_physical_economy']['companies'].keys())

print(f'\n=== GRAND TOTAL ===')
print(f'Logistics-adjacent: {grand_total_jobs} jobs across all tiers')
print(f'Total in database (scored 7+): {sum(len(j) for j in companies.values())} jobs across {len(companies)} companies')
print(f'Logistics share: {grand_total_jobs}/{sum(len(j) for j in companies.values())} = {grand_total_jobs/sum(len(j) for j in companies.values())*100:.1f}%')

# Borderline
print(f'\n=== BORDERLINE (excluded) ===')
for co, reason in classification['borderline_excluded']['companies'].items():
    jobs = companies.get(co, [])
    scores = [j['score'] for j in jobs]
    print(f'  {co} | {scores} | {reason}')
