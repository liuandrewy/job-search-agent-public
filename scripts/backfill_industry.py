"""Backfill industry for companies based on company name and domain.

Uses a keyword heuristic first, then prints unknowns for manual/LLM classification.

Usage:
  py scripts/backfill_industry.py --dry-run          # See what would happen
  py scripts/backfill_industry.py                     # Apply heuristic classifications
  py scripts/backfill_industry.py --export-unknowns   # Print companies that need manual classification
"""
import os
import sys
import json
import argparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from supabase import create_client

# Industry classification by company name keywords
# More specific patterns first
INDUSTRY_RULES: list[tuple[list[str], str]] = [
    # Healthcare / Biotech
    (['health', 'medical', 'pharma', 'biotech', 'bio ', 'clinical', 'therapeu',
      'nurse', 'dental', 'care ', 'medic', 'genomic', 'diagnos', 'hospital',
      'patient', 'wellness', 'virta', 'sailor health', 'pair team', 'curative',
      'paradigm health', 'clover health', 'ambience health', 'valerie health'], 'Healthcare'),

    # Fintech / Finance
    (['fintech', 'financial', 'banking', 'payment', 'lending', 'insurance',
      'invest', 'capital', 'fund', 'wealth', 'credit', 'stripe', 'plaid',
      'affirm', 'mercury', 'ramp', 'brex', 'method financial', 'billd',
      'kalshi', 'parafin', 'anrok', 'upstart', 'self financial', 'addepar',
      'epay'], 'Fintech'),

    # AI / ML
    (['ai ', ' ai', 'artificial intelligence', 'machine learning', 'llm',
      'openai', 'anthropic', 'cohere', 'langchain', 'cognition', 'perplexity',
      'deepmind', 'openrouter', 'hedra', 'goodfire', 'adaptive ml',
      'forethought', 'augment', 'decagon', 'cresta', 'noda ai', 'norm ai',
      'webai', 'happyrobot', 'sereact', 'physical intelligence', 'loman'], 'AI / ML'),

    # Developer Tools / Infrastructure
    (['developer', 'devtool', 'infrastructure', 'cloud', 'data ', 'database',
      'api ', 'platform', 'deploy', 'hosting', 'kubernetes', 'docker',
      'datadog', 'cloudflare', 'vercel', 'supabase', 'mux', 'stainless',
      'coder', 'githu', 'gitlab', 'tenstorrent', 'crusoe', 'flux',
      'tailscale', 'pylon', 'ironclad'], 'Dev Tools / Infra'),

    # E-commerce / Marketplace
    (['commerce', 'marketplace', 'shop', 'retail', 'merchant', 'seller',
      'store', 'ecommerce', 'e-commerce', 'doordash', 'uber', 'airbnb',
      'instacart', 'etsy', 'replo', 'trashie', 'poppi', 'tecovas',
      'clay', 'bigcommerce'], 'E-commerce / Marketplace'),

    # SaaS / Enterprise
    (['saas', 'enterprise', 'software', 'crm', 'erp', 'salesforce',
      'hubspot', 'atlassian', 'servicenow', 'workday', 'gong',
      'storable', 'contentstack', 'manychat', 'dscout', 'ontra',
      'algolia', 'spring health', 'beacons', 'brightwheel', 'nabis',
      'vise', 'duckbill', 'knoetic', 'samsara', 'procore', 'thumbtack',
      'honor', 'juniper square', 'vacasa', 'miro', 'notion'], 'SaaS'),

    # Security
    (['security', 'cyber', 'identity', 'auth', 'threat', 'protect',
      'sentinel', 'hiddenl', 'nightfall', 'eve security', 'verkada',
      'sentilink', 'fingerprint'], 'Security'),

    # Robotics / Hardware / Space
    (['robot', 'hardware', 'device', 'sensor', 'iot', 'space',
      'aerospace', 'defense', 'drone', 'autonomous', 'vehicle',
      'spacex', 'apptronik', 'saronic', 'avride', 'slingshot',
      'colossal', 'formic', 'allen control', 'cesiumastro', 'last energy'], 'Robotics / Hardware'),

    # Real Estate / Proptech
    (['real estate', 'property', 'proptech', 'home', 'housing',
      'mortgage', 'rent', 'ownwell', 'homeward', 'backflip'], 'Real Estate'),

    # VC / PE / Consulting
    (['venture', 'capital', 'partners', 'equity', 'consulting',
      'advisory', 'pear vc', 'amplo', 'maverick', 'serent',
      'vista equity', 'american operator', 'microventures'], 'VC / Consulting'),

    # Education
    (['education', 'learning', 'school', 'academy', 'university',
      'edtech', 'learnlux', 'interplay learning', 'reup education',
      'apprentice'], 'Education'),

    # Energy / Climate
    (['energy', 'solar', 'climate', 'carbon', 'clean', 'sustain',
      'base power', 'david energy'], 'Energy / Climate'),
]


def classify_industry(name: str, domain: str = '') -> str | None:
    """Classify a company into an industry based on name and domain."""
    text = f"{name} {domain}".lower()

    for keywords, industry in INDUSTRY_RULES:
        for kw in keywords:
            if kw in text:
                return industry

    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--export-unknowns', action='store_true',
                        help='Export unclassified companies as JSON for LLM batch classification')
    args = parser.parse_args()

    url = os.environ.get('SUPABASE_URL') or os.environ.get('NEXT_PUBLIC_SUPABASE_URL')
    key = os.environ.get('SUPABASE_SERVICE_KEY') or os.environ.get('SUPABASE_KEY') or os.environ.get('NEXT_PUBLIC_SUPABASE_ANON_KEY')
    if not url or not key:
        print("ERROR: Set SUPABASE_URL and SUPABASE_SERVICE_KEY env vars")
        sys.exit(1)

    sb = create_client(url, key)

    # Fetch all companies
    page_size = 1000
    offset = 0
    companies = []
    while True:
        resp = sb.table('companies').select('id, name, industry').range(offset, offset + page_size - 1).execute()
        if not resp.data:
            break
        companies.extend(resp.data)
        offset += page_size
        if len(resp.data) < page_size:
            break

    print(f"Total companies: {len(companies)}")

    classified = []
    unknowns = []
    already_set = 0
    industry_counts: dict[str, int] = {}

    for co in companies:
        if co.get('industry'):
            already_set += 1
            industry_counts[co['industry']] = industry_counts.get(co['industry'], 0) + 1
            continue

        industry = classify_industry(co['name'])
        if industry:
            classified.append({'id': co['id'], 'name': co['name'], 'industry': industry})
            industry_counts[industry] = industry_counts.get(industry, 0) + 1
        else:
            unknowns.append({'id': co['id'], 'name': co['name']})

    print(f"Already classified: {already_set}")
    print(f"Newly classified: {len(classified)}")
    print(f"Unknown (need manual): {len(unknowns)}")

    print(f"\nIndustry distribution:")
    for ind, count in sorted(industry_counts.items(), key=lambda x: -x[1]):
        print(f"  {ind:25s} {count:4d}")

    if args.export_unknowns:
        out_path = 'reports/unclassified_companies.json'
        with open(out_path, 'w') as f:
            json.dump(unknowns, f, indent=2)
        print(f"\nExported {len(unknowns)} unclassified companies to {out_path}")
        print("Use this with an LLM to batch-classify, then apply with --import-classifications")
        return

    if not args.dry_run and classified:
        updated = 0
        for item in classified:
            sb.table('companies').update({'industry': item['industry']}).eq('id', item['id']).execute()
            updated += 1
            if updated % 50 == 0:
                print(f"  Updated {updated}/{len(classified)}...")
        print(f"\nUpdated {updated} companies")

    if unknowns:
        print(f"\nTop 20 unclassified companies:")
        for co in unknowns[:20]:
            print(f"  {co['name']}")
        if len(unknowns) > 20:
            print(f"  ... and {len(unknowns) - 20} more")
        print(f"\nRun with --export-unknowns to get the full list for LLM classification")


if __name__ == '__main__':
    from dotenv import load_dotenv
    load_dotenv()
    main()
