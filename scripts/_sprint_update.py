import json

with open('reports/discovery_sprint_2026-03-19_seattle.json') as f:
    results = json.load(f)

seen_keys = set()
for c in results['companies']:
    key = (c.get('ats_provider',''), c.get('ats_token',''), c.get('name',''))
    seen_keys.add(key)

new_companies = [
    # Round 2: Regional Tech
    {
        'name': 'T-Mobile',
        'ats_provider': 'custom',
        'ats_token': None,
        'careers_url': 'https://careers.t-mobile.com/corporate-jobs',
        'already_tracked': False,
        'verified': True,
        'source_round': 'round_2_round_5',
        'notes': 'Custom ATS. Bellevue HQ. LIVE roles: Corporate Strategy Manager, Sr Corporate Strategy Manager - internal consulting team. All GH/Lever/Ashby tokens 404.',
        'matching_jobs': [
            {'title': 'Corporate Strategy Manager', 'location': 'Bellevue, WA', 'url': 'https://careers.t-mobile.com/corporate-strategy-manager/job/CC21DCBDFFEB30902D25DFA8EAB896C6', 'location_bucket': 'seattle'},
            {'title': 'Sr Corporate Strategy Manager', 'location': 'Bellevue, WA', 'url': 'https://careers.t-mobile.com/sr-corporate-strategy-manager/job/4DD18733965A368BBFFB5D35AFF94575', 'location_bucket': 'seattle'},
            {'title': 'Corporate Strategy Managers (multiple)', 'location': 'Bellevue, WA', 'url': 'https://careers.t-mobile.com/corporate-strategy-managers/job/482D3D6B7BC38D42F6039FA917F68730', 'location_bucket': 'seattle'},
        ]
    },
    {
        'name': 'Remitly',
        'ats_provider': 'workday',
        'ats_token': 'remitly.wd5.myworkdayjobs.com/Remitly_Careers',
        'careers_url': 'https://careers.remitly.com/',
        'already_tracked': False,
        'verified': True,
        'source_round': 'round_2_round_5',
        'notes': 'Workday ATS. Seattle HQ fintech. LIVE: Principal Business Manager (Seattle, requires Spanish). Not in companies DB.',
        'matching_jobs': [
            {'title': 'Principal Business Manager', 'location': 'Seattle, WA', 'url': 'https://careers.remitly.com/job/22814221/principal-business-manager-seattle-wa/', 'location_bucket': 'seattle'},
        ]
    },
    {
        'name': 'CommerceIQ',
        'ats_provider': 'greenhouse',
        'ats_token': 'commerceiq',
        'careers_url': 'https://boards.greenhouse.io/commerceiq',
        'already_tracked': False,
        'verified': True,
        'source_round': 'round_3',
        'notes': 'Madrona portfolio. Retail ecommerce AI. 23 jobs. No Seattle S&O roles currently - Mountain View CA / Bengaluru / London. Low immediate value for Seattle.',
        'matching_jobs': []
    },
    {
        'name': 'AMD',
        'ats_provider': 'custom',
        'ats_token': None,
        'careers_url': 'https://jobs.amd.com/',
        'already_tracked': False,
        'verified': True,
        'source_round': 'round_4',
        'notes': 'Custom ATS. Director/Chief of Staff - Global Cluster Engineering posted on chiefofstaff.network 3/5/26. Seattle, WA or Austin, TX. Large company 10001+. Director-level CoS.',
        'matching_jobs': [
            {'title': 'Director/Chief of Staff - Global Cluster Engineering', 'location': 'Seattle, WA or Austin, TX', 'url': 'https://www.chiefofstaff.network/jobs/directorchief-of-staff-global-cluster-engineering-amd-kbv', 'location_bucket': 'seattle'},
        ]
    },
    {
        'name': 'Meta',
        'ats_provider': 'custom',
        'ats_token': None,
        'careers_url': 'https://www.metacareers.com/locations/seattle/',
        'already_tracked': False,
        'verified': True,
        'source_round': 'round_5',
        'notes': 'Custom ATS metacareers.com. Anti-bot site. Multiple S&O roles: Strategy & Operations Manager Strategic Initiatives (Reality Labs), Business Operations Manager, Business Operations Analytics Lead. Seattle office active.',
        'matching_jobs': [
            {'title': 'Strategy & Operations Manager, Strategic Initiatives', 'location': 'Meta - Seattle', 'url': 'https://www.metacareers.com/profile/job_details/740413242477928', 'location_bucket': 'seattle'},
            {'title': 'Business Operations Manager', 'location': 'Meta offices', 'url': 'https://www.metacareers.com/jobs/2172006483212255', 'location_bucket': 'seattle'},
            {'title': 'Business Operations Analytics Lead', 'location': 'Meta offices', 'url': 'https://www.metacareers.com/jobs/1545172729478029/', 'location_bucket': 'seattle'},
        ]
    },
    {
        'name': 'Google',
        'ats_provider': 'custom',
        'ats_token': None,
        'careers_url': 'https://careers.google.com/locations/seattle-kirkland-bellevue-redmond/',
        'already_tracked': False,
        'verified': True,
        'source_round': 'round_5',
        'notes': 'Custom ATS careers.google.com. Anti-bot. CoS Strategy & Operations Marketing Operations and CoS Global Business Strategy & Operations found for Seattle/Kirkland area.',
        'matching_jobs': [
            {'title': 'Chief of Staff, Strategy and Operations, Marketing Operations', 'location': 'Kirkland/Seattle, WA', 'url': 'https://careers.google.com/jobs/results/144070379770389190/', 'location_bucket': 'seattle'},
            {'title': 'Chief of Staff, Global Business Strategy and Operations', 'location': 'Kirkland/Seattle, WA', 'url': 'https://careers.google.com/jobs/results/113709129958073030-chief-of-staff/', 'location_bucket': 'seattle'},
        ]
    },
    {
        'name': 'Amazon',
        'ats_provider': 'custom',
        'ats_token': None,
        'careers_url': 'https://amazon.jobs',
        'already_tracked': False,
        'verified': True,
        'source_round': 'round_5',
        'notes': 'Custom ATS amazon.jobs. Anti-bot site. Sr Program Manager BizOps Strategy AWS Support Business Operations confirmed active. Amazon Leo AI org Bellevue also hiring S&O. Must use search not direct page fetches.',
        'matching_jobs': [
            {'title': 'Sr. Program Manager, BizOps Strategy, AWS Support Business Operations', 'location': 'Seattle/Bellevue, WA', 'url': 'https://www.amazon.jobs/en/jobs/2752320/sr-program-manager-bizops-strategy-aws-support-business-operations', 'location_bucket': 'seattle'},
        ]
    },
    {
        'name': 'Expedia Group',
        'ats_provider': 'workday',
        'ats_token': 'expedia.wd108.myworkdayjobs.com',
        'careers_url': 'https://careers.expediagroup.com/',
        'already_tracked': False,
        'verified': True,
        'source_round': 'round_5',
        'notes': 'Workday ATS. Seattle HQ. Director Strategy & Operations Excellence (R-96866) found but postingAvailable: false (closed). All GH/Lever/Ashby tokens 404. Not in companies DB. Watch Workday board.',
        'matching_jobs': []
    },
]

for c in new_companies:
    key = (c.get('ats_provider',''), c.get('ats_token','') or '', c.get('name',''))
    if key not in seen_keys:
        results['companies'].append(c)
        seen_keys.add(key)

with open('reports/discovery_sprint_2026-03-19_seattle.json', 'w') as f:
    json.dump(results, f, indent=2)

print(f'Results JSON updated. Total companies: {len(results["companies"])}')
