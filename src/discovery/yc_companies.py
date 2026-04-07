"""Y Combinator company discovery module.

Discovers YC-funded companies from the YC company directory (Algolia API)
and probes supported ATS providers (Greenhouse, Lever, Ashby) to find
trackable job boards.

v2 improvements:
- Batch Algolia queries into 1 HTTP call (was 7 sequential calls)
- Skip companies already in DB (avoids redundant probing)
- Uses ATS prober directly (replaces slow careers page crawling)
- Parallel ATS probing via ThreadPoolExecutor
"""

import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import List, Dict, Optional

import requests

from ..config import YC_DISCOVERY_ENABLED, YC_ALGOLIA_APP_ID, YC_ALGOLIA_API_KEY
from ..utils.logging_config import get_logger
from ..utils.source_parameters import get_param
from ..utils.slug_generator import generate_slugs
from ..utils.ats_prober import probe_company

logger = get_logger(__name__)

# YC Algolia configuration (public, exposed in their page source)
# If YC rotates keys, re-scrape from window.AlgoliaOpts at
# https://www.ycombinator.com/companies
ALGOLIA_INDEX = 'YCCompany_production'

# Filters for relevant companies
LOCATION_KEYWORDS = get_param('yc', 'location_keywords', default=['austin', 'texas', 'tx', 'remote'])
INDUSTRY_KEYWORDS = get_param('yc', 'industry_keywords', default=[
    'saas', 'enterprise', 'b2b', 'fintech', 'ai', 'artificial intelligence',
    'machine learning', 'analytics', 'data', 'software', 'cloud', 'devtools'
])

MAX_PROBE_WORKERS = 5
ALGOLIA_TIMEOUT = 15


def get_algolia_api_key() -> str:
    """Return the Algolia API key (secured key format — use raw base64 string)."""
    return YC_ALGOLIA_API_KEY


# ─── Algolia Search ──────────────────────────────────────────────────────────


def search_yc_companies(
    location_filter: Optional[str] = None,
    industry_filter: Optional[str] = None,
    max_results: int = 100
) -> List[Dict]:
    """Search YC company directory via Algolia API (single query).

    Kept for backward compatibility and tests. For pipeline use,
    prefer search_yc_companies_batch().
    """
    url = f'https://{YC_ALGOLIA_APP_ID}-dsn.algolia.net/1/indexes/{ALGOLIA_INDEX}/query'
    headers = _algolia_headers()

    query = ''
    if location_filter:
        query = location_filter
    if industry_filter:
        query = f'{query} {industry_filter}'.strip()

    payload = {
        'query': query,
        'hitsPerPage': max_results,
        'attributesToRetrieve': _algolia_attributes(),
    }

    try:
        response = requests.post(url, headers=headers, json=payload, timeout=ALGOLIA_TIMEOUT)
        response.raise_for_status()
        hits = response.json().get('hits', [])
        logger.info(f"Algolia search returned {len(hits)} companies")
        return hits
    except requests.RequestException as e:
        logger.error(f"Algolia API request failed: {e}")
        return []
    except Exception as e:
        logger.exception(f"Unexpected error searching Algolia: {e}")
        return []


def search_yc_companies_batch(
    location_queries: Optional[List[str]] = None,
    industry_queries: Optional[List[str]] = None,
    hits_per_query: int = 100,
) -> List[Dict]:
    """Search YC directory with multiple queries in a single HTTP call.

    Uses Algolia's multi-query endpoint to batch all searches into one request.

    Returns:
        Deduplicated list of company dicts.
    """
    if location_queries is None:
        location_queries = ['Austin', 'Texas', 'Remote']
    if industry_queries is None:
        industry_queries = ['SaaS', 'Enterprise', 'Fintech', 'AI']

    queries = []
    for q in location_queries + industry_queries:
        queries.append({
            'indexName': ALGOLIA_INDEX,
            'params': f'query={q}&hitsPerPage={hits_per_query}'
                      f'&attributesToRetrieve={",".join(_algolia_attributes())}',
        })

    url = f'https://{YC_ALGOLIA_APP_ID}-dsn.algolia.net/1/indexes/*/queries'
    headers = _algolia_headers()

    try:
        response = requests.post(
            url, headers=headers,
            json={'requests': queries, 'strategy': 'none'},
            timeout=ALGOLIA_TIMEOUT,
        )
        response.raise_for_status()
        data = response.json()

        # Flatten and dedupe
        seen = set()
        companies = []
        for result in data.get('results', []):
            for hit in result.get('hits', []):
                name = hit.get('name', '')
                if name and name not in seen:
                    seen.add(name)
                    companies.append(hit)

        logger.info(f"Algolia batch: {len(queries)} queries -> {len(companies)} unique companies")
        return companies

    except requests.RequestException as e:
        logger.error(f"Algolia batch request failed: {e}")
        return []
    except Exception as e:
        logger.exception(f"Unexpected error in Algolia batch: {e}")
        return []


# ─── Filtering ────────────────────────────────────────────────────────────────


def filter_relevant_companies(companies: List[Dict]) -> List[Dict]:
    """Filter to companies matching location/industry criteria and currently hiring."""
    relevant = []

    for company in companies:
        if not company.get('isHiring'):
            continue

        location = str(company.get('all_locations', '') or company.get('location', '')).lower()
        regions = [r.lower() for r in company.get('regions', [])]

        location_match = any(
            kw in location or any(kw in r for r in regions)
            for kw in LOCATION_KEYWORDS
        )

        industries = [i.lower() for i in company.get('industries', [])]
        subindustry = str(company.get('subindustry', '')).lower()
        tags = [t.lower() for t in company.get('tags', [])]
        all_tags = industries + [subindustry] + tags

        industry_match = any(
            kw in tag for tag in all_tags for kw in INDUSTRY_KEYWORDS
        )

        if location_match or industry_match:
            relevant.append(company)

    logger.info(f"Filtered to {len(relevant)} relevant companies from {len(companies)} total")
    return relevant


def remove_known_companies(companies: List[Dict], existing_names: set, existing_tokens: set) -> List[Dict]:
    """Remove companies we already track (by name or ATS slug).

    Args:
        companies: Algolia company dicts
        existing_names: Lowercased set of tracked company names
        existing_tokens: Lowercased set of tracked ATS tokens

    Returns:
        Companies not yet in our DB
    """
    unknown = []
    for company in companies:
        name = company.get('name', '')
        if name.lower() in existing_names:
            continue

        # Also check if any generated slug matches a known token
        slugs = generate_slugs(name)
        if any(s in existing_tokens for s in slugs):
            continue

        unknown.append(company)

    skipped = len(companies) - len(unknown)
    if skipped:
        logger.info(f"Skipped {skipped} already-tracked companies")
    return unknown


# ─── ATS Probing ──────────────────────────────────────────────────────────────


def discover_company_ats(company: Dict) -> Optional[Dict]:
    """Probe ATS APIs to find a company's job board.

    Uses slug generation + direct ATS API probing (Greenhouse, Lever, Ashby).
    Much faster and more reliable than the old careers-page-crawling approach.
    """
    name = company.get('name', '')
    if not name:
        return None

    slugs = generate_slugs(name)
    if not slugs:
        return None

    result = probe_company(slugs)
    if not result:
        return None

    return {
        'name': result.get('board_name') or name,
        'ats_provider': result['provider'],
        'ats_token': result['token'],
        'careers_url': None,
        'source': 'yc_discovered',
        'is_active': True,
    }


def probe_companies_parallel(companies: List[Dict], max_workers: int = MAX_PROBE_WORKERS) -> List[Dict]:
    """Probe multiple companies for ATS boards in parallel.

    Returns:
        List of company records ready for DB insertion.
    """
    if not companies:
        return []

    discovered = []

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(discover_company_ats, c): c for c in companies}
        for future in as_completed(futures):
            try:
                result = future.result()
                if result:
                    discovered.append(result)
                    logger.info(
                        f"YC discovered: {result['name']} "
                        f"({result['ats_provider']}/{result['ats_token']})"
                    )
            except Exception as e:
                company = futures[future]
                logger.debug(f"Probe failed for {company.get('name', '?')}: {e}")

    return discovered


# ─── DB Operations ────────────────────────────────────────────────────────────


def should_run_yc_discovery(db) -> bool:
    """Check if YC discovery should run."""
    if not YC_DISCOVERY_ENABLED:
        logger.info("YC discovery is disabled")
        return False
    return True


def upsert_yc_company(db, company_data: Dict) -> Optional[Dict]:
    """Upsert a YC-discovered company to the database."""
    try:
        data = {
            'name': company_data['name'],
            'ats_provider': company_data['ats_provider'],
            'ats_token': company_data['ats_token'],
            'careers_url': company_data.get('careers_url'),
            'is_active': company_data.get('is_active', True),
            'updated_at': datetime.now(timezone.utc).isoformat()
        }

        result = db.client.table('companies').upsert(
            data,
            on_conflict='ats_provider,ats_token'
        ).execute()

        logger.debug(f"Upserted YC company: {company_data['name']}")
        return result.data[0] if result.data else None

    except Exception as e:
        logger.warning(f"Failed to upsert company {company_data.get('name')}: {e}")
        return None


# ─── Main Entry Point ────────────────────────────────────────────────────────


def run_yc_discovery(run_id: str, db=None) -> Dict:
    """Main entry point for YC company discovery.

    Flow:
    1. Batch Algolia search (1 HTTP call for 7 queries)
    2. Filter to relevant (hiring + location/industry match)
    3. Skip companies already in our DB
    4. Parallel ATS probing (Greenhouse, Lever, Ashby)
    5. Upsert new discoveries
    """
    from ..storage.supabase_client import SupabaseClient

    if db is None:
        db = SupabaseClient()

    stats = {
        'yc_companies_searched': 0,
        'yc_companies_relevant': 0,
        'yc_companies_checked': 0,
        'yc_companies_with_ats': 0,
        'yc_companies_new': 0,
        'yc_skipped': False,
    }

    if not should_run_yc_discovery(db):
        stats['yc_skipped'] = True
        return stats

    logger.info("Starting YC company discovery (v2: batch + parallel)")

    try:
        # Step 1: Batch Algolia search (1 HTTP call)
        all_companies = search_yc_companies_batch()
        stats['yc_companies_searched'] = len(all_companies)

        if not all_companies:
            logger.warning("YC Algolia returned 0 companies")
            return stats

        # Step 2: Filter to relevant
        relevant = filter_relevant_companies(all_companies)
        stats['yc_companies_relevant'] = len(relevant)

        # Step 3: Skip companies we already track
        existing = db.get_active_companies()
        existing_names = {c['name'].lower() for c in existing}
        existing_tokens = {c['ats_token'].lower() for c in existing}
        unknown = remove_known_companies(relevant, existing_names, existing_tokens)
        stats['yc_companies_checked'] = len(unknown)

        if not unknown:
            logger.info(f"YC: all {len(relevant)} relevant companies already tracked")
            return stats

        logger.info(f"YC: probing {len(unknown)} unknown companies")

        # Step 4: Parallel ATS probing
        discovered = probe_companies_parallel(unknown)
        stats['yc_companies_with_ats'] = len(discovered)

        # Step 5: Upsert to database
        # Dedupe against existing one more time (parallel probing may find tokens
        # we already have under a different company name)
        existing_keys = {(c['ats_provider'], c['ats_token']) for c in existing}
        new_count = 0
        for company_data in discovered:
            key = (company_data['ats_provider'], company_data['ats_token'])
            if key in existing_keys:
                continue
            result = upsert_yc_company(db, company_data)
            if result:
                new_count += 1
                existing_keys.add(key)

        stats['yc_companies_new'] = new_count
        logger.info(
            f"YC discovery complete: searched={stats['yc_companies_searched']}, "
            f"relevant={stats['yc_companies_relevant']}, "
            f"probed={stats['yc_companies_checked']}, "
            f"found={stats['yc_companies_with_ats']}, "
            f"new={new_count}"
        )

    except Exception as e:
        logger.exception(f"YC discovery failed: {e}")
        try:
            db.log_pipeline_error(
                run_id, 'yc_companies', 'discovery',
                'discovery_error', str(e)[:500],
                traceback.format_exc()[:2000]
            )
        except Exception:
            pass

    return stats


# ─── Helpers ──────────────────────────────────────────────────────────────────


def _algolia_headers() -> Dict[str, str]:
    return {
        'X-Algolia-API-Key': YC_ALGOLIA_API_KEY,
        'X-Algolia-Application-Id': YC_ALGOLIA_APP_ID,
        'Content-Type': 'application/json',
    }


def _algolia_attributes() -> List[str]:
    return [
        'name', 'website', 'one_liner', 'long_description',
        'team_size', 'all_locations', 'regions', 'batch',
        'industries', 'subindustry', 'tags', 'isHiring', 'slug',
    ]


# ─── Legacy (kept for backward compat with existing tests) ──────────────────

def discover_careers_url(website: str) -> Optional[str]:
    """Legacy: Try to discover a company's careers page URL via HEAD requests.

    Replaced by direct ATS probing in v2, but kept for tests.
    """
    from ..utils.token_extractor import extract_token
    from urllib.parse import urljoin

    if not website:
        return None

    if not website.startswith('http'):
        website = f'https://{website}'

    careers_paths = [
        '/careers', '/jobs', '/careers/', '/jobs/',
        '/about/careers', '/company/careers', '/join', '/join-us', '/work-with-us',
    ]

    for path in careers_paths:
        url = urljoin(website, path)
        try:
            response = requests.head(url, timeout=5, allow_redirects=True,
                                     headers={'User-Agent': 'Mozilla/5.0'})
            if response.status_code == 200:
                final_url = response.url
                if extract_token(final_url):
                    return final_url
                return url
        except requests.RequestException:
            continue

    return None


def scrape_careers_page_for_ats(careers_url: str) -> Optional[Dict]:
    """Legacy: Scrape a careers page for ATS links.

    Replaced by direct ATS probing in v2, but kept for tests.
    """
    from bs4 import BeautifulSoup
    from ..utils.token_extractor import extract_token

    if not careers_url:
        return None

    try:
        response = requests.get(careers_url, timeout=10,
                                headers={'User-Agent': 'Mozilla/5.0'})
        response.raise_for_status()
        soup = BeautifulSoup(response.text, 'html.parser')

        for link in soup.find_all('a', href=True):
            token_info = extract_token(link['href'])
            if token_info:
                return token_info

        for iframe in soup.find_all('iframe', src=True):
            token_info = extract_token(iframe['src'])
            if token_info:
                return token_info

    except Exception as e:
        logger.debug(f"Failed to scrape {careers_url}: {e}")

    return None
