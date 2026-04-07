"""Pytest fixtures for job search agent tests."""

import time

import pytest
from unittest.mock import MagicMock, patch
from datetime import datetime, timezone

# ---------------------------------------------------------------------------
# Pre-seed source_parameters cache BEFORE any test module imports filters.py.
# filters.py evaluates module-level constants at import time via _require_param(),
# which will raise RuntimeError if the cache is empty. This runs at conftest
# import time (before test collection), so filters.py finds the cache ready.
# Values must match scripts/seed_source_parameters.py SEED_DATA.
# ---------------------------------------------------------------------------
from src.utils.source_parameters import _cache

_cache['global_filters'] = {
    'data': {
        'local_patterns': ['austin', 'texas'],
        'remote_patterns': ['remote', 'anywhere'],
        'non_us_indicators': [
            'canada', 'uk', 'united kingdom', 'germany', 'europe', 'india',
            'apac', 'emea', 'latam', 'brazil', 'mexico', 'australia', 'japan',
            'singapore', 'ireland', 'netherlands', 'france', 'spain', 'italy',
            'poland', 'portugal', 'sweden', 'denmark', 'norway', 'finland',
            'austria', 'switzerland', 'belgium', 'czech', 'romania', 'israel',
            'china', 'korea', 'philippines', 'vietnam', 'thailand', 'malaysia',
            'indonesia', 'new zealand', 'south africa', 'argentina', 'chile',
            'colombia', 'peru', 'costa rica',
        ],
        'sf_ny_patterns': [
            'san francisco', 'bay area', 'palo alto', 'mountain view', 'menlo park', 'san mateo',
            'south san francisco', 'sunnyvale', 'redwood city', 'san jose', 'oakland', 'berkeley',
            'new york', 'nyc', 'brooklyn', 'manhattan',
        ],
        'excluded_cities': [
            'chicago', 'denver', 'boston', 'los angeles', 'miami', 'atlanta',
            'portland', 'dallas', 'houston', 'san antonio', 'philadelphia', 'washington dc',
            'detroit', 'minneapolis', 'charlotte', 'nashville', 'phoenix', 'san diego',
            'raleigh', 'pittsburgh', 'columbus', 'indianapolis', 'salt lake city',
        ],
        'so_track_keywords': [
            'strategy', 'strategic', 'strat &', 'strat and',
            'bizops', 'biz ops', 'business operations',
            'chief of staff',
            'general manager',
            'special projects', 'business planning',
        ],
        'pm_track_keywords': [
            'product manager', 'product lead', 'product management',
            'ai agent', 'agent builder', 'agent platform', 'agent ops',
            'ai product', 'llm product', 'ml product',
            'ai operations', 'prompt engineering manager', 'ai program manager',
        ],
        'title_exclude_substrings': [
            'engineer', 'developer', 'architect', 'designer', 'devops', 'sre', 'qa', 'test',
            'frontend', 'backend', 'full stack', 'fullstack', 'ios', 'android',
            'data scientist', 'data analyst', 'machine learning', 'ml engineer', 'ai engineer',
            'security analyst', 'security engineer', 'cybersecurity',
            'network engineer', 'systems administrator', 'sysadmin', 'dba', 'database administrator',
            'product designer', 'ui/ux', 'ux researcher', 'graphic design', 'visual design',
            'scrum master', 'agile coach',
            'recruiter', 'recruiting', 'talent acquisition', 'sourcing',
            'people ops', 'people operations', 'hr ops',
            'sales', 'account executive', 'account manager', 'business development', 'bdr', 'sdr',
            'marketing', 'content', 'seo', 'sem', 'social media', 'copywriter', 'brand',
            'support', 'customer service', 'customer success', 'help desk',
            'community manager', 'community specialist',
            'compliance', 'legal', 'counsel', 'paralegal', 'attorney',
            'accounting', 'accountant', 'bookkeeper', 'payroll', 'tax',
            'nurse', 'physician', 'therapist', 'clinician', 'pharmacist', 'dental',
            'mechanic', 'technician', 'electrician', 'plumber', 'hvac', 'welder',
            'driver', 'warehouse', 'forklift', 'shipping', 'receiving',
            'intern', 'internship', 'entry level', 'junior',
        ],
        'title_include_primary': [
            'strategy', 'operations', 'bizops', 'biz ops', 'chief of staff',
            'strategic', 'general manager', 'gm', 'program manager',
            'business operations', 'corporate development', 'corp dev',
            'planning', 'transformation', 'initiatives', 'special projects',
            'head of', 'director of ops', 'vp operations',
            'operating partner', 'portfolio operations', 'portfolio strategy',
            'entrepreneur in residence', 'venture operations', 'value creation',
            'internal consulting', 'strategic programs',
            'pricing strategy',
            'digital transformation', 'business transformation',
            'new ventures', 'business incubation', 'strategic ventures',
            'post-merger integration',
            'ai agent', 'agent builder', 'agent platform', 'agent ops',
            'ai product', 'llm product', 'ml product',
            'ai operations',
            'automation manager', 'automation lead', 'head of automation',
            'product manager', 'product ops', 'product operations',
            'growth manager', 'growth ops', 'growth operations', 'head of growth',
            'strategy consultant', 'engagement manager',
        ],
        'title_context_excludes': {
            'operations': ['retail', 'warehouse', 'store', 'forklift', 'shipping', 'receiving',
                           'logistics', 'manufacturing', 'plant',
                           'culinary', 'hotel', 'restaurant', 'food', 'hospitality',
                           'brewery', 'brewhouse', 'coffee', 'catering', 'kitchen',
                           'pickup', 'copack', 'production', 'transportation', 'delivery',
                           'facility', 'building', 'janitorial', 'community program', 'school'],
            'program manager': [
                'recruiting', 'university', 'campus', 'talent acquisition', 'training', 'learning',
                'customer support', 'customer success', 'customer service', 'customer experience'
            ],
            'general manager': ['store', 'retail', 'restaurant', 'hotel', 'property', 'branch',
                                 'logistics', 'transportation', 'distribution', 'food', 'beverage',
                                 'construction'],
            'head of': ['people', 'hr', 'talent', 'finance', 'accounting',
                        'legal', 'compliance', 'security', 'facilities', 'chaos'],
            'strategic': ['account', 'retail partner', 'sourcing', 'buyer'],
        },
    },
    'fetched_at': time.time() + 999999,  # never expires during test run
}


@pytest.fixture
def sample_job():
    """Sample job data for testing."""
    return {
        'id': 'job-123',
        'title': 'Strategy & Operations Manager',
        'company_name': 'Acme Corp',
        'location': 'Austin, TX',
        'description_snippet': 'We are looking for a Strategy & Operations Manager to join our team...',
        'apply_url': 'https://boards.greenhouse.io/acme/jobs/123',
        'canonical_url': 'https://boards.greenhouse.io/acme/jobs/123',
        'source': 'greenhouse_api',
        'external_id': '123',
        'posted_at': '2024-01-15T00:00:00Z'
    }


@pytest.fixture
def sample_jobs():
    """List of sample jobs for testing."""
    return [
        {
            'title': 'Chief of Staff',
            'company_name': 'TechCo',
            'apply_url': 'https://jobs.lever.co/techco/abc123',
            'source': 'lever_api',
            'snippet': 'Strategic role supporting the CEO...'
        },
        {
            'title': 'BizOps Manager',
            'company_name': 'StartupXYZ',
            'apply_url': 'https://boards.greenhouse.io/startupxyz/jobs/456',
            'source': 'greenhouse_api',
            'snippet': 'Own critical business operations...'
        },
        {
            'title': 'Software Engineer',
            'company_name': 'DevShop',
            'apply_url': 'https://jobs.ashbyhq.com/devshop/789',
            'source': 'ashby_api',
            'snippet': 'Build scalable systems...'
        }
    ]


@pytest.fixture
def sample_company():
    """Sample company data for testing."""
    return {
        'id': 'company-123',
        'name': 'Acme Corp',
        'ats_provider': 'greenhouse',
        'ats_token': 'acme',
        'careers_url': 'https://acme.com/careers',
        'is_active': True
    }


@pytest.fixture
def sample_companies():
    """List of sample companies for testing."""
    return [
        {
            'id': 'c1',
            'name': 'Stripe',
            'ats_provider': 'greenhouse',
            'ats_token': 'stripe',
            'is_active': True
        },
        {
            'id': 'c2',
            'name': 'Notion',
            'ats_provider': 'lever',
            'ats_token': 'notion',
            'is_active': True
        },
        {
            'id': 'c3',
            'name': 'Ramp',
            'ats_provider': 'ashby',
            'ats_token': 'ramp',
            'is_active': True
        }
    ]


@pytest.fixture
def mock_supabase_client():
    """Mock SupabaseClient for unit testing."""
    mock = MagicMock()

    # Default return values
    mock.create_pipeline_run.return_value = 'run-123'
    mock.get_active_companies.return_value = []
    mock.save_raw_jobs.return_value = 0
    mock.upsert_job.return_value = {'id': 'job-123'}
    mock.get_unscored_jobs.return_value = []
    mock.upsert_company.return_value = {'id': 'company-123'}

    return mock


@pytest.fixture
def mock_llm_response():
    """Mock LLM classification response."""
    return {
        'category': 'high',
        'reasoning': 'This is a Strategy & Operations role in Austin, TX - strong fit.'
    }


@pytest.fixture
def sample_raw_job():
    """Sample raw job from discovery."""
    return {
        'source': 'greenhouse_api',
        'title': 'Director of Strategy',
        'apply_url': 'https://boards.greenhouse.io/acme/jobs/789',
        'snippet': 'Lead strategic initiatives across the organization...',
        'company_token': 'acme',
        'external_id': '789'
    }


@pytest.fixture
def sample_pipeline_run():
    """Sample pipeline run data."""
    return {
        'id': 'run-123',
        'status': 'completed',
        'started_at': datetime.now(timezone.utc).isoformat(),
        'completed_at': datetime.now(timezone.utc).isoformat(),
        'jobs_discovered': 50,
        'jobs_new': 10,
        'jobs_scored': 10
    }


# Environment variable fixtures
@pytest.fixture
def mock_env_vars(monkeypatch):
    """Set up mock environment variables for testing."""
    monkeypatch.setenv('SUPABASE_URL', 'https://test.supabase.co')
    monkeypatch.setenv('SUPABASE_SERVICE_KEY', 'test-key')
    monkeypatch.setenv('LLM_API_KEY', 'test-llm-key')
    monkeypatch.setenv('LLM_BASE_URL', 'https://api.test.com/v1')
    monkeypatch.setenv('LOG_LEVEL', 'DEBUG')
