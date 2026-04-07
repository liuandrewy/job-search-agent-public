"""Shared utilities for fuzzy deduplication.

Used by both the retroactive batch merge script (Phase 1) and the
pipeline's mark_title_duplicates fuzzy pass (Phase 2).
"""

import re
from difflib import SequenceMatcher
from typing import Dict, FrozenSet, List, Set, Tuple

SENIORITY_WORDS: FrozenSet[str] = frozenset({
    "senior", "junior", "lead", "principal", "staff",
    "associate", "intern", "head", "chief", "executive",
    "entry", "mid", "founding", "director",
})

LEVEL_TOKENS: FrozenSet[str] = frozenset({
    "i", "ii", "iii", "iv", "v", "vi",
    "1", "2", "3", "4", "5", "6",
})

# Title abbreviation expansions — order matters (longer patterns first)
_TITLE_REPLACEMENTS = [
    ("senior vice president", "senior vice president"),  # anchor
    ("executive vice president", "executive vice president"),  # anchor
    ("svp ", "senior vice president "),
    ("svp,", "senior vice president,"),
    ("evp ", "executive vice president "),
    ("evp,", "executive vice president,"),
    ("vp ", "vice president "),
    ("vp,", "vice president,"),
    ("v.p.", "vice president"),
    ("sr.", "senior"),
    ("sr ", "senior "),
    ("jr.", "junior"),
    ("jr ", "junior "),
    ("mgr.", "manager"),
    ("mgr ", "manager "),
    ("mgr,", "manager,"),
    ("mgmt", "management"),
    ("dir.", "director"),
    ("dir ", "director "),
    ("assoc.", "associate"),
    ("assoc ", "associate "),
    ("coord.", "coordinator"),
    ("coord ", "coordinator "),
    ("eng.", "engineer"),
    ("eng ", "engineer "),
    ("ops", "operations"),
    ("dev ", "development "),
    ("admin ", "administration "),
    ("&", "and"),
    (" - ", " "),
]

# Company suffix patterns to strip
_COMPANY_SUFFIXES = re.compile(
    r"\b(inc\.?|llc|ltd\.?|corp\.?|corporation|co\.?|company|"
    r"technologies|technology|industries|labs|software|holdings|group|"
    r"careers|jobs|hiring)\b",
    re.IGNORECASE,
)

_COMPANY_ALIAS_MAP = {
    "gomotive": "motive",
    "doordashusa": "doordash",
    "crusoeenergy": "crusoe",
    "commureathelas": "commure",
    "realtorcomcareers": "realtorcom",
    "happyrobotai": "happyrobot",
    "andurilindustries": "anduril",
    "worldlabs": "world",
    "sonarsource": "sonar",
}


def normalize_title_for_dedup(title: str) -> str:
    """Normalize a job title for fuzzy dedup comparison.

    Expands abbreviations, strips punctuation, collapses whitespace.
    Matches the logic in supabase_client._normalize_title_for_dedup.
    """
    if not title:
        return ""
    t = title.strip().lower()
    for old, new in _TITLE_REPLACEMENTS:
        t = t.replace(old, new)
    t = re.sub(r"[^\w\s]", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def normalize_company_for_dedup(company_name: str) -> str:
    """Normalize a company name for dedup grouping.

    Strips suffixes (Inc, LLC, etc.), applies alias map, removes non-alphanum.
    """
    if not company_name:
        return ""
    t = company_name.strip().lower()
    t = t.replace("&", " and ")
    t = _COMPANY_SUFFIXES.sub("", t)
    t = re.sub(r"[^a-z0-9 ]", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    # Remove spaces for final key (consistent with identity_phase_a)
    key = t.replace(" ", "")
    return _COMPANY_ALIAS_MAP.get(key, key)


def compute_title_similarity(norm_a: str, norm_b: str) -> float:
    """Compute SequenceMatcher ratio between two normalized titles."""
    if not norm_a or not norm_b:
        return 0.0
    return SequenceMatcher(None, norm_a, norm_b).ratio()


def is_seniority_or_level_difference(norm_a: str, norm_b: str) -> bool:
    """Return True if the ONLY difference between titles is seniority/level words.

    This guards against merging genuinely different roles like
    "Senior Manager" and "Manager" or "Strategy Analyst II" and "Strategy Analyst III".
    """
    words_a = set(norm_a.split())
    words_b = set(norm_b.split())
    diff = words_a.symmetric_difference(words_b)
    if not diff:
        return False  # identical titles — not a seniority difference
    return diff.issubset(SENIORITY_WORDS | LEVEL_TOKENS)


# C-suite acronyms that are genuinely different roles
_CSUITE_PATTERN = re.compile(r"\bc[a-z]o\b")

# Common 2-letter location/state codes that appear as trailing tokens
_LOCATION_CODES = frozenset({
    "ny", "sf", "la", "dc", "tx", "ca", "wa", "co", "il", "ma",
    "fl", "ga", "nc", "pa", "oh", "nj", "va", "az", "mn", "or",
    "ct", "md", "wi", "tn", "mo", "in", "mi", "ut", "nv",
    "uk", "eu", "us", "apac", "emea", "latam",
})

# Function prefixes that change the role meaning
_FUNCTION_PREFIXES = frozenset({"gtm", "revenue", "sales", "marketing", "product", "engineering"})


def is_false_positive_match(norm_a: str, norm_b: str) -> bool:
    """Return True if two similar titles are actually different roles.

    Catches patterns that pass the similarity threshold but are genuinely
    different jobs:
    - C-suite differences: "Chief of Staff to CEO" vs "Chief of Staff to COO"
    - Function prefix differences: "S&O Manager" vs "GTM S&O Manager"
    - Location tag differences: "PM (NY)" vs "PM (SF)"
    """
    # C-suite acronym difference
    csuite_a = set(_CSUITE_PATTERN.findall(norm_a))
    csuite_b = set(_CSUITE_PATTERN.findall(norm_b))
    if csuite_a and csuite_b and csuite_a != csuite_b:
        return True

    # Function prefix difference (one has "gtm" etc. and the other doesn't)
    words_a = set(norm_a.split())
    words_b = set(norm_b.split())
    diff = words_a.symmetric_difference(words_b)
    if diff and diff.issubset(_FUNCTION_PREFIXES):
        return True

    # Location code difference: if only difference is a trailing location code
    # e.g. "product manager ny" vs "product manager sf"
    if diff and diff.issubset(_LOCATION_CODES):
        return True

    return False


def build_merge_groups(
    jobs: List[Dict],
    threshold: float = 0.95,
) -> List[List[Dict]]:
    """Build connected-component merge groups from a list of same-company jobs.

    Uses Union-Find to build transitive closure of fuzzy title matches.

    Args:
        jobs: List of job dicts (must have 'title' key)
        threshold: Minimum normalized title similarity to consider a match

    Returns:
        List of groups, where each group is a list of job dicts.
        Only groups with >=2 members are returned.
    """
    n = len(jobs)
    if n < 2:
        return []

    # Pre-compute normalized titles
    norms = [normalize_title_for_dedup(j.get("title", "")) for j in jobs]

    # Union-Find
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    # Build edges
    for i in range(n):
        for j in range(i + 1, n):
            if not norms[i] or not norms[j]:
                continue
            sim = compute_title_similarity(norms[i], norms[j])
            if (
                sim >= threshold
                and not is_seniority_or_level_difference(norms[i], norms[j])
                and not is_false_positive_match(norms[i], norms[j])
            ):
                union(i, j)

    # Collect groups
    groups: Dict[int, List[int]] = {}
    for i in range(n):
        root = find(i)
        groups.setdefault(root, []).append(i)

    # Only return groups with 2+ members
    return [[jobs[i] for i in indices] for indices in groups.values() if len(indices) >= 2]
