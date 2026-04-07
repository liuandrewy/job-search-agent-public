#!/usr/bin/env python3
"""Seed source_parameters table with current hardcoded values from the codebase.

This script:
1. Creates the source_parameters table if it doesn't exist
2. Seeds all parameters from the codebase with upsert (idempotent)
3. Prints a summary

Usage:
    python scripts/seed_source_parameters.py
"""

import json
import os
import sys

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

from src.storage.supabase_client import SupabaseClient


# All parameters to seed, extracted from actual codebase values
SEED_DATA = [
    # --- Greenhouse ---
    ('greenhouse', 'enabled', True, 'Enable Greenhouse ATS discovery'),

    # --- Lever ---
    ('lever', 'enabled', True, 'Enable Lever ATS discovery'),

    # --- Ashby ---
    ('ashby', 'enabled', True, 'Enable Ashby ATS discovery'),

    # --- Workday ---
    ('workday', 'enabled', True, 'Enable Workday ATS discovery'),
    ('workday', 'timeout', 15, 'Request timeout in seconds'),
    ('workday', 'page_size', 20, 'Jobs per API request'),

    # --- BuiltIn ---
    ('builtin', 'enabled', True, 'Enable BuiltIn Austin scraper'),
    ('builtin', 'company_discovery_enabled', True, 'Auto-discover companies from BuiltIn listings'),
    ('builtin', 'max_pages', 50, 'Max pages per keyword search'),
    ('builtin', 'request_delay', 1.5, 'Delay between requests in seconds'),
    ('builtin', 'request_timeout', 15, 'Request timeout in seconds'),
    ('builtin', 'base_url', 'https://www.builtinaustin.com', 'Base URL for BuiltIn Austin'),
    ('builtin', 'search_keywords', ['chief', 'strategy', 'operations', 'planning'], 'Keywords for targeted search (each becomes /jobs/search/{kw})'),

    # --- Indeed ---
    ('indeed', 'enabled', False, 'Enable Indeed scraper (requires valid cookies)'),
    ('indeed', 'cookies_json', '', 'Indeed session cookies for authenticated scraping'),
    ('indeed', 'scrape_mode', 'cookies', 'Scraping mode: cookies or playwright'),
    ('indeed', 'request_delay_min', 5, 'Min seconds between requests'),
    ('indeed', 'request_delay_max', 10, 'Max seconds between requests'),
    ('indeed', 'search_queries', [
        "strategy operations",
        "business operations manager",
        "chief of staff",
        "strategic initiatives",
        "operations strategy",
        "bizops",
        "corporate strategy",
        "business strategy manager",
    ], 'Default search query strings'),
    ('indeed', 'location', ['Austin, TX', 'San Francisco, CA', 'New York, NY', 'Seattle, WA'], 'Search locations (list of city/state strings)'),
    ('indeed', 'max_pages_per_query', 2, 'Max pages to scrape per query'),
    ('indeed', 'browser_type', 'chromium', 'Playwright browser type (legacy)'),
    ('indeed', 'headless', True, 'Run browser in headless mode (legacy)'),
    ('indeed', 'fromage', 14, 'Jobs from last N days'),

    # --- Wellfound (CDP scraper) ---
    ('wellfound', 'enabled', True, 'Enable Wellfound CDP scraper'),
    ('wellfound', 'search_paths', [
        # S&O roles — Austin
        '/role/l/strategy-operations/austin',
        '/role/l/operations/austin',
        '/role/l/business-operations/austin',
        '/role/l/chief-of-staff/austin',
        # S&O roles — Remote (US-wide)
        '/role/l/strategy-operations/united-states',
        '/role/l/chief-of-staff/united-states',
        '/role/l/business-operations/united-states',
        # S&O roles — San Francisco
        '/role/l/strategy-operations/san-francisco',
        '/role/l/operations/san-francisco',
        '/role/l/business-operations/san-francisco',
        '/role/l/chief-of-staff/san-francisco',
        # S&O roles — New York
        '/role/l/strategy-operations/new-york',
        '/role/l/operations/new-york',
        '/role/l/business-operations/new-york',
        '/role/l/chief-of-staff/new-york',
        # S&O roles — Seattle
        '/role/l/strategy-operations/seattle',
        '/role/l/operations/seattle',
        '/role/l/business-operations/seattle',
        '/role/l/chief-of-staff/seattle',
        # Agent PM roles — Austin, Remote, SF, NY, Seattle
        '/role/l/product-manager/austin',
        '/role/l/product-manager/united-states',
        '/role/l/product-manager/san-francisco',
        '/role/l/product-manager/new-york',
        '/role/l/product-manager/seattle',
    ], 'Wellfound role/location search paths'),
    ('wellfound', 'max_pages', 20, 'Max pages per search path'),
    ('wellfound', 'request_delay', 3.0, 'Delay between CDP navigations in seconds'),
    ('wellfound', 'request_timeout', 15, 'Request timeout in seconds'),

    # --- YC Discovery ---
    ('yc', 'enabled', True, 'Enable YC company discovery'),
    ('yc', 'staleness_days', 7, 'Skip YC discovery if ran within N days'),
    ('yc', 'location_keywords', ['austin', 'texas', 'tx', 'remote'], 'Location filter keywords'),
    ('yc', 'industry_keywords', [
        'saas', 'enterprise', 'b2b', 'fintech', 'ai', 'artificial intelligence',
        'machine learning', 'analytics', 'data', 'software', 'cloud', 'devtools',
    ], 'Industry filter keywords'),
    ('yc', 'request_delay', 1.5, 'Delay between requests in seconds'),

    # --- Global Filters ---
    ('global_filters', 'local_patterns', ['austin', 'texas'], 'Location patterns that pass immediately'),
    ('global_filters', 'remote_patterns', ['remote', 'anywhere'], 'Remote patterns (pass if not non-US restricted)'),
    ('global_filters', 'non_us_indicators', [
        # Countries & regions
        'canada', 'uk', 'united kingdom', 'germany', 'europe', 'india',
        'apac', 'emea', 'latam', 'brazil', 'mexico', 'australia', 'japan',
        'singapore', 'ireland', 'netherlands', 'france', 'spain', 'italy',
        'poland', 'portugal', 'sweden', 'denmark', 'norway', 'finland',
        'austria', 'switzerland', 'belgium', 'czech', 'romania', 'israel',
        'china', 'korea', 'philippines', 'vietnam', 'thailand', 'malaysia',
        'indonesia', 'new zealand', 'south africa', 'argentina', 'chile',
        'colombia', 'peru', 'costa rica',
        # India cities
        'gurugram', 'gurgaon', 'bangalore', 'bengaluru', 'mumbai',
        'hyderabad', 'pune', 'chennai', 'delhi', 'noida', 'kolkata',
        # Canada cities
        'toronto', 'vancouver', 'montreal', 'calgary', 'ottawa',
        # Europe cities
        'london', 'berlin', 'paris', 'amsterdam', 'dublin', 'munich',
        'zurich', 'stockholm', 'barcelona', 'madrid', 'warsaw', 'lisbon',
        'prague', 'copenhagen', 'helsinki',
        # APAC cities
        'sydney', 'melbourne', 'tokyo', 'seoul', 'shanghai', 'beijing',
        'hong kong', 'taipei',
    ], 'Non-US country/region indicators that disqualify remote jobs'),
    ('global_filters', 'sf_ny_patterns', [
        'san francisco', 'bay area', 'palo alto', 'mountain view', 'menlo park', 'san mateo',
        'south san francisco', 'sunnyvale', 'redwood city', 'san jose', 'oakland', 'berkeley',
        'santa clara', 'san bruno', 'foster city', 'san carlos', 'alameda', 'los gatos',
        'new york', 'nyc', 'brooklyn', 'manhattan',
    ], 'SF/NY location patterns for bucket assignment'),
    ('global_filters', 'excluded_cities', [
        'chicago', 'denver', 'boston', 'los angeles', 'miami', 'atlanta',
        'portland', 'dallas', 'houston', 'san antonio', 'philadelphia', 'washington dc',
        'detroit', 'minneapolis', 'charlotte', 'nashville', 'phoenix', 'san diego',
        'raleigh', 'pittsburgh', 'columbus', 'indianapolis', 'salt lake city',
        # Orange County / SoCal
        'costa mesa', 'irvine', 'newport beach', 'santa ana', 'anaheim',
        'huntington beach', 'fullerton', 'orange', 'tustin', 'mission viejo',
        # LA suburbs
        'long beach', 'santa monica', 'pasadena', 'culver city', 'burbank',
        'glendale', 'torrance', 'el segundo',
        # Other CA
        'sacramento', 'fresno', 'riverside', 'bakersfield', 'stockton', 'modesto',
    ], 'Cities excluded from remote bucket'),
    ('global_filters', 'so_track_keywords', [
        'strategy', 'strategic', 'strat &', 'strat and',
        'bizops', 'biz ops', 'business operations',
        'chief of staff',
        'general manager',
        'special projects', 'business planning',
    ], 'Strategy & Ops search track keywords'),
    ('global_filters', 'pm_track_keywords', [
        'product manager', 'product lead', 'product management',
        'ai agent', 'agent builder', 'agent platform', 'agent ops',
        'ai product', 'llm product', 'ml product',
        'ai operations', 'prompt engineering manager', 'ai program manager',
    ], 'PM / Agent Builder search track keywords'),
    ('global_filters', 'title_exclude_substrings', [
        # Engineering / Technical
        'engineer', 'developer', 'architect', 'designer', 'devops', 'sre', 'qa', 'test',
        'frontend', 'backend', 'full stack', 'fullstack', 'ios', 'android',
        'data scientist', 'data analyst', 'machine learning', 'ml engineer', 'ai engineer',
        'security analyst', 'security engineer', 'cybersecurity',
        'network engineer', 'systems administrator', 'sysadmin', 'dba', 'database administrator',
        'product designer', 'ui/ux', 'ux researcher', 'graphic design', 'visual design',
        'scrum master', 'agile coach',
        # Recruiting / HR / People Ops
        'recruiter', 'recruiting', 'talent acquisition', 'sourcing',
        'people ops', 'people operations', 'hr ops',
        # Sales / BD
        'sales', 'account executive', 'account manager', 'business development', 'bdr', 'sdr',
        # Marketing
        'marketing', 'content', 'seo', 'sem', 'social media', 'copywriter', 'brand',
        # Support / Customer
        'support', 'customer service', 'customer success', 'help desk',
        'community manager', 'community specialist',
        # Legal / Compliance
        'compliance', 'legal', 'counsel', 'paralegal', 'attorney',
        # Finance / Accounting
        'accounting', 'accountant', 'bookkeeper', 'payroll', 'tax',
        # Healthcare
        'nurse', 'physician', 'therapist', 'clinician', 'pharmacist', 'dental',
        # Trades / Manual
        'mechanic', 'technician', 'electrician', 'plumber', 'hvac', 'welder',
        'driver', 'warehouse', 'forklift', 'shipping', 'receiving',
        # Junior / Entry-level / Internship
        'intern', 'internship', 'entry level', 'junior',
        # Seniority / Function mismatch (data-verified 88-100% fail rate)
        'associate', 'coordinator', 'specialist', 'supervisor',
        'analyst', 'executive assistant', 'instructor',
        'construction', 'inventory', 'category manager',
        # Research / Science
        'research', 'researcher', 'scientist',
        # Training / Education
        'training', 'trainer', 'education', 'fluency',
        # Healthcare / Clinical
        'clinical', 'medical',
        # Media / Creative
        'communications', 'creative', 'editor', 'video',
        # Industry-specific
        'manufacturing', 'production', 'real estate', 'insurance', 'loan',
        'supply chain', 'procurement', 'regulatory', 'reliability',
        # Misc function mismatch
        'representative', 'assistant', 'expert', 'demand', 'advanced',
        # Round 2 data-verified excludes (100% fail rate, 2026-03-23)
        # Recruiting
        'sourcer', 'talent partner',
        # Finance
        'controller', 'total rewards',
        # Engineering
        'technical lead', 'tech lead', 'technical writer', 'programmer',
        # Admin / Hourly / Retail
        'office manager', 'shift', 'key holder', 'barista',
        # Education / Counseling
        'tutor', 'teacher', 'career advisor',
        # Marketing
        'paid social', 'paid media', 'campaign manager',
        # Trades / Manufacturing
        'inspector', 'machinist', 'cnc',
        # Security
        'investigator', 'security officer', 'information security',
        # Healthcare
        'psychiatrist', 'radiologist', 'bcba',
        # Legal
        'contracts manager',
        # Procurement
        'buyer',
        # Journalism
        'reporter',
        # Creative
        'artist',
        # Food service
        'cook',
        # Contractor
        '1099',
        # Design
        'design manager', 'art director',
        # Comp / HR
        'rewards', 'hr generalist', 'employee relations',
        # Sales-adjacent
        'territory', 'renewals manager', 'client services',
        # Marketing (specific)
        'media manager', 'product marketer', 'paid search', 'events manager',
        # IT
        'it manager',
        # Misc
        'stylist', 'technologist', 'scheduler', 'navigator',
        'underwriter', 'financial planner', 'dietitian', 'trader',
        # Round 3 data-verified excludes (100% fail rate, 2026-03-23)
        # HR / People
        'business partner', 'people partner', 'hr manager', 'human resources',
        'hris', 'compensation',
        # Sales / Client-facing
        'solutions consultant', 'account director', 'client success',
        'partner success', 'client partner', 'client executive', 'key accounts',
        # Design
        'product design', 'design lead', 'design director',
        # Engineering / Technical
        'technical staff', 'software development', 'security lead',
        # Finance
        'director of finance', 'treasury', 'stock plan', 'actuary',
        # Marketing
        'marketer', 'programmatic', 'media planner',
        # Generic / Non-job listings
        'general application', 'talent pool', 'talent community',
        # Misc
        'workplace manager', 'data science', 'environmental', 'receptionist',
        'risk manager', 'case manager', 'district', 'veterinarian',
        'school', 'ambassador', 'fellowship', 'scientific', 'participant',
        'mentor', 'auditor', 'logistics', 'cto',
        # Round 4 data-verified excludes (2026-03-23)
        # Company-specific spam
        'galleri',
        # Finance / Insurance
        'wealth advisor', 'actuarial', 'quantitative',
        # IT / Admin
        'it administrator', 'information technology', 'office administrator',
        'system administrator', 'salesforce', 'facilities manager',
        # Customer / Sales
        'customer advocacy', 'customer experience', 'growth lead',
        'gtm enablement', 'implementation consultant',
        # Comms / PR
        'public relations',
        # Retail / Manual
        'merchandising', 'handler', 'floor', 'commodity',
        # Engineering
        'swe', 'pcb',
        # Education / Healthcare
        'curriculum', 'pediatrician',
        # HR / Recruiting
        'director of talent', 'benefits manager',
        # Legal / Admin
        'contracts administrator',
        # Misc
        'community lead', 'event manager', 'coach',
        # Round 5 — user-directed excludes (2026-03-23)
        'finance manager', 'program manager', 'project manager',
        # Round 6 — data-verified excludes (2026-04-02, 0% judge fit rate)
        'growth', 'partnerships',
        # Round 7 — align with prefilter (2026-04-03)
        'fp&a',
    ], 'Title substrings to EXCLUDE (pass 1)'),
    ('global_filters', 'title_include_primary', [
        'strategy', 'operations', 'bizops', 'biz ops', 'chief of staff',
        'strategic', 'general manager', 's&o',
        'business operations', 'corporate development', 'corp dev',
        'planning', 'transformation', 'initiatives', 'special projects',
        'head of', 'director of ops', 'vp operations',
        # VC/PE operating roles
        'operating partner', 'portfolio operations', 'portfolio strategy',
        'entrepreneur in residence', 'venture operations', 'value creation',
        # Internal consulting
        'internal consulting', 'strategic programs',
        # Marketplace/Platform
        'pricing strategy',
        # Transformation (extends existing 'transformation')
        'digital transformation', 'business transformation',
        # Innovation & New Ventures
        'new ventures', 'business incubation', 'strategic ventures',
        # M&A adjacent
        'post-merger integration',
        # AI/Agent PM roles
        'ai agent', 'agent builder', 'agent platform', 'agent ops',
        'llm product', 'ml product',
        'ai operations',
        'automation lead', 'head of automation',
        # Product roles
        'product manager', 'product ops', 'product operations',
        # Growth roles — REMOVED 2026-04-02 (0% judge fit, now in exclude list)
        # 'growth ops', 'growth operations', 'head of growth',
        # Consulting-adjacent
        'strategy consultant', 'engagement manager',
        # Rescue from business partner exclude
        'executive business partner',
    ], 'Primary title substrings that MUST be present'),
    ('global_filters', 'title_include_desperate', [
        'product manager', 'product ops', 'product operations',
        'project manager', 'pmo', 'portfolio manager',
        'revenue operations', 'rev ops', 'revops',
        'go-to-market', 'gtm',
        'growth manager', 'growth ops', 'growth operations', 'head of growth',
        'business analyst', 'analytics manager', 'insights manager',
        'fp&a', 'financial planning', 'finance manager',
        'enablement manager', 'business enablement',
    ], 'Desperate title substrings (pass 2b, lower priority)'),
    ('global_filters', 'title_context_excludes', {
        'operations': ['retail', 'warehouse', 'store', 'forklift', 'shipping', 'receiving',
                       'logistics', 'manufacturing', 'plant',
                       'culinary', 'hotel', 'restaurant', 'food', 'hospitality',
                       'brewery', 'brewhouse', 'coffee', 'catering', 'kitchen',
                       'pickup', 'copack', 'production', 'transportation', 'delivery',
                       'facility', 'building', 'janitorial', 'community program', 'school',
                       'people', 'it', 'security', 'marketing',
                       # Role-level context excludes (rescued titles that consistently fail triage)
                       'associate', 'analyst', 'engineer', 'specialist', 'intern',
                       'supervisor', 'data', 'technician', 'coordinator'],
        'program manager': [
            'recruiting', 'university', 'campus', 'talent acquisition', 'training', 'learning',
            'customer support', 'customer success', 'customer service', 'customer experience',
            'compliance', 'marketing'
        ],
        'general manager': ['store', 'retail', 'restaurant', 'hotel', 'property', 'branch',
                             'logistics', 'transportation', 'distribution', 'food', 'beverage',
                             'construction'],
        'head of': ['people', 'hr', 'talent', 'finance', 'accounting',
                    'legal', 'compliance', 'security', 'facilities', 'chaos',
                    'engineering', 'design', 'ai', 'sales', 'content', 'marketing',
                    'internal audit', 'machine learning', 'construction', 'recruiting',
                    'communications', 'customer success', 'support', 'brand',
                    'public relations', 'implementation', 'tax'],
        'strategic': ['account', 'retail partner', 'sourcing', 'buyer',
                      'sales', 'customer', 'success', 'marketing', 'finance', 'regional'],
        'planning': ['engineer', 'software', 'motion', 'financial'],
        # Round 2 context excludes (2026-03-23)
        'growth': ['analytics', 'marketer', 'marketing', 'media'],
        'product manager': ['associate', 'intern'],
    }, 'Context-specific exclusions: if title contains key AND any qualifier, exclude even if rescued'),

    # --- Scoring ---
    ('scoring', 'batch_size', 20, 'Jobs per LLM batch call'),
    ('scoring', 'llm_timeout', 60, 'LLM API timeout in seconds'),
]


DDL_SQL = """
CREATE TABLE IF NOT EXISTS source_parameters (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    source TEXT NOT NULL,
    parameter_key TEXT NOT NULL,
    parameter_value JSONB NOT NULL,
    description TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_by TEXT NOT NULL DEFAULT 'migration',
    CONSTRAINT unique_source_param UNIQUE (source, parameter_key)
);

CREATE INDEX IF NOT EXISTS idx_source_parameters_source ON source_parameters(source);
"""


def ensure_table_exists(db: SupabaseClient) -> bool:
    """Ensure the source_parameters table exists. Returns True if ready."""
    # Attempt 1: Try querying the table
    try:
        db.client.table('source_parameters').select('id').limit(1).execute()
        print("[OK] source_parameters table exists")
        return True
    except Exception as e:
        error_str = str(e)
        if 'source_parameters' not in error_str and 'relation' not in error_str and '42P01' not in error_str:
            # Some other error, table might exist
            print(f"[WARN] Unexpected error checking table: {e}")
            return False
        print("[INFO] Table doesn't exist, attempting to create...")

    # Attempt 2: Try using RPC to run DDL
    try:
        db.client.rpc('exec_sql', {'sql': DDL_SQL}).execute()
        print("[OK] Created table via RPC")
        return True
    except Exception as e:
        print(f"[INFO] RPC approach failed: {e}")

    # Attempt 3: Try psycopg2 with DATABASE_URL
    database_url = os.environ.get('DATABASE_URL')
    if database_url:
        try:
            import psycopg2
            conn = psycopg2.connect(database_url)
            conn.autocommit = True
            with conn.cursor() as cur:
                cur.execute(DDL_SQL)
            conn.close()
            print("[OK] Created table via psycopg2")
            return True
        except ImportError:
            print("[INFO] psycopg2 not installed, trying pip install...")
            try:
                import subprocess
                subprocess.check_call([sys.executable, '-m', 'pip', 'install', 'psycopg2-binary', '-q'])
                import psycopg2
                conn = psycopg2.connect(database_url)
                conn.autocommit = True
                with conn.cursor() as cur:
                    cur.execute(DDL_SQL)
                conn.close()
                print("[OK] Created table via psycopg2 (after install)")
                return True
            except Exception as e2:
                print(f"[INFO] psycopg2 install/connect failed: {e2}")
        except Exception as e:
            print(f"[INFO] psycopg2 connection failed: {e}")

    # Attempt 4: Derive DATABASE_URL from SUPABASE_URL
    supabase_url = os.environ.get('SUPABASE_URL', '')
    if supabase_url and not database_url:
        # Extract project ref from https://xxxxx.supabase.co
        import re
        match = re.match(r'https://([^.]+)\.supabase\.co', supabase_url)
        if match:
            project_ref = match.group(1)
            supabase_key = os.environ.get('SUPABASE_SERVICE_KEY', '')
            derived_url = f"postgresql://postgres.{project_ref}:{supabase_key}@aws-0-us-east-1.pooler.supabase.com:6543/postgres"
            try:
                import psycopg2
                conn = psycopg2.connect(derived_url)
                conn.autocommit = True
                with conn.cursor() as cur:
                    cur.execute(DDL_SQL)
                conn.close()
                print("[OK] Created table via derived Supabase connection")
                return True
            except Exception as e:
                print(f"[INFO] Derived connection failed: {e}")

    # Last resort: Print SQL for manual execution
    print("\n" + "=" * 60)
    print("MANUAL STEP REQUIRED")
    print("=" * 60)
    print("Could not auto-create the table. Please run this SQL in your")
    print("Supabase SQL Editor (https://supabase.com/dashboard):\n")
    print(DDL_SQL)
    print("=" * 60)
    print("\nThen re-run this script to seed the data.")
    return False


def seed_parameters(db: SupabaseClient) -> int:
    """Seed all parameters using upsert. Returns count of rows upserted."""
    count = 0
    sources = set()

    for source, key, value, description in SEED_DATA:
        try:
            row = {
                'source': source,
                'parameter_key': key,
                'parameter_value': value,
                'description': description,
                'updated_by': 'seed_script',
            }

            db.client.table('source_parameters').upsert(
                row,
                on_conflict='source,parameter_key'
            ).execute()

            count += 1
            sources.add(source)

        except Exception as e:
            print(f"[ERROR] Failed to seed {source}.{key}: {e}")

    return count, len(sources)


def main():
    print("Source Parameters Seed Script")
    print("=" * 40)

    db = SupabaseClient()

    # Step 1: Ensure table exists
    if not ensure_table_exists(db):
        sys.exit(1)

    # Step 2: Seed all parameters
    print("\nSeeding parameters...")
    count, num_sources = seed_parameters(db)

    print(f"\nSeeded {count} parameters across {num_sources} sources")


if __name__ == '__main__':
    main()
