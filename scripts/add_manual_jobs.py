#!/usr/bin/env python3
"""Add manually discovered jobs from A&M, DoorDash, and LinkedIn to the database."""

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.storage.supabase_client import SupabaseClient


def main():
    client = SupabaseClient()

    # ── 1. Upsert companies ──────────────────────────────────────────────
    print("=== Upserting companies ===")

    am_company = client.upsert_company({
        'name': 'Alvarez & Marsal',
        'ats_provider': 'manual',
        'ats_token': 'alvarezandmarsal',
        'careers_url': 'https://careers.alvarezandmarsal.com/',
        'is_active': True,
    })
    print(f"  Alvarez & Marsal: {am_company['id']}")

    linkedin_company = client.upsert_company({
        'name': 'LinkedIn',
        'ats_provider': 'smartrecruiters',
        'ats_token': 'LinkedIn3',
        'careers_url': 'https://careers.linkedin.com/',
        'is_active': True,
    })
    print(f"  LinkedIn: {linkedin_company['id']}")

    # DoorDash already exists (greenhouse/doordashusa)
    doordash_id = '33d0f545-03ef-4c36-a627-aef9c347a147'
    print(f"  DoorDash: {doordash_id} (existing)")

    # ── 2. A&M logistics/supply chain consulting jobs ────────────────────
    print("\n=== Adding Alvarez & Marsal jobs ===")
    am_jobs = [
        {
            'canonical_url': 'https://careers.alvarezandmarsal.com/jobs/16442776-pepi-senior-associate-supply-chain-distribution-and-logistics-open-to-all-us-locations',
            'title': 'PEPI Senior Associate, Supply Chain - Distribution & Logistics',
            'company_name': 'Alvarez & Marsal',
            'company_id': am_company['id'],
            'source': 'manual',
            'location': 'Open to all US locations',
            'is_remote': False,
            'employment_type': 'Full-time',
            'salary_min': 100000,
            'salary_max': 170000,
            'salary_currency': 'USD',
            'description_snippet': 'Assess client supply chains end-to-end (manufacturing, distribution, product flow, costs). Develop transformation plans for transportation, freight optimization, warehousing & distribution. 4-7+ years consulting or industry experience in supply chain/distribution/logistics.',
            'department': 'PEPI - Supply Chain & Procurement',
            'passes_title_filter': True,
            'role_tier': 'primary',
            'location_bucket': 'other_us',
            'search_track': 'operations',
        },
        {
            'canonical_url': 'https://careers.alvarezandmarsal.com/jobs/16442782-pepi-manager-supply-chain-distribution-and-logistics-open-to-all-us-locations',
            'title': 'PEPI Manager, Supply Chain - Distribution & Logistics',
            'company_name': 'Alvarez & Marsal',
            'company_id': am_company['id'],
            'source': 'manual',
            'location': 'Open to all US locations',
            'is_remote': False,
            'employment_type': 'Full-time',
            'salary_min': 125000,
            'salary_max': 190000,
            'salary_currency': 'USD',
            'description_snippet': 'Lead supply chain distribution & logistics consulting engagements for PE portfolio companies. Drive transformation plans for transportation, warehousing, and distribution networks.',
            'department': 'PEPI - Supply Chain & Procurement',
            'passes_title_filter': True,
            'role_tier': 'primary',
            'location_bucket': 'other_us',
            'search_track': 'operations',
        },
        {
            'canonical_url': 'https://careers.alvarezandmarsal.com/jobs/16442654-director-supply-chain-distribution-and-logistics-open-to-all-us-locations',
            'title': 'PEPI Director, Supply Chain - Distribution & Logistics',
            'company_name': 'Alvarez & Marsal',
            'company_id': am_company['id'],
            'source': 'manual',
            'location': 'Open to all US locations',
            'is_remote': False,
            'employment_type': 'Full-time',
            'description_snippet': 'Direct supply chain distribution & logistics practice for PE portfolio companies. Lead end-to-end supply chain assessments, develop EBITDA and working capital improvement opportunities.',
            'department': 'PEPI - Supply Chain & Procurement',
            'passes_title_filter': True,
            'role_tier': 'primary',
            'location_bucket': 'other_us',
            'search_track': 'operations',
        },
        {
            'canonical_url': 'https://careers.alvarezandmarsal.com/jobs/16454023-pepi-manager-supply-chain-procurement-and-sourcing-open-to-all-us-locations',
            'title': 'PEPI Manager, Supply Chain - Procurement & Sourcing',
            'company_name': 'Alvarez & Marsal',
            'company_id': am_company['id'],
            'source': 'manual',
            'location': 'Open to all US locations',
            'is_remote': False,
            'employment_type': 'Full-time',
            'salary_min': 125000,
            'salary_max': 190000,
            'salary_currency': 'USD',
            'description_snippet': 'Lead procurement and strategic sourcing engagements. Total cost of ownership analysis, supplier management, and sourcing transformation for PE-backed companies.',
            'department': 'PEPI - Supply Chain & Procurement',
            'passes_title_filter': True,
            'role_tier': 'primary',
            'location_bucket': 'other_us',
            'search_track': 'operations',
        },
        {
            'canonical_url': 'https://careers.alvarezandmarsal.com/jobs/16453516-pepi-senior-associate-supply-chain-procurement-and-sourcing-open-to-all-us-locations',
            'title': 'PEPI Senior Associate, Supply Chain - Procurement & Sourcing',
            'company_name': 'Alvarez & Marsal',
            'company_id': am_company['id'],
            'source': 'manual',
            'location': 'Open to all US locations',
            'is_remote': False,
            'employment_type': 'Full-time',
            'salary_min': 100000,
            'salary_max': 170000,
            'salary_currency': 'USD',
            'description_snippet': 'Strategic sourcing and procurement consulting. Analyze spend, identify savings opportunities, and implement sourcing strategies for PE portfolio companies.',
            'department': 'PEPI - Supply Chain & Procurement',
            'passes_title_filter': True,
            'role_tier': 'primary',
            'location_bucket': 'other_us',
            'search_track': 'operations',
        },
        {
            'canonical_url': 'https://careers.alvarezandmarsal.com/jobs/15286470-pepi-senior-associate-operations-and-manufacturing-open-to-all-us-locations',
            'title': 'PEPI Senior Associate, Operations & Manufacturing',
            'company_name': 'Alvarez & Marsal',
            'company_id': am_company['id'],
            'source': 'manual',
            'location': 'Open to all US locations',
            'is_remote': False,
            'employment_type': 'Full-time',
            'salary_min': 100000,
            'salary_max': 170000,
            'salary_currency': 'USD',
            'description_snippet': 'Assess target manufacturing and distribution operations — org design, production capacity, efficiency, quality, planning, warehousing, and team capability. 4-7+ years experience.',
            'department': 'PEPI - Operations',
            'passes_title_filter': True,
            'role_tier': 'primary',
            'location_bucket': 'other_us',
            'search_track': 'operations',
        },
        {
            'canonical_url': 'https://careers.alvarezandmarsal.com/jobs/16862217-pepi-director-operations-and-manufacturing-open-to-all-us-locations',
            'title': 'PEPI Director, Operations & Manufacturing',
            'company_name': 'Alvarez & Marsal',
            'company_id': am_company['id'],
            'source': 'manual',
            'location': 'Open to all US locations',
            'is_remote': False,
            'employment_type': 'Full-time',
            'description_snippet': 'Direct operations and manufacturing practice. Lead comprehensive assessments of manufacturing/distribution operations for PE-backed companies. Org design, production efficiency, capacity planning.',
            'department': 'PEPI - Operations',
            'passes_title_filter': True,
            'role_tier': 'primary',
            'location_bucket': 'other_us',
            'search_track': 'operations',
        },
    ]

    for job in am_jobs:
        result = client.upsert_job(job)
        print(f"  + {result['title']}")

    # ── 3. DoorDash S&O jobs ─────────────────────────────────────────────
    print("\n=== Adding DoorDash jobs ===")
    dd_jobs = [
        {
            'canonical_url': 'https://careersatdoordash.com/jobs/director-gm-dashpass-strategy-operations/7378989/',
            'title': 'Director / GM, DashPass Strategy & Operations',
            'company_name': 'DoorDash',
            'company_id': doordash_id,
            'source': 'manual',
            'location': 'Austin, TX',
            'is_remote': False,
            'employment_type': 'Full-time',
            'salary_min': 197000,
            'salary_max': 290000,
            'salary_currency': 'USD',
            'salary_text': '$197K-$290K base + equity',
            'description_snippet': 'Lead DashPass strategy and operations. Drive growth of DoorDash subscription product. Director/GM level role in Austin.',
            'department': 'Strategy & Operations',
            'external_id': '7378989',
            'passes_title_filter': True,
            'role_tier': 'primary',
            'location_bucket': 'austin',
            'search_track': 'strategy',
        },
        {
            'canonical_url': 'https://careersatdoordash.com/jobs/director-strategy-operations-corporate-catering/6218329/',
            'title': 'Director, Strategy & Operations, Corporate Catering',
            'company_name': 'DoorDash',
            'company_id': doordash_id,
            'source': 'manual',
            'location': 'San Francisco, CA; New York, NY; Seattle, WA; Austin, TX',
            'is_remote': False,
            'employment_type': 'Full-time',
            'description_snippet': 'Lead strategy and operations for DoorDash corporate catering business. Multiple locations including Austin.',
            'department': 'Strategy & Operations',
            'external_id': '6218329',
            'passes_title_filter': True,
            'role_tier': 'primary',
            'location_bucket': 'austin',
            'search_track': 'strategy',
        },
        {
            'canonical_url': 'https://careers.doordash.com/jobs/senior-manager-strategy-operations-consumer/6229974/',
            'title': 'Senior Manager, Strategy & Operations (Consumer)',
            'company_name': 'DoorDash',
            'company_id': doordash_id,
            'source': 'manual',
            'location': 'San Francisco, CA; Seattle, WA; Austin, TX; Remote',
            'is_remote': True,
            'employment_type': 'Full-time',
            'salary_text': '$245K-$402K total comp',
            'description_snippet': 'Senior Manager in Consumer S&O. Drive strategy for DoorDash consumer products. Available in Austin and remote.',
            'department': 'Strategy & Operations',
            'external_id': '6229974',
            'passes_title_filter': True,
            'role_tier': 'primary',
            'location_bucket': 'austin',
            'search_track': 'strategy',
        },
        {
            'canonical_url': 'https://careersatdoordash.com/jobs/senior-manager-strategic-growth---strategy-operations/6702001',
            'title': 'Senior Manager, Strategic Growth - Strategy & Operations',
            'company_name': 'DoorDash',
            'company_id': doordash_id,
            'source': 'manual',
            'location': 'Austin, TX',
            'is_remote': False,
            'employment_type': 'Full-time',
            'description_snippet': 'Lead strategic growth initiatives within S&O. 9+ years experience required. Based in Austin.',
            'department': 'Strategy & Operations',
            'external_id': '6702001',
            'passes_title_filter': True,
            'role_tier': 'primary',
            'location_bucket': 'austin',
            'search_track': 'strategy',
        },
        {
            'canonical_url': 'https://careersatdoordash.com/jobs/analyst-sales-strategy-operations/7514724/',
            'title': 'Analyst, Sales Strategy & Operations',
            'company_name': 'DoorDash',
            'company_id': doordash_id,
            'source': 'manual',
            'location': 'San Francisco, CA; Austin, TX; Atlanta, GA; Chicago, IL',
            'is_remote': False,
            'employment_type': 'Full-time',
            'description_snippet': 'Sales strategy & operations analyst. Drive data-informed decisions for DoorDash sales org. Multiple locations including Austin.',
            'department': 'Strategy & Operations',
            'external_id': '7514724',
            'passes_title_filter': True,
            'role_tier': 'primary',
            'location_bucket': 'austin',
            'search_track': 'strategy',
        },
        {
            'canonical_url': 'https://careersatdoordash.com/jobs/senior-associate-strategy-operations/6805879/',
            'title': 'Senior Associate, Strategy & Operations',
            'company_name': 'DoorDash',
            'company_id': doordash_id,
            'source': 'manual',
            'location': 'Multiple US locations',
            'is_remote': False,
            'employment_type': 'Full-time',
            'description_snippet': 'Senior Associate in DoorDash S&O. Core strategy and operations role supporting DoorDash business initiatives.',
            'department': 'Strategy & Operations',
            'external_id': '6805879',
            'passes_title_filter': True,
            'role_tier': 'primary',
            'location_bucket': 'other_us',
            'search_track': 'strategy',
        },
        {
            'canonical_url': 'https://careersatdoordash.com/jobs/senior-associate-dashmart---growth-strategy-operations/7185029/',
            'title': 'Senior Associate, DashMart - Growth Strategy & Operations',
            'company_name': 'DoorDash',
            'company_id': doordash_id,
            'source': 'manual',
            'location': 'Multiple US locations',
            'is_remote': False,
            'employment_type': 'Full-time',
            'description_snippet': 'Drive growth strategy and operations for DashMart, DoorDash convenience/grocery delivery vertical.',
            'department': 'Strategy & Operations',
            'external_id': '7185029',
            'passes_title_filter': True,
            'role_tier': 'primary',
            'location_bucket': 'other_us',
            'search_track': 'strategy',
        },
        {
            'canonical_url': 'https://careersatdoordash.com/jobs/senior-manager-new-verticals---international-growth-strategy-operations/7543232/',
            'title': 'Senior Manager, New Verticals - International Growth Strategy & Operations',
            'company_name': 'DoorDash',
            'company_id': doordash_id,
            'source': 'manual',
            'location': 'San Francisco, CA; New York, NY',
            'is_remote': False,
            'employment_type': 'Full-time',
            'description_snippet': 'Lead international growth S&O for DoorDash new verticals. Define market entry strategies and scale operations.',
            'department': 'Strategy & Operations',
            'external_id': '7543232',
            'passes_title_filter': True,
            'role_tier': 'primary',
            'location_bucket': 'other_us',
            'search_track': 'strategy',
        },
    ]

    for job in dd_jobs:
        result = client.upsert_job(job)
        print(f"  + {result['title']}")

    # ── 4. LinkedIn BizOps jobs ──────────────────────────────────────────
    print("\n=== Adding LinkedIn jobs ===")
    li_jobs = [
        {
            'canonical_url': 'https://jobs.smartrecruiters.com/LinkedIn3/744000022630752-business-operations-senior-associate-consumer-growth-product-',
            'title': 'Business Operations, Senior Associate - Consumer Growth (Product)',
            'company_name': 'LinkedIn',
            'company_id': linkedin_company['id'],
            'source': 'manual',
            'location': 'San Francisco, CA',
            'is_remote': False,
            'employment_type': 'Full-time',
            'description_snippet': 'Product BizOps role partnering with PMs on consumer growth analytics and A/B tests. Hybrid in SF.',
            'department': 'Business Operations',
            'passes_title_filter': True,
            'role_tier': 'primary',
            'location_bucket': 'other_us',
            'search_track': 'strategy',
        },
        {
            'canonical_url': 'https://jobs.smartrecruiters.com/LinkedIn3/744000022614795-business-operations-senior-associate-linkedin-talent-solutions-job-marketplace-',
            'title': 'Business Operations, Senior Associate - Talent Solutions (Job Marketplace)',
            'company_name': 'LinkedIn',
            'company_id': linkedin_company['id'],
            'source': 'manual',
            'location': 'San Francisco, CA',
            'is_remote': False,
            'employment_type': 'Full-time',
            'salary_min': 96000,
            'salary_max': 156000,
            'salary_currency': 'USD',
            'description_snippet': 'BizOps for LinkedIn Talent Solutions / Job Marketplace. Analytics, strategy, and operations for LinkedIn core product.',
            'department': 'Business Operations',
            'passes_title_filter': True,
            'role_tier': 'primary',
            'location_bucket': 'other_us',
            'search_track': 'strategy',
        },
        {
            'canonical_url': 'https://www.linkedin.com/jobs/view/4059290199',
            'title': 'Business Operations, Senior Associate - Consumer Product (Flagship Experience)',
            'company_name': 'LinkedIn',
            'company_id': linkedin_company['id'],
            'source': 'manual',
            'location': 'Mountain View, CA',
            'is_remote': False,
            'employment_type': 'Full-time',
            'description_snippet': 'BizOps for LinkedIn flagship consumer product experience. Drive product strategy through data analysis and cross-functional collaboration.',
            'department': 'Business Operations',
            'passes_title_filter': True,
            'role_tier': 'primary',
            'location_bucket': 'other_us',
            'search_track': 'strategy',
        },
        {
            'canonical_url': 'https://www.linkedin.com/jobs/view/2893564155',
            'title': 'Business Operations, Senior Associate - Consumer Forecasting & Analytics',
            'company_name': 'LinkedIn',
            'company_id': linkedin_company['id'],
            'source': 'manual',
            'location': 'San Francisco, CA',
            'is_remote': False,
            'employment_type': 'Full-time',
            'description_snippet': 'Consumer forecasting and analytics BizOps role. Build models and drive data-informed decisions for LinkedIn consumer products.',
            'department': 'Business Operations',
            'passes_title_filter': True,
            'role_tier': 'primary',
            'location_bucket': 'other_us',
            'search_track': 'strategy',
        },
    ]

    for job in li_jobs:
        result = client.upsert_job(job)
        print(f"  + {result['title']}")

    # ── Dedup newly inserted jobs ────────────────────────────────────────
    all_jobs = am_jobs + dd_jobs + li_jobs
    pairs = [(j['title'], j['company_name']) for j in all_jobs]
    marked = client.mark_title_duplicates(pairs)
    print(f"\n=== Dedup: marked {marked} duplicate(s) ===")

    # ── Summary ──────────────────────────────────────────────────────────
    total = len(all_jobs)
    print(f"\n=== Done: {total} jobs added/updated ===")
    print(f"  Alvarez & Marsal: {len(am_jobs)} logistics/consulting jobs")
    print(f"  DoorDash: {len(dd_jobs)} S&O jobs")
    print(f"  LinkedIn: {len(li_jobs)} BizOps jobs")


if __name__ == '__main__':
    main()
