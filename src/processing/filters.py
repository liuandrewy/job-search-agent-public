"""Job filtering module.

Applies aggressive pre-LLM filters to reduce jobs sent for scoring.
Permissive-first title filtering: keep everything not excluded, rescue excluded titles that have an inclusion keyword.
"""

import re
from typing import List, Dict, Optional

from src.utils.logging_config import get_logger
from src.utils.source_parameters import get_param

logger = get_logger(__name__)


def _require_param(source: str, key: str):
    """Load a required parameter from source_parameters DB.

    Raises RuntimeError if not found - ensures DB is seeded before pipeline runs.
    """
    val = get_param(source, key)
    if val is None:
        raise RuntimeError(
            f"Required parameter '{source}.{key}' not found in source_parameters table. "
            f"Run: python scripts/seed_source_parameters.py"
        )
    return val


# Location patterns (case-insensitive) - loaded from source_parameters DB
# LOCAL: Austin/Texas jobs pass immediately
LOCAL_PATTERNS = _require_param('global_filters', 'local_patterns')

# REMOTE: "remote" or "anywhere" pass ONLY if not restricted to non-US
REMOTE_PATTERNS = _require_param('global_filters', 'remote_patterns')

# Non-US country/region indicators that disqualify remote jobs
NON_US_INDICATORS = _require_param('global_filters', 'non_us_indicators')

# ============================================================================
# LOCATION BUCKET PATTERNS
# ============================================================================
SF_NY_PATTERNS = _require_param('global_filters', 'sf_ny_patterns')

SF_NY_REGEX_PATTERNS = [r'\bsf\b']

SEATTLE_PATTERNS = [
    'seattle', 'bellevue', 'redmond', 'kirkland', 'tacoma', 'renton',
    'bothell', 'woodinville', 'issaquah', 'everett',
]

EXCLUDED_CITIES = _require_param('global_filters', 'excluded_cities')

NON_AUSTIN_TX_CITIES = ['dallas', 'houston', 'san antonio', 'fort worth', 'el paso']

# ============================================================================
# SEARCH TRACK KEYWORDS
# ============================================================================
SO_TRACK_KEYWORDS = _require_param('global_filters', 'so_track_keywords')

SO_TRACK_REGEX = [r'\bcos\s', r'\bgm\b']

OPS_DISQUALIFIERS = ['sales', 'customer', 'revenue', 'marketing', 'dev', 'ml',
                     'platform', 'it', 'hr', 'people', 'ai']

PM_AGENT_TRACK_KEYWORDS = _require_param('global_filters', 'pm_track_keywords')

PM_AGENT_TRACK_REGEX = [r'\bpm\b']

AUTOMATION_QUALIFIERS = ['manager', 'lead', 'head']

# ============================================================================
# PASS 1: Title substrings to EXCLUDE (case-insensitive substring match)
# ============================================================================
EXCLUDE_TITLE_SUBSTRINGS = _require_param('global_filters', 'title_exclude_substrings')

# ============================================================================
# Inclusion keywords — used to RESCUE excluded titles, not as a gate
# ============================================================================
INCLUDE_TITLE_SUBSTRINGS = _require_param('global_filters', 'title_include_primary')


# ============================================================================
# ROLE CATEGORY CLASSIFICATION
# Maps job titles into semantic buckets for analytics (heatmap, etc.)
# ============================================================================
ROLE_CATEGORY_MAP = [
    # Order matters: first match wins. More specific patterns first.
    ('chief of staff', 'Chief of Staff'),
    ('cos ', 'Chief of Staff'),
    ('cos,', 'Chief of Staff'),
    ('cos to', 'Chief of Staff'),

    ('corporate development', 'Corp Dev / M&A'),
    ('corp dev', 'Corp Dev / M&A'),
    ('m&a', 'Corp Dev / M&A'),
    ('post-merger', 'Corp Dev / M&A'),

    ('bizops', 'BizOps'),
    ('biz ops', 'BizOps'),
    ('business operations', 'BizOps'),

    ('product manager', 'Product'),
    ('product lead', 'Product'),
    ('product management', 'Product'),
    ('product ops', 'Product'),
    ('product operations', 'Product'),

    ('program manager', 'Program Management'),
    ('program director', 'Program Management'),
    ('program ops', 'Program Management'),
    ('pmo', 'Program Management'),

    ('strategic finance', 'Strategic Finance'),
    ('strat finance', 'Strategic Finance'),
    ('fp&a', 'Strategic Finance'),
    ('financial planning', 'Strategic Finance'),

    ('revenue operations', 'Rev Ops / GTM'),
    ('rev ops', 'Rev Ops / GTM'),
    ('revops', 'Rev Ops / GTM'),
    ('go-to-market', 'Rev Ops / GTM'),
    ('gtm', 'Rev Ops / GTM'),
    ('deal strategy', 'Rev Ops / GTM'),

    ('ai agent', 'AI / Agent'),
    ('agent builder', 'AI / Agent'),
    ('agent platform', 'AI / Agent'),
    ('agent ops', 'AI / Agent'),
    ('ai product', 'AI / Agent'),
    ('llm product', 'AI / Agent'),
    ('ml product', 'AI / Agent'),
    ('ai operations', 'AI / Agent'),

    ('strategy', 'Strategy'),
    ('strategic', 'Strategy'),
    ('planning', 'Strategy'),

    ('general manager', 'Operations'),
    ('operations', 'Operations'),
    ('operating partner', 'Operations'),
    ('transformation', 'Operations'),
    ('special projects', 'Operations'),
    ('initiatives', 'Operations'),
    ('head of', 'Operations'),
    ('director of ops', 'Operations'),
    ('vp operations', 'Operations'),

    ('growth', 'Growth'),

    ('marketplace', 'Operations'),
    ('enablement', 'Operations'),
    ('venture', 'Operations'),
    ('innovation', 'Operations'),
]


def classify_role_category(title: str) -> str:
    """
    Classify a job title into a semantic role category for analytics.

    Returns one of: 'Chief of Staff', 'Strategy', 'Operations', 'BizOps',
    'Product', 'Program Management', 'Strategic Finance', 'Rev Ops / GTM',
    'Corp Dev / M&A', 'AI / Agent', 'Growth', 'Other'
    """
    if not title:
        return 'Other'

    title_lower = title.lower()

    for pattern, category in ROLE_CATEGORY_MAP:
        if pattern in title_lower:
            return category

    return 'Other'


def assign_location_bucket(location: str, raw_location: Optional[str] = None) -> Optional[str]:
    """
    Returns 'austin', 'sf_ny', 'seattle', 'remote', or None (filtered out).

    Canonical precedence contract: austin > sf_ny > seattle > remote > None.
    Uses word-boundary regex for short patterns to avoid false positives.

    Args:
        location: Primary location to check (usually location_normalized)
        raw_location: Raw location string to fall back to if location is "Multiple Locations"

    For multi-location roles:
        - If location="Multiple Locations" and raw_location contains Austin -> return 'austin'
        - If location="Multiple Locations" and raw_location contains SF/NY -> return 'sf_ny'
        - Otherwise: check location as usual
    """
    if not location:
        return None

    location_lower = location.lower()

    # Special handling for "Multiple Locations": check raw location
    if location_lower == "multiple locations" and raw_location:
        # Recursively check the raw location
        return assign_location_bucket(raw_location, raw_location=None)

    # --- Check Austin first (highest priority) ---
    austin_match = _is_austin_location(location)

    # --- Check SF/NY ---
    sf_ny_match = any(p in location_lower for p in SF_NY_PATTERNS)
    if not sf_ny_match:
        sf_ny_match = any(re.search(p, location_lower) for p in SF_NY_REGEX_PATTERNS)
    if not sf_ny_match and (', ca' in location_lower or 'california' in location_lower):
        bay_area_cities = ['san francisco', 'palo alto', 'mountain view', 'menlo park', 'san mateo',
                           'sunnyvale', 'redwood city', 'san jose', 'oakland', 'berkeley']
        sf_ny_match = any(c in location_lower for c in bay_area_cities)

    # --- Check Seattle ---
    seattle_match = _is_seattle_location(location)

    # --- Check Remote ---
    remote_match = _is_remote_location(location)

    # --- Priority resolution ---
    if austin_match:
        return 'austin'
    if sf_ny_match:
        return 'sf_ny'
    if seattle_match:
        return 'seattle'
    if remote_match:
        return 'remote'

    has_excluded = any(c in location_lower for c in EXCLUDED_CITIES)
    has_non_us = any(ind in location_lower for ind in NON_US_INDICATORS)
    if has_excluded or has_non_us:
        return None

    # Unknown location - filter out (don't default to a named bucket)
    return None


def assign_location_bucket_multi(locations_list: List[str]) -> Optional[str]:
    """Assign location bucket based on ALL locations in a multi-location role.

    For multi-location roles, assigns based on the PRIMARY location (first in list),
    but considers all locations for future analytics.

    Priority (checked in order):
    1. If ANY location matches Austin patterns -> 'austin'
    2. Else if ANY location matches SF/NY patterns -> 'sf_ny'
    3. Else if ANY location matches Seattle patterns -> 'seattle'
    4. Else if ANY location matches Remote patterns -> 'remote'
    5. Else -> None (filtered)

    Canonical precedence contract: austin > sf_ny > seattle > remote > None.

    Args:
        locations_list: List of normalized location strings from extract_locations()
            Examples:
            - ["Austin, TX", "Remote (US)"] -> 'austin'
            - ["San Francisco, CA", "New York, NY"] -> 'sf_ny'
            - ["Seattle, WA", "Chicago, IL"] -> 'seattle'
            - ["Remote (US)", "Anywhere in US"] -> 'remote'
            - [] -> None

    Returns:
        'austin', 'sf_ny', 'seattle', 'remote', or None

    Note:
        Austin takes highest priority for roles that span multiple regions.
        This ensures roles like ["Austin, TX", "San Francisco, CA"] go to austin.
    """
    if not locations_list:
        return None

    # Check if ANY location is Austin (highest priority)
    for loc in locations_list:
        if loc and _is_austin_location(loc):
            return 'austin'

    # Check if ANY location is SF/NY
    for loc in locations_list:
        if loc and _is_sf_ny_location(loc):
            return 'sf_ny'

    # Check if ANY location is Seattle
    for loc in locations_list:
        if loc and _is_seattle_location(loc):
            return 'seattle'

    # Guardrail: if a multi-location role includes both Remote and an excluded city,
    # do not classify it as remote.
    location_lowers = [loc.lower() for loc in locations_list if loc]
    has_remote_location = any(
        any(pattern in loc for pattern in REMOTE_PATTERNS)
        for loc in location_lowers
    )
    has_excluded_city = any(
        any(city in loc for city in EXCLUDED_CITIES)
        for loc in location_lowers
    )
    if has_remote_location and has_excluded_city:
        return None

    # Check if ANY location is Remote
    for loc in locations_list:
        if loc and _is_remote_location(loc):
            return 'remote'

    # No match
    return None


def _is_seattle_location(location: str) -> bool:
    """Check if a single normalized location is in the Seattle metro area."""
    location_lower = location.lower()
    return any(p in location_lower for p in SEATTLE_PATTERNS)


def _is_sf_ny_location(location: str) -> bool:
    """Check if a single normalized location is in SF/NY region."""
    location_lower = location.lower()

    # Check SF/NY patterns from database
    sf_ny_match = any(p in location_lower for p in SF_NY_PATTERNS)
    if not sf_ny_match:
        sf_ny_match = any(re.search(p, location_lower) for p in SF_NY_REGEX_PATTERNS)

    return sf_ny_match


def _is_austin_location(location: str) -> bool:
    """Check if a single normalized location is in Austin/Texas scope."""
    location_lower = location.lower()

    # Austin check
    austin_match = any(p in location_lower for p in LOCAL_PATTERNS)
    if not austin_match and re.search(r'\btx\b', location_lower):
        austin_match = True
    if austin_match and 'austin' not in location_lower:
        if any(c in location_lower for c in NON_AUSTIN_TX_CITIES):
            austin_match = False

    return austin_match


def _is_remote_location(location: str) -> bool:
    """Check if a single normalized location is US-remote compatible."""
    location_lower = location.lower()

    remote_match = False
    if any(p in location_lower for p in REMOTE_PATTERNS):
        has_non_us = any(ind in location_lower for ind in NON_US_INDICATORS)
        has_excluded_city = any(c in location_lower for c in EXCLUDED_CITIES)
        if not has_non_us and not has_excluded_city:
            remote_match = True

    return remote_match


def assign_search_track(title: str, description_snippet: str = "") -> str:
    """
    Returns 'strategy_ops' or 'pm_agent_builder'.
    """
    title_lower = title.lower() if title else ''

    pm_match = any(k in title_lower for k in PM_AGENT_TRACK_KEYWORDS)
    if not pm_match:
        pm_match = any(re.search(p, title_lower) for p in PM_AGENT_TRACK_REGEX)
    if not pm_match and 'automation' in title_lower:
        pm_match = any(q in title_lower for q in AUTOMATION_QUALIFIERS)

    so_match = any(k in title_lower for k in SO_TRACK_KEYWORDS)
    if not so_match:
        so_match = any(re.search(p, title_lower) for p in SO_TRACK_REGEX)
    if not so_match and 'operations' in title_lower:
        so_match = not any(dq + ' operations' in title_lower or
                           dq + ' ops' in title_lower
                           for dq in OPS_DISQUALIFIERS)

    if so_match and pm_match:
        return 'strategy_ops'
    if pm_match:
        return 'pm_agent_builder'
    if so_match:
        return 'strategy_ops'

    return 'strategy_ops'


def filter_by_location(jobs: List[Dict]) -> List[Dict]:
    """
    Filter jobs by location bucket assignment.
    Jobs that get a bucket ('austin', 'sf_ny', 'seattle', or 'remote') pass through.
    Jobs with no bucket (None) are filtered out, including jobs with empty location.

    Args:
        jobs: List of job dicts with location field

    Returns:
        Jobs matching location criteria, tagged with location_bucket
    """
    initial_count = len(jobs)
    result = []

    for job in jobs:
        location = job.get('location', '')

        # If no location specified, filter it out (don't default to a named bucket)
        if not location:
            continue

        bucket = assign_location_bucket(location)
        if bucket is not None:
            job['location_bucket'] = bucket
            result.append(job)

    filtered_count = initial_count - len(result)
    logger.info(f"Location filter: {initial_count} -> {len(result)} ({filtered_count} removed)")

    return result


def filter_by_title_exclusion(jobs: List[Dict]) -> List[Dict]:
    """
    Remove jobs with titles containing excluded substrings.

    Logic (permissive-first):
    1. Context exclusion (e.g. "operations" + "retail") → always DROP
    2. Standard exclusion keyword hit → rescued if title also has an
       inclusion keyword, otherwise DROP
    3. No exclusion match → KEEP

    Jobs that survive are tagged with role_tier, search_track, and
    role_category for downstream use.

    Args:
        jobs: List of job dicts with title field

    Returns:
        Jobs not matching any exclusion substrings (or rescued by inclusion override)
    """
    initial_count = len(jobs)
    result = []
    override_count = 0

    for job in jobs:
        title = job.get('title', '')

        if not title:
            result.append(job)
            continue

        # Check context exclusions FIRST (they always exclude)
        if has_context_exclusion(title):
            # Genuinely bad job with disqualifying context, drop it
            pass
        elif has_excluded_substring(title):
            # Standard exclusion - but can be rescued by inclusion
            if has_included_substring(title):
                # Legitimate rescue case
                result.append(job)
                override_count += 1
            # else: genuinely excluded, drop it
        else:
            # No exclusion match at all, keep it
            result.append(job)

    # Tag survivors with role metadata
    for job in result:
        title = job.get('title', '')
        job['role_tier'] = 'primary'
        job['search_track'] = assign_search_track(title)
        job['role_category'] = classify_role_category(title)

    filtered_count = initial_count - len(result)
    logger.info(f"Title filter: {initial_count} -> {len(result)} "
                f"({filtered_count} removed, {override_count} rescued by inclusion override)")

    return result


def filter_by_title_inclusion(jobs: List[Dict]) -> List[Dict]:
    """
    DEPRECATED — kept for backward compatibility.

    Previously Pass 2 that required an inclusion keyword. Now the exclusion
    filter is the only gate (permissive-first design). This function is a
    pass-through that tags jobs and returns them unchanged.
    """
    for job in jobs:
        title = job.get('title', '')
        if title:
            job['role_tier'] = 'primary'
            job['search_track'] = assign_search_track(title)
            job['role_category'] = classify_role_category(title)
    return jobs


def apply_hard_filters_with_stats(jobs: List[Dict]) -> Dict:
    """
    Same as apply_hard_filters but returns intermediate counts.

    Returns:
        {
            'passed': [...],  # The filtered list (same as apply_hard_filters output)
            'stats': {
                'total_before_filters': 397,
                'passed_location': 220,
                'passed_title_exclusion': 156,
                'passed_title_inclusion': 43,
                'primary_roles': 43,
            }
        }
    """
    stats = {'total_before_filters': len(jobs)}

    after_location = filter_by_location(jobs)
    stats['passed_location'] = len(after_location)

    after_title = filter_by_title_exclusion(after_location)
    stats['passed_title_exclusion'] = len(after_title)
    # Inclusion pass is now a no-op (permissive-first design)
    stats['passed_title_inclusion'] = len(after_title)
    stats['primary_roles'] = len(after_title)

    logger.info(f"Filter stats: {stats}")

    return {
        'passed': after_title,
        'stats': stats
    }


def is_valid_location(location: str) -> bool:
    """
    Check if location matches criteria using two-bucket logic:
    1. LOCAL: Austin/Texas jobs pass immediately
    2. REMOTE: "remote"/"anywhere" pass only if not restricted to non-US

    Args:
        location: Location string from job posting

    Returns:
        True if location is valid
    """

    if not location:
        return False

    location_lower = location.lower()

    # Bucket 1: LOCAL match (Austin/Texas)
    for pattern in LOCAL_PATTERNS:
        if pattern in location_lower:
            return True

    # Check for standalone "TX" (word boundary to avoid matching "text", "context", etc.)
    if re.search(r'\btx\b', location_lower):
        return True

    # Bucket 2: REMOTE match (only if not non-US restricted)
    is_remote = any(pattern in location_lower for pattern in REMOTE_PATTERNS)
    if is_remote:
        # Check if it's restricted to a non-US location
        has_non_us = any(indicator in location_lower for indicator in NON_US_INDICATORS)
        if not has_non_us:
            return True

    # Everything else fails
    return False


def _word_boundary_match(word: str, text: str) -> bool:
    """Check if `word` appears in `text` as a whole word (not inside another word).

    Uses regex word boundaries for short words (<=4 chars) that are prone to
    substring collisions (e.g., 'it' inside 'capacity', 'intern' inside 'international').
    Longer words use plain substring match for speed.
    """
    if len(word) <= 6:
        return bool(re.search(r'\b' + re.escape(word) + r'\b', text))
    return word in text


# Patterns that override context exclusion even when keyword+disqualifier match.
# E.g., "Associate Director of Operations" has operations+associate but is legitimate.
_CONTEXT_EXCLUSION_OVERRIDES = [
    'associate director',
    'associate vice president',
    'associate vp',
    'head of strategy',
    'head of operations',
]

# Strong S&O signals that override context exclusion for 'operations'.
# If title has operations + one of these, the context exclusion for operations is skipped.
# E.g., "Senior Strategy and Operations Manager, YouTube Marketing" has operations+marketing
# context exclude, but "strategy" proves it's a real S&O role.
_OPERATIONS_STRONG_SIGNALS = [
    'strategy', 'strategic', 'bizops', 'biz ops', 'chief of staff',
    'business operations', 's&o',
]


def has_context_exclusion(title: str) -> bool:
    """Check if title matches a context-specific exclusion pattern.

    Returns True if title contains an inclusion keyword BUT also contains
    a context qualifier that makes it genuinely bad (e.g., "retail operations").

    This prevents false positives where broad inclusion keywords like "operations"
    or "program manager" appear in clearly disqualifying contexts.

    Short disqualifier words (<=6 chars) use word-boundary matching to avoid
    substring collisions (e.g., 'it' inside 'capacity').

    Args:
        title: Job title string

    Returns:
        True if title should be excluded due to context
    """
    if not title:
        return False

    title_lower = title.lower()

    # Check overrides first — these patterns are always allowed
    if any(override in title_lower for override in _CONTEXT_EXCLUSION_OVERRIDES):
        return False

    context_excludes = get_param('global_filters', 'title_context_excludes', default={})

    for keyword, disqualifiers in context_excludes.items():
        if keyword in title_lower:
            if any(_word_boundary_match(dq, title_lower) for dq in disqualifiers):
                # For 'operations' keyword, skip exclusion if a strong S&O signal
                # is present AND the role level is manager+ (not associate/analyst)
                if keyword == 'operations' and any(
                    sig in title_lower for sig in _OPERATIONS_STRONG_SIGNALS
                ) and re.search(
                    r'\b(manager|director|lead|head|vp|vice president|principal|senior manager)\b',
                    title_lower
                ):
                    continue
                return True

    return False


def has_excluded_substring(title: str) -> bool:
    """
    Check if title contains any excluded substring.

    Short keywords (<=6 chars) use word-boundary matching to avoid collisions
    like 'intern' matching inside 'international'.

    Args:
        title: Job title string

    Returns:
        True if title should be excluded
    """
    if not title:
        return False

    title_lower = title.lower()
    for exclude in EXCLUDE_TITLE_SUBSTRINGS:
        if _word_boundary_match(exclude, title_lower):
            return True

    return False


def has_included_substring(title: str) -> bool:
    """
    Check if title contains at least one included substring.

    Args:
        title: Job title string

    Returns:
        True if title contains a required keyword
    """
    if not title:
        return False

    title_lower = title.lower()

    for include in INCLUDE_TITLE_SUBSTRINGS:
        if include in title_lower:
            return True

    return False


def compute_title_filter_pass(title: str) -> bool:
    """Evaluate whether a title passes the title filter.

    Permissive-first logic:
    1. Context exclusion → always False
    2. Standard exclusion with no inclusion rescue → False
    3. Everything else (no exclusion, or excluded but rescued by inclusion) → True
    """
    if not title or not title.strip():
        return False

    # Check context exclusions first - if matched, always exclude
    if has_context_exclusion(title):
        return False

    # Standard exclusion - only fails if no inclusion keyword rescues it
    if has_excluded_substring(title) and not has_included_substring(title):
        return False

    return True


def get_role_tier(title: str) -> str:
    """
    Determine the role tier for a job title.

    Args:
        title: Job title string

    Returns:
        'primary' if title matches inclusion keywords,
        'none' if no match
    """
    if not title:
        return 'none'

    title_lower = title.lower()

    for include in INCLUDE_TITLE_SUBSTRINGS:
        if include in title_lower:
            return 'primary'

    return 'none'
