"""Slug generation for ATS board discovery.

Generates possible ATS board slugs from company names for probing
Greenhouse, Lever, and Ashby APIs.
"""

import re
from typing import List

# Companies where the ATS slug doesn't follow naming conventions.
# Keys are lowercased company names; values are slug lists to prepend.
KNOWN_OVERRIDES = {
    'navan': ['tripactions'],
    'sonar': ['sonarsource'],
    'rigup': ['rigup', 'workrise'],
    'workrise': ['rigup', 'workrise'],
    'realtor.com': ['rdccareers'],
    'take-two interactive software': ['taketwo'],
    'take-two interactive': ['taketwo'],
}

# Generic slugs that match unrelated boards (false positives).
SLUG_BLOCKLIST = {'general', 'new', 'apex', 'test', 'demo', 'jobs', 'careers', 'app', 'api', 'www', 'embed'}

# Common corporate suffixes to strip before slug generation.
_SUFFIXES = [
    ', inc.', ', inc', ' inc.', ' inc',
    ', llc', ' llc',
    ', corp.', ', corp', ' corp.', ' corp',
    ', co.', ', co', ' co.', ' co',
    ', ltd.', ', ltd', ' ltd.', ' ltd',
    ' solutions', ' technologies', ' technology',
    ' labs', ' software', ' holdings', ' group', ' ai',
]


def generate_slugs(name: str) -> List[str]:
    """Generate possible ATS board slugs from a company name.

    Args:
        name: Company name (e.g. "Fox Robotics", "Diligent Robotics Inc")

    Returns:
        List of 1-5 unique slug variants to try against ATS APIs.
        Known overrides are prepended. Blocklisted slugs are filtered out.
    """
    if not name or not name.strip():
        return []

    cleaned = name.strip().lower()

    # Check for known overrides first
    overrides = KNOWN_OVERRIDES.get(cleaned, [])

    # Strip common suffixes
    stripped = cleaned
    for suffix in _SUFFIXES:
        if stripped.endswith(suffix):
            stripped = stripped[:-len(suffix)].strip()
            break  # Only strip one suffix

    # Generate slug variants from the stripped name
    # Replace non-alphanumeric with hyphens, collapse, strip
    hyphenated = re.sub(r'[^a-z0-9]+', '-', stripped).strip('-')
    concatenated = re.sub(r'[^a-z0-9]', '', stripped)

    slugs = []
    if hyphenated:
        slugs.append(hyphenated)
    if concatenated and concatenated != hyphenated:
        slugs.append(concatenated)
    # First word only (useful for multi-word names)
    if '-' in hyphenated:
        first_word = hyphenated.split('-')[0]
        if first_word and first_word not in slugs:
            slugs.append(first_word)

    # Prepend overrides (they take priority)
    result = list(overrides)
    for slug in slugs:
        if slug not in result:
            result.append(slug)

    # Filter out blocklisted and too-short slugs
    result = [s for s in result if s not in SLUG_BLOCKLIST and len(s) >= 2]

    return result


def generate_extended_slugs(name: str) -> List[str]:
    """Generate extended slug variants for deeper ATS probing.

    Calls base generate_slugs() then appends creative patterns commonly
    used by companies for their job board slugs.

    Args:
        name: Company name (e.g. "Acme Corp")

    Returns:
        List of unique slugs: base slugs + extended variants.
    """
    base = generate_slugs(name)
    if not base:
        return []

    # Use the concatenated form as the root for extended patterns
    cleaned = name.strip().lower()
    for suffix in _SUFFIXES:
        if cleaned.endswith(suffix):
            cleaned = cleaned[:-len(suffix)].strip()
            break
    root = re.sub(r'[^a-z0-9]', '', cleaned)

    if not root or len(root) < 2:
        return base

    # Extended patterns
    extended = [
        f'go{root}',
        f'{root}hq',
        f'join{root}',
        f'{root}careers',
        f'hire{root}',
        f'the{root}',
        f'{root}jobs',
        f'work-at-{root}',
    ]

    # Merge, preserving base order, dedup, filter blocklist
    result = list(base)
    for slug in extended:
        if slug not in result and slug not in SLUG_BLOCKLIST and len(slug) >= 2:
            result.append(slug)

    return result
