"""Data cleanup and normalization for salary and location fields.

Automatically normalizes new jobs after they're upserted to the database.
Runs as Phase 5f of the pipeline (after jobs are persisted).
"""

import html
import re
from typing import Optional, Dict, List, Tuple
from src.storage.supabase_client import SupabaseClient
from src.utils.logging_config import get_logger
from src.processing.filters import assign_location_bucket, assign_location_bucket_multi

logger = get_logger(__name__)


# Compiled regex patterns for salary normalization (data-driven from 6000+ real entries)
# Clean formats — skip immediately
_RE_CLEAN_RANGE = re.compile(r'^\$\d+k - \$\d+k$')
_RE_CLEAN_SINGLE = re.compile(r'^\$\d+k$')
_RE_CLEAN_HOURLY_RANGE = re.compile(r'^\$\d+ - \$\d+/hr$')
_RE_CLEAN_HOURLY_SINGLE = re.compile(r'^\$\d+/hr$')
_RE_CLEAN_PLUS = re.compile(r'^\$\d+k\+$')
_RE_CLEAN_UPTO = re.compile(r'^Up to \$\d+k$')
# JSON dict patterns (Ashby ATS)
_RE_JSON_MINMAX = re.compile(r"min_value.*?(\d+(?:\.\d+)?)")
_RE_JSON_MAXVAL = re.compile(r"max_value.*?(\d+(?:\.\d+)?)")
_RE_JSON_AMOUNT = re.compile(r"amount.*?(\d+(?:\.\d+)?)")
# Junk values
_SALARY_JUNK = frozenset({
    '', '{}', 'null', 'N/A', 'Competitive', 'DOE', 'TBD', 'TBA',
    'Negotiable', 'Ask', 'No equity', 'Full-time', 'Salaried',
})
# Percentage equity entries (Wellfound)
_RE_PERCENT_EQUITY = re.compile(r'^[\d.]+%\s')
# Non-USD currency symbols
_NON_USD_CURRENCIES = frozenset({'\u20b9', '\u20ac', '\u00a3'})  # ₹, €, £
_NON_USD_CODES = re.compile(r'\b(INR|EUR|GBP|CAD|AUD)\b', re.IGNORECASE)
# Unicode separators (Wellfound uses en-dash + bullet)
_UNICODE_SEPS = str.maketrans({
    '\u2013': ' - ',  # en-dash
    '\u2014': ' - ',  # em-dash
    '\u2022': ' - ',  # bullet point (before "Offers Equity")
    '\u00b7': ' - ',  # middle dot
})
# Suffix stripping
_RE_OFFERS_SUFFIX = re.compile(
    r'\s*-\s*Offers\s+(?:Equity|Bonus|Commission)'
    r'(?:\s*-\s*Offers\s+(?:Equity|Bonus|Commission))*', re.IGNORECASE)
_RE_MULTI_RANGES = re.compile(r'\s*-\s*Multiple Ranges', re.IGNORECASE)
_RE_NO_EQUITY = re.compile(r'\s*-\s*No equity', re.IGNORECASE)
_RE_HOURLY_NOTE = re.compile(r'\s*-\s*This role will be paid.*$', re.IGNORECASE)
_RE_SALARY_PREFIX = re.compile(r'^(?:Salary|Compensation|salary|compensation):\s*', re.IGNORECASE)
_RE_REDUNDANT_WORDS = re.compile(
    r'\b(?:annually|per year|a year|yearly|per annum|USD|Estimated|Full-time)\b', re.IGNORECASE)
# Hourly indicators
_RE_HOURLY = re.compile(r'/hr|per hour|hourly', re.IGNORECASE)
# Dollar amount extraction: $123,456.78K
_RE_DOLLAR_AMOUNT = re.compile(r'\$(\d[\d,]*(?:\.\d+)?)\s*(K|k)?')


def _fallback_from_minmax(salary_min: Optional[int], salary_max: Optional[int]) -> Tuple[Optional[str], Optional[int], Optional[int]]:
    """Build salary text from salary_min/salary_max when text is junk."""
    if salary_min is not None and salary_max is not None:
        return (f"${int(salary_min/1000)}k - ${int(salary_max/1000)}k", salary_min, salary_max)
    elif salary_min is not None:
        return (f"${int(salary_min/1000)}k+", salary_min, None)
    elif salary_max is not None:
        return (f"Up to ${int(salary_max/1000)}k", None, salary_max)
    return (None, None, None)


def normalize_salary(salary_text: str, salary_min: Optional[int] = None, salary_max: Optional[int] = None) -> Tuple[Optional[str], Optional[int], Optional[int]]:
    """Normalize salary_text to clean format using regex patterns derived from 6000+ real entries.

    Handles all observed ATS formats:
    - Full dollar ranges: $120,000 - $150,000  →  $120k - $150k
    - Wellfound K+en-dash+bullet: $200K – $250K • Offers Equity  →  $200k - $250k
    - JSON dicts (Ashby): {'unit': 'USD', 'amount': '155000.0'}  →  $155k
    - Salary: prefix, trailing commas, missing $ signs, en-dash separators
    - Hourly rates preserved: $50 - $65/hr
    - Junk values (Competitive, DOE, etc.) → null or fallback to min/max

    Returns (new_salary_text, new_salary_min, new_salary_max).
    """
    if not salary_text or not str(salary_text).strip():
        return (None, salary_min, salary_max)

    orig = str(salary_text).strip()

    # Fast path: already in canonical format
    if (_RE_CLEAN_RANGE.match(orig) or _RE_CLEAN_SINGLE.match(orig) or
            _RE_CLEAN_HOURLY_RANGE.match(orig) or _RE_CLEAN_HOURLY_SINGLE.match(orig) or
            _RE_CLEAN_PLUS.match(orig) or _RE_CLEAN_UPTO.match(orig)):
        return (orig, salary_min, salary_max)

    # Percentage equity entries (Wellfound "1.0% – 10.0%") → junk
    if _RE_PERCENT_EQUITY.match(orig):
        return (None, None, None)

    # JSON dict with min_value/max_value (Ashby range format)
    if orig.startswith('{'):
        mn_match = _RE_JSON_MINMAX.search(orig)
        mx_match = _RE_JSON_MAXVAL.search(orig)
        if mn_match and mx_match:
            mn, mx = float(mn_match.group(1)), float(mx_match.group(1))
            if mn > 0 and mx > 0:
                if mn > mx:
                    mn, mx = mx, mn
                return (f"${int(round(mn/1000))}k - ${int(round(mx/1000))}k", int(mn), int(mx))
            return (None, None, None)
        # JSON dict with single amount
        amt_match = _RE_JSON_AMOUNT.search(orig)
        if amt_match:
            amt = float(amt_match.group(1))
            if amt == 0:
                return (None, None, None)
            if amt < 500:  # hourly
                return (f"${int(amt)}/hr", int(amt * 2080), int(amt * 2080))
            if amt >= 1000:  # annual
                return (f"${int(round(amt / 1000))}k", int(amt), int(amt))
        # Unrecognized JSON → junk
        return (None, None, None)

    # Junk text
    if orig in _SALARY_JUNK or orig.startswith("{'unit': None"):
        return _fallback_from_minmax(salary_min, salary_max)

    # Non-USD currencies → junk
    if '$' not in orig and 'USD' not in orig.upper():
        if any(c in orig for c in _NON_USD_CURRENCIES) or _NON_USD_CODES.search(orig):
            return (None, None, None)

    # --- Main normalization pipeline ---
    text = orig
    # Replace unicode separators (en-dash, bullet, etc.)
    text = text.translate(_UNICODE_SEPS)
    # Strip Wellfound "Offers Equity/Bonus/Commission" suffixes
    text = _RE_OFFERS_SUFFIX.sub('', text)
    text = _RE_MULTI_RANGES.sub('', text)
    text = _RE_NO_EQUITY.sub('', text)
    text = _RE_HOURLY_NOTE.sub('', text)
    # Strip prefixes and redundant words
    text = _RE_SALARY_PREFIX.sub('', text)
    text = _RE_REDUNDANT_WORDS.sub('', text)
    # Strip HTML
    text = html.unescape(text)
    text = re.sub(r'<[^>]+>', ' ', text)
    # Clean trailing comma and whitespace
    text = text.strip().rstrip(',').strip()

    is_hourly = bool(_RE_HOURLY.search(text))

    # Extract dollar amounts
    amounts: List[float] = []
    for m in _RE_DOLLAR_AMOUNT.finditer(text):
        num = float(m.group(1).replace(',', ''))
        if m.group(2):  # K/k suffix
            num *= 1000
        amounts.append(num)

    # Fallback: if only one $-prefixed amount found, look for a bare number after a
    # dash separator (handles "$120,000 - 135,000" where second number lacks $)
    if len(amounts) == 1:
        bare_match = re.search(
            r'[-\u2013\u2014]\s*(\d[\d,]*(?:\.\d+)?)\s*(K|k)?(?:\s|$|,)',
            text)
        if bare_match:
            num = float(bare_match.group(1).replace(',', ''))
            if bare_match.group(2):
                num *= 1000
            amounts.append(num)

    if not amounts:
        return _fallback_from_minmax(salary_min, salary_max)

    if is_hourly:
        if len(amounts) >= 2:
            lo, hi = sorted(amounts[:2])
            return (f"${int(lo)} - ${int(hi)}/hr", int(lo * 2080), int(hi * 2080))
        return (f"${int(amounts[0])}/hr", int(amounts[0] * 2080), int(amounts[0] * 2080))

    # Annual: scale up sub-1000 values (e.g. $200 in "$200K" after K stripped, or $200-300 meaning $200k-$300k)
    amounts = [a * 1000 if a < 1000 else a for a in amounts]

    if len(amounts) >= 2:
        lo, hi = sorted(amounts[:2])
        return (f"${int(round(lo / 1000))}k - ${int(round(hi / 1000))}k", int(lo), int(hi))
    k = int(round(amounts[0] / 1000))
    return (f"${k}k", int(amounts[0]), int(amounts[0]))


def cleanup_new_jobs(job_ids: List[str], db: SupabaseClient) -> Dict:
    """
    Clean up salary and location data for newly upserted jobs.

    Args:
        job_ids: List of job IDs to clean up
        db: SupabaseClient instance

    Returns:
        Stats dict with counts of normalized/updated jobs
    """
    if not job_ids:
        return {'processed': 0, 'salary_normalized': 0, 'location_normalized': 0, 'locations_list_populated': 0, 'bucket_updated': 0}

    logger.info(f"Phase 5f: Data cleanup for {len(job_ids)} new jobs")

    # Fetch the jobs
    try:
        result = db.client.table('jobs').select(
            'id, salary_text, salary_min, salary_max, location, location_normalized, location_bucket'
        ).in_('id', job_ids).execute()
        jobs = result.data
        error = result.error if hasattr(result, 'error') else None

        if error or not jobs:
            logger.warning(f"Phase 5f: Failed to fetch jobs for cleanup: {error}")
            return {'processed': 0, 'salary_normalized': 0, 'location_normalized': 0, 'locations_list_populated': 0, 'bucket_updated': 0}
    except Exception as e:
        logger.warning(f"Phase 5f: Failed to fetch jobs: {e}")
        return {'processed': 0, 'salary_normalized': 0, 'location_normalized': 0, 'locations_list_populated': 0, 'bucket_updated': 0}

    stats = {
        'processed': len(jobs),
        'salary_normalized': 0,
        'location_normalized': 0,
        'bucket_updated': 0,
        'locations_list_populated': 0,
    }

    # Process each job
    salary_updates = []
    location_updates = []
    bucket_updates = []

    for job in jobs:
        job_id = job['id']

        # Normalize salary if needed
        if job.get('salary_text'):
            new_salary_text, new_salary_min, new_salary_max = normalize_salary(
                job['salary_text'],
                job.get('salary_min'),
                job.get('salary_max')
            )

            if new_salary_text != job.get('salary_text'):
                salary_updates.append({
                    'id': job_id,
                    'salary_text': new_salary_text,
                    'salary_min': new_salary_min,
                    'salary_max': new_salary_max,
                })
                stats['salary_normalized'] += 1

        # Normalize location and extract all locations if needed
        location = job.get('location') or ''
        location_normalized = job.get('location_normalized')
        current_bucket = job.get('location_bucket')

        if location and not location_normalized:
            # Use same logic as prompt: canonical format
            location_normalized = normalize_location(location)
            if location_normalized:
                location_updates.append({
                    'id': job_id,
                    'location_normalized': location_normalized,
                })
                stats['location_normalized'] += 1

        # Recompute location_bucket from canonical classifier logic.
        # Use raw location for extraction first so country context is preserved.
        recomputed_bucket = None
        source_for_extraction = location or ''

        if source_for_extraction:
            locations_list = extract_locations(source_for_extraction)

            if locations_list:
                location_updates.append({
                    'id': job_id,
                    'locations_list': locations_list,
                })
                stats['locations_list_populated'] += 1
                recomputed_bucket = assign_location_bucket_multi(locations_list)

            if recomputed_bucket is None and (location_normalized or location):
                recomputed_bucket = assign_location_bucket(
                    location_normalized or location,
                    raw_location=location
                )

        if recomputed_bucket != current_bucket:
            bucket_updates.append({
                'id': job_id,
                'location_bucket': recomputed_bucket,
            })
            stats['bucket_updated'] += 1

    # Merge all updates per job into a single payload, then batch upsert
    merged: Dict[str, Dict] = {}

    for update in salary_updates:
        payload = merged.setdefault(update['id'], {'id': update['id']})
        payload['salary_text'] = update['salary_text']
        if update.get('salary_min') is not None:
            payload['salary_min'] = update['salary_min']
        if update.get('salary_max') is not None:
            payload['salary_max'] = update['salary_max']

    for update in location_updates:
        payload = merged.setdefault(update['id'], {'id': update['id']})
        if 'location_normalized' in update:
            payload['location_normalized'] = update['location_normalized']
        if 'locations_list' in update:
            payload['locations_list'] = update['locations_list']

    for update in bucket_updates:
        payload = merged.setdefault(update['id'], {'id': update['id']})
        payload['location_bucket'] = update['location_bucket']

    try:
        records = list(merged.values())
        batch_size = 100
        for i in range(0, len(records), batch_size):
            batch = records[i:i + batch_size]
            db.client.table('jobs').upsert(batch, on_conflict='id').execute()

        logger.info(f"Phase 5f complete: {stats['salary_normalized']} salary, {stats['location_normalized']} location, {stats['locations_list_populated']} locations_list, {stats['bucket_updated']} bucket updates ({len(records)} jobs in {(len(records) - 1) // batch_size + 1 if records else 0} batches)")
    except Exception as e:
        logger.warning(f"Phase 5f: Failed to write updates: {e}")

    return stats


def normalize_location(location: str) -> Optional[str]:
    """Normalize a location string to canonical format.

    Returns canonical location or None if filtered out.
    Uses same logic as the manual normalization prompt.
    """
    if not location or not location.strip():
        return None

    orig = location.strip()

    # Check if it's pure junk (company names, etc.)
    if orig in ['BAE Systems, Inc.', 'Berlin Office']:
        return None

    # Extract base info
    is_hybrid = bool(re.search(r'\bhybrid\b', orig, re.IGNORECASE))
    is_remote = bool(re.search(r'\b(remote|remote-working)\b', orig, re.IGNORECASE))

    # Remove "HQ:" prefix
    clean = re.sub(r'HQ:\s*', '', orig, flags=re.IGNORECASE)

    # Check for multi-city (2+ cities separated by ; or | OR 3+ comma-separated)
    semicolon_cities = len(re.findall(r';\s*', clean))
    pipe_cities = len(re.findall(r'\|', clean))
    comma_cities = len(re.findall(r',\s*[A-Z]{2}', clean))
    is_multi = (semicolon_cities >= 1) or (pipe_cities >= 1) or (comma_cities >= 3)

    # Normalize US state abbreviations and country codes
    clean = re.sub(r',\s*United States(?:\s+of\s+America)?(?:\s+\(Remote\))?', '', clean, flags=re.IGNORECASE)
    clean = re.sub(r',\s*USA', '', clean, flags=re.IGNORECASE)
    clean = re.sub(r',\s*U\.S(?:A)?(?:\s+Remote)?', '', clean, flags=re.IGNORECASE)
    clean = re.sub(r',\s*US(?:\s+Remote)?', '', clean, flags=re.IGNORECASE)

    # Strip zip codes and neighborhoods
    clean = re.sub(r'\s+\d{5}(?:-\d{4})?$', '', clean)
    clean = re.sub(r'\s*\([^)]*\)', '', clean)

    # Normalize state names to abbreviations
    state_map = {
        'California': 'CA', 'Texas': 'TX', 'New York': 'NY', 'Washington': 'WA',
        'Colorado': 'CO', 'Illinois': 'IL', 'Tennessee': 'TN', 'Mississippi': 'MS',
        'Maryland': 'MD', 'Pennsylvania': 'PA', 'Massachusetts': 'MA', 'Utah': 'UT',
        'Florida': 'FL', 'Oklahoma': 'OK', 'Rhode Island': 'RI', 'New Jersey': 'NJ',
    }
    for full, abbr in state_map.items():
        clean = re.sub(rf',\s*{full}\b', f', {abbr}', clean, flags=re.IGNORECASE)

    # Extract city/state pairs
    city_state_pattern = r'([A-Za-z\s]+),\s*([A-Z]{2})'
    matches = re.findall(city_state_pattern, clean)
    cities = [f"{m[0].strip()}, {m[1]}" for m in matches]

    # Multi-city check first (takes precedence)
    if is_multi:
        return "Multiple Locations"

    # Normalize London/UK/England
    if re.search(r'\b(London|England|United Kingdom)\b', clean, re.IGNORECASE):
        return "London, UK"
    # Normalize other key international cities
    elif re.search(r'\bBerlin\b', clean, re.IGNORECASE):
        return "Berlin, Germany"
    elif re.search(r'\bParis\b', clean, re.IGNORECASE):
        return "Paris, France"
    elif re.search(r'\bDublin\b', clean, re.IGNORECASE):
        return "Dublin, Ireland"
    elif re.search(r'\bSydney\b', clean, re.IGNORECASE):
        return "Sydney, Australia"
    elif re.search(r'\bMelbourne\b', clean, re.IGNORECASE):
        return "Melbourne, Australia"
    elif re.search(r'\bSingapore\b', clean, re.IGNORECASE):
        return "Singapore"
    elif re.search(r'\bTokyo\b', clean, re.IGNORECASE):
        return "Tokyo, Japan"
    elif re.search(r'\bShenzhen\b', clean, re.IGNORECASE):
        return "Shenzhen, China"
    elif re.search(r'\bS[ao]?o Paulo\b', clean, re.IGNORECASE):
        return "São Paulo, Brazil"
    elif re.search(r'\bStockholm\b', clean, re.IGNORECASE):
        return "Stockholm, Sweden"
    elif re.search(r'\bPrague\b', clean, re.IGNORECASE):
        if is_remote:
            return "Remote"
        else:
            return "Prague, Czech Republic"
    elif re.search(r'\bToronto\b', clean, re.IGNORECASE):
        return "Toronto, Canada"
    # St Louis
    elif re.search(r'\bSt\.?\s*Louis\b', clean, re.IGNORECASE):
        return "St. Louis, MO"
    # Austin focus (but not other TX cities)
    elif re.search(r'\bAustin\b', clean, re.IGNORECASE) or (re.search(r'\bTX\b', clean) and not re.search(r'\b(Abilene|Memphis|Starbase|Tulsa|Southaven)\b', clean, re.IGNORECASE)):
        if is_hybrid:
            return "Hybrid - Austin, TX"
        elif is_remote:
            return "Austin, TX / Remote"
        else:
            return "Austin, TX"
    # Bay Area / San Francisco
    elif re.search(r'\b(San Francisco|Bay Area|Mountain View|Palo Alto|San Mateo|Sunnyvale|Menlo Park)\b', clean, re.IGNORECASE):
        if is_hybrid:
            return "Hybrid - San Francisco, CA"
        elif is_remote:
            return "Remote (US)"
        else:
            return "San Francisco, CA"
    # New York
    elif re.search(r'\b(New York|Manhattan|NYC)\b', clean, re.IGNORECASE):
        if is_hybrid:
            return "Hybrid - New York, NY"
        elif is_remote:
            return "Remote (US)"
        else:
            return "New York, NY"
    # Remote detection: preserve explicit remote intent even when city/state is present.
    elif is_remote:
        if re.search(r'\b(India|Brazil|China|Canada|Mexico|UK|Netherlands|Sweden|Europe|Global|Worldwide|International)\b', clean, re.IGNORECASE):
            return "Remote"
        elif re.search(r'\bCA\b|\bSan Francisco\b|Bay Area', clean, re.IGNORECASE):
            return "Remote (US)"
        else:
            return "Remote (US)"
    # Generic US cities from extracted matches
    elif cities:
        return cities[0]
    # Fallback to generic US
    elif re.search(r'\b(USA|United States|US)\b', orig, re.IGNORECASE):
        return "United States"
    else:
        return None


def extract_locations(location_string: str) -> List[str]:
    """Extract all normalized locations from a location string.

    Handles multi-location roles by splitting on common separators (;, |, or/and)
    and normalizing each location independently. Removes duplicates.

    Args:
        location_string: Raw or normalized location string
            Examples:
            - "San Francisco, CA; New York, NY"
            - "Austin, TX or Remote"
            - "New York, NY and Cambridge, MA"
            - "Multiple Locations"

    Returns:
        List of normalized locations, deduplicated
        Examples:
        - ["San Francisco, CA", "New York, NY"]
        - ["Austin, TX", "Remote (US)"]
        - [] (if input is "Multiple Locations" or unrecognizable)

    Note:
        - Calls normalize_location() on each chunk independently
        - Returns empty list for generic multi-location strings like "Multiple Locations"
        - First location in the returned list is considered "primary" (used for bucket assignment)
    """
    if not location_string or not location_string.strip():
        return []

    # Split on common separators: semicolon, pipe, or/and keywords
    chunks = re.split(r'[;|]\s*|\s+(?:or|and)\s+', location_string, flags=re.IGNORECASE)

    locations = []
    seen = set()

    for chunk in chunks:
        chunk = chunk.strip()
        if not chunk or len(chunk) < 2:
            continue

        # Skip generic multi-location strings
        if chunk.lower() == "multiple locations":
            continue

        # Normalize this chunk independently
        normalized = normalize_location(chunk)

        # Add if valid and not duplicate
        if normalized and normalized not in seen:
            locations.append(normalized)
            seen.add(normalized)

    return locations
