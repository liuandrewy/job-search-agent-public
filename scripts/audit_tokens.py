"""Audit ATS tokens for correctness.

Validates Greenhouse tokens by checking the board metadata API and
fuzzy-matching the board name against the stored company name.
Writes mismatches and dead tokens to pipeline_errors.

Usage:
    py -m scripts.audit_tokens
"""

import sys
import time
import logging
from difflib import SequenceMatcher

import requests

# Add project root to path for imports
sys.path.insert(0, '.')

from src.storage.supabase_client import SupabaseClient
from src.utils.logging_config import setup_logging

logger = logging.getLogger(__name__)

GREENHOUSE_BOARD_URL = "https://boards-api.greenhouse.io/v1/boards/{token}"
MATCH_THRESHOLD = 0.4  # Lenient: "GoMotive" vs "Motive" should pass
REQUEST_DELAY = 0.1  # 100ms between API calls


def fuzzy_match_score(name_a: str, name_b: str) -> float:
    """
    Compute fuzzy match score between two company names.

    Normalizes both names to lowercase and computes SequenceMatcher ratio.
    Also checks if one name is a substring of the other (handles cases
    like "Motive" being contained in "Motive Technologies").

    Returns:
        Float between 0.0 and 1.0
    """
    a = name_a.lower().strip()
    b = name_b.lower().strip()

    # Exact match
    if a == b:
        return 1.0

    # Substring match (e.g., "Motive" in "GoMotive")
    if a in b or b in a:
        return 0.9

    # SequenceMatcher ratio
    return SequenceMatcher(None, a, b).ratio()


def audit_greenhouse_tokens(db: SupabaseClient) -> dict:
    """
    Audit all active Greenhouse company tokens.

    For each company:
    1. Fetch board metadata from Greenhouse API
    2. Compare board name to stored company name
    3. Flag mismatches and dead (404) tokens

    Args:
        db: SupabaseClient instance

    Returns:
        Stats dict with counts of checked, matched, mismatched, dead
    """
    companies = db.client.table('companies').select('id, name, ats_token').eq(
        'ats_provider', 'greenhouse'
    ).eq('is_active', True).execute()

    stats = {
        'checked': 0,
        'matched': 0,
        'mismatched': 0,
        'dead': 0,
        'errors': 0,
    }
    results = []

    logger.info(f"Auditing {len(companies.data)} active Greenhouse companies")

    for company in companies.data:
        token = company['ats_token']
        name = company['name']
        company_id = company['id']
        stats['checked'] += 1

        try:
            resp = requests.get(
                GREENHOUSE_BOARD_URL.format(token=token),
                timeout=10
            )

            if resp.status_code == 404:
                stats['dead'] += 1
                results.append({
                    'company_id': company_id,
                    'company_name': name,
                    'token': token,
                    'issue': 'token_dead',
                    'board_name': None,
                    'match_score': 0,
                })
                logger.warning(f"DEAD: {name} (token={token}) - 404")

            elif resp.status_code == 200:
                board_data = resp.json()
                board_name = board_data.get('name', '')
                score = fuzzy_match_score(name, board_name)

                if score >= MATCH_THRESHOLD:
                    stats['matched'] += 1
                else:
                    stats['mismatched'] += 1
                    results.append({
                        'company_id': company_id,
                        'company_name': name,
                        'token': token,
                        'issue': 'token_mismatch',
                        'board_name': board_name,
                        'match_score': round(score, 3),
                    })
                    logger.warning(
                        f"MISMATCH: {name} (token={token}) -> "
                        f"board name \"{board_name}\" (score={score:.3f})"
                    )
            else:
                stats['errors'] += 1
                logger.error(f"HTTP {resp.status_code} for {name} (token={token})")

        except requests.RequestException as e:
            stats['errors'] += 1
            logger.error(f"Request failed for {name} (token={token}): {e}")

        time.sleep(REQUEST_DELAY)

    return {'stats': stats, 'results': results}


def write_audit_results(db: SupabaseClient, results: list, run_id: str = None) -> int:
    """
    Write audit results to pipeline_errors table.

    Clears previous token_audit errors before writing new ones
    (each audit is a full refresh).

    Args:
        db: SupabaseClient instance
        results: List of result dicts from audit_greenhouse_tokens
        run_id: Optional pipeline run ID. If None, creates a dummy audit run.

    Returns:
        Number of errors written
    """
    # Clear previous token_audit errors
    db.client.table('pipeline_errors').delete().eq(
        'source', 'token_audit'
    ).execute()

    if not results:
        logger.info("No token issues found — all clear")
        return 0

    # We need a run_id for the FK constraint. If not provided, use the latest run.
    if not run_id:
        latest = db.client.table('pipeline_runs').select('id').order(
            'started_at', desc=True
        ).limit(1).execute()
        if latest.data:
            run_id = latest.data[0]['id']
        else:
            logger.error("No pipeline runs exist — cannot write audit results")
            return 0

    written = 0
    for r in results:
        try:
            db.client.table('pipeline_errors').insert({
                'run_id': run_id,
                'source': 'token_audit',
                'identifier': r['token'],
                'error_type': r['issue'],
                'message': _build_message(r),
            }).execute()
            written += 1
        except Exception as e:
            logger.error(f"Failed to write audit result for {r['token']}: {e}")

    logger.info(f"Wrote {written} token audit errors to pipeline_errors")
    return written


def _build_message(result: dict) -> str:
    """Build a human-readable error message for an audit result."""
    if result['issue'] == 'token_dead':
        return f"Token \"{result['token']}\" returns 404 — board does not exist"
    else:
        return (
            f"Board name \"{result['board_name']}\" does not match "
            f"company \"{result['company_name']}\" "
            f"(score={result['match_score']})"
        )


def run_audit() -> dict:
    """Run the full token audit and write results."""
    setup_logging()
    db = SupabaseClient()

    logger.info("Starting token audit")
    audit = audit_greenhouse_tokens(db)
    write_audit_results(db, audit['results'])

    stats = audit['stats']
    logger.info(
        f"Audit complete: {stats['checked']} checked, "
        f"{stats['matched']} matched, "
        f"{stats['mismatched']} mismatched, "
        f"{stats['dead']} dead, "
        f"{stats['errors']} errors"
    )

    return audit


if __name__ == '__main__':
    audit = run_audit()
    stats = audit['stats']
    print(f"\nToken Audit Results:")
    print(f"  Checked:    {stats['checked']}")
    print(f"  Matched:    {stats['matched']}")
    print(f"  Mismatched: {stats['mismatched']}")
    print(f"  Dead:       {stats['dead']}")
    print(f"  Errors:     {stats['errors']}")

    if audit['results']:
        print(f"\nFlagged tokens:")
        for r in audit['results']:
            if r['issue'] == 'token_dead':
                print(f"  DEAD: {r['company_name']} (token={r['token']})")
            else:
                print(
                    f"  MISMATCH: {r['company_name']} (token={r['token']}) "
                    f"-> \"{r['board_name']}\" (score={r['match_score']})"
                )
