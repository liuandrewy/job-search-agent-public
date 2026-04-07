"""Configuration module for job search agent.

Loads environment variables and defines constants used throughout the application.
"""

import os
from dotenv import load_dotenv

load_dotenv()

from src.utils.source_parameters import get_param

# Supabase
SUPABASE_URL = os.environ.get('SUPABASE_URL')
SUPABASE_SERVICE_KEY = os.environ.get('SUPABASE_SERVICE_KEY')

# LLM (Kimi / OpenAI-compatible)
LLM_API_KEY = os.environ.get('LLM_API_KEY')
# Strip /chat/completions if present - OpenAI client adds it automatically
_raw_base_url = os.environ.get('LLM_BASE_URL', 'https://api.moonshot.cn/v1')
LLM_BASE_URL = _raw_base_url.replace('/chat/completions', '').rstrip('/')
# Use Kimi K2.5 model for scoring
LLM_MODEL = os.environ.get('LLM_MODEL', 'kimi-k2.5')

# Runtime
LOG_LEVEL = os.environ.get('LOG_LEVEL', 'INFO')
DRY_RUN = os.environ.get('DRY_RUN', 'false').lower() == 'true'
MAX_RUNTIME_SECONDS = int(os.environ.get('MAX_RUNTIME_SECONDS', '3600'))  # 60 minutes default

# --- Wellfound Discovery ---
WELLFOUND_ENABLED = os.environ.get('WELLFOUND_ENABLED', 'true').lower() == 'true'

# --- BuiltIn Austin Discovery ---
BUILTIN_ENABLED = os.environ.get('BUILTIN_ENABLED', 'true').lower() == 'true'
BUILTIN_COMPANY_DISCOVERY_ENABLED = os.environ.get('BUILTIN_COMPANY_DISCOVERY_ENABLED', 'true').lower() == 'true'

# --- Chief of Staff Network ---
CHIEFOFSTAFF_ENABLED = os.environ.get('CHIEFOFSTAFF_ENABLED', 'true').lower() == 'true'

# --- Workday Discovery ---
WORKDAY_ENABLED = os.environ.get('WORKDAY_ENABLED', 'true').lower() == 'true'

# --- New ATS Providers ---
WORKABLE_ENABLED = os.environ.get('WORKABLE_ENABLED', 'true').lower() == 'true'
GEM_ENABLED = os.environ.get('GEM_ENABLED', 'true').lower() == 'true'
RECRUITEE_ENABLED = os.environ.get('RECRUITEE_ENABLED', 'true').lower() == 'true'
PINPOINT_ENABLED = os.environ.get('PINPOINT_ENABLED', 'true').lower() == 'true'

# --- New Aggregators ---
THEMUSE_ENABLED = os.environ.get('THEMUSE_ENABLED', 'true').lower() == 'true'
HN_HIRING_ENABLED = os.environ.get('HN_HIRING_ENABLED', 'true').lower() == 'true'

# --- YC Discovery ---
YC_DISCOVERY_ENABLED = os.environ.get('YC_DISCOVERY_ENABLED', 'true').lower() == 'true'
_YC_STALENESS_DAYS_ENV = int(os.environ.get('YC_STALENESS_DAYS', '7'))

def _get_yc_staleness_days() -> int:
    """Lazy fetch to avoid circular import (config → source_parameters → supabase_client → config)."""
    return get_param('yc', 'staleness_days', default=_YC_STALENESS_DAYS_ENV)
# --- Pipeline Segmentation ---
PIPELINE_SOURCES = os.environ.get('PIPELINE_SOURCES', 'all')

# Dashboard URL for API-based enrichment (Vercel deployment)
DASHBOARD_URL = os.environ.get('DASHBOARD_URL', '')

# Sources handled by the main pipeline (API-based).
# BuiltIn and Wellfound are browser-based — run via scripts/browser_scrape.py
_ALL_SOURCES = {'greenhouse', 'lever', 'ashby', 'workday',
                'chiefofstaff', 'yc',
                'workable', 'gem', 'recruitee', 'pinpoint',
                'themuse', 'hn_hiring'}

def get_active_sources() -> set:
    """Return set of source keys enabled for this invocation.

    Controlled by PIPELINE_SOURCES env var:
      - 'all' (default): all sources
      - comma-separated list: only those sources (e.g. 'greenhouse,lever,ashby')
    """
    if PIPELINE_SOURCES == 'all':
        return _ALL_SOURCES.copy()
    return {s.strip() for s in PIPELINE_SOURCES.split(',') if s.strip()}

YC_ALGOLIA_APP_ID = os.environ.get('YC_ALGOLIA_APP_ID', '45BWZJ1SGC')
YC_ALGOLIA_API_KEY = os.environ.get('YC_ALGOLIA_API_KEY', 'NzllNTY5MzJiZGM2OTY2ZTQwMDEzOTNhYWZiZGRjODlhYzVkNjBmOGRjNzJiMWM4ZTU0ZDlhYTZjOTJiMjlhMWFuYWx5dGljc1RhZ3M9eWNkYyZyZXN0cmljdEluZGljZXM9WUNDb21wYW55X3Byb2R1Y3Rpb24lMkNZQ0NvbXBhbnlfQnlfTGF1bmNoX0RhdGVfcHJvZHVjdGlvbiZ0YWdGaWx0ZXJzPSU1QiUyMnljZGNfcHVibGljJTIyJTVE')
