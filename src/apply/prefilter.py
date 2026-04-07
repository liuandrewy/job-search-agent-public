"""Deterministic pre-filter for auto-apply queue.

Pure regex + arithmetic + set lookup. No LLM involved.

Usage:
    from src.apply.prefilter import prefilter
    outcome, reason = prefilter(job)
    # outcome: 'pass', 'hide', 'skip', 'manual'
"""

from __future__ import annotations

import re
from typing import Optional

# ---------------------------------------------------------------------------
# JD-based salary extraction (shared with orchestrator)
# ---------------------------------------------------------------------------

_SALARY_RE = re.compile(
    r'\$\s*([\d,]+(?:\.\d+)?)\s*([kK])?\b'
    r'|\b([\d,]+(?:\.\d+)?)\s*[kK]\b',
)


def extract_salaries_from_text(text: str) -> list[int]:
    """Extract salary-like dollar amounts from text, filtered to $30K-$1M."""
    amounts: list[int] = []
    for m in _SALARY_RE.finditer(text):
        if m.group(1):
            raw = m.group(1).replace(',', '')
            num = float(raw)
            if m.group(2):  # K suffix
                num *= 1000
        elif m.group(3):
            raw = m.group(3).replace(',', '')
            num = float(raw) * 1000
        else:
            continue
        val = int(num)
        if 30_000 <= val <= 1_000_000:
            amounts.append(val)
    return amounts

# ---------------------------------------------------------------------------
# Title auto-hide patterns
# ---------------------------------------------------------------------------

# Talent pools / general interest postings
_TALENT_POOL = re.compile(
    r'(talent\s+pool|future\s+opportunit|general\s+interest'
    r'|open\s+application|build\s+your\s+(own\s+)?role'
    r'|create\s+your\s+(own\s+)?role|your\s+dream\s+job'
    r'|keep\s+me\s+in\s+the\s+loop|general\s+consideration'
    r'|opportunistic\s+position)',
    re.IGNORECASE,
)

# FP&A titles
_FPA = re.compile(
    r'\bFP&A\b|financial\s+planning\s+&?\s*analysis',
    re.IGNORECASE,
)

# Contract / temp / fixed-term
_CONTRACT = re.compile(
    r'\b(contract|contractor|temp\b|temporary|fixed.?term|FTC)\b',
    re.IGNORECASE,
)

# Project Manager and Program Manager (but NOT Product Manager)
# "Product Manager" is OK. "Project Manager" and "Program Manager" are not.
_PROJECT_PROGRAM_MGR = re.compile(
    r'\b(project|program)\s+manager\b',
    re.IGNORECASE,
)

# S&OP (supply chain planning)
_SANOP = re.compile(
    r'\bS&OP\b|supply\s+chain\s+planning',
    re.IGNORECASE,
)

TITLE_HIDE_PATTERNS = [
    (_TALENT_POOL, 'Talent pool / general interest posting'),
    (_FPA, 'FP&A title (auto-hide)'),
    (_CONTRACT, 'Contract/temp/fixed-term title (auto-hide)'),
    (_PROJECT_PROGRAM_MGR, 'Project/Program Manager title (auto-hide)'),
    (_SANOP, 'S&OP / supply chain planning title (auto-hide)'),
]

# ---------------------------------------------------------------------------
# Domain keyword auto-hide patterns (checked against JD / title)
# ---------------------------------------------------------------------------

_ERP_NETSUITE = re.compile(
    r'\b(ERP|NetSuite|SAP\b|Oracle\s+(ERP|Financials)|Dynamics\s+365'
    r'|Sage\s+Intacct|JDA)\b',
    re.IGNORECASE,
)

_CLINICAL_HEALTHCARE = re.compile(
    r'\b(clinical\s+(fluency|experience|background|operations)'
    r'|healthcare\s+domain|medical\s+device|patient\s+care'
    r'|nursing|HIPAA\s+compliance|EMR\b|EHR\b)\b',
    re.IGNORECASE,
)

_PE_MA = re.compile(
    r'\b(private\s+equity|M&A\s+(transaction|integration|deal)'
    r'|PE\s+deal|leveraged\s+buyout|due\s+diligence\s+lead)\b',
    re.IGNORECASE,
)

_LENDING_LOAN = re.compile(
    r'\b(lending|loan\s+(servicing|origination|ops)'
    r'|mortgage\s+underwriting|credit\s+risk\s+model)\b',
    re.IGNORECASE,
)

DOMAIN_HIDE_PATTERNS = [
    (_ERP_NETSUITE, 'Domain mismatch: ERP/NetSuite implementation'),
    (_CLINICAL_HEALTHCARE, 'Domain mismatch: clinical/healthcare'),
    (_PE_MA, 'Domain mismatch: PE/M&A transactions'),
    (_LENDING_LOAN, 'Domain mismatch: lending/loan ops'),
]

# ---------------------------------------------------------------------------
# Salary floors by location bucket
# ---------------------------------------------------------------------------

SALARY_FLOOR: dict[str, int] = {
    'austin': 175_000,
    'remote': 175_000,
    'seattle': 170_000,
    'chi_atl': 170_000,
    'sf_ny': 200_000,
}

# ---------------------------------------------------------------------------
# Blocked companies
# ---------------------------------------------------------------------------

BLOCKED_COMPANIES: set[str] = {
    'doordash',
}

# ---------------------------------------------------------------------------
# Main pre-filter function
# ---------------------------------------------------------------------------


def prefilter(
    job: dict,
    applied_company_ids: Optional[set] = None,
) -> tuple[str, Optional[str]]:
    """Deterministic pre-filter for a single job.

    Args:
        job: Job dict with keys: title, company_name, company_id,
             salary_min, salary_max, _location_bucket, _ats_provider,
             description_full (optional).
        applied_company_ids: Set of company_id UUIDs already applied to.

    Returns:
        ('pass', None) — job passes all checks
        ('hide', reason) — auto-hide with reason
        ('skip', reason) — skip but keep visible
        ('manual', reason) — route to manual pile
    """
    title = job.get('title') or ''
    company_name = job.get('company_name') or ''
    company_lower = company_name.lower().strip()

    # 1. Blocked companies → skip (not hide)
    if company_lower in BLOCKED_COMPANIES:
        return ('skip', f'Blocked company: {company_name}')

    # 2. Company dedup
    if applied_company_ids:
        cid = job.get('company_id')
        if cid and cid in applied_company_ids:
            return ('skip', 'Already applied to company')

    # 3. Title auto-hide
    for pattern, reason in TITLE_HIDE_PATTERNS:
        if pattern.search(title):
            return ('hide', reason)

    # 4. Domain keyword auto-hide (check title + description)
    jd_text = job.get('description_full') or ''
    combined_text = f"{title} {jd_text}"
    for pattern, reason in DOMAIN_HIDE_PATTERNS:
        if pattern.search(combined_text):
            return ('hide', reason)

    # 5. Salary floor check — JD text only (DB salary_max is unreliable)
    bucket = job.get('_location_bucket') or ''
    jd_text = job.get('description_full') or ''
    if bucket and jd_text:
        floor = SALARY_FLOOR.get(bucket)
        if floor:
            jd_salaries = extract_salaries_from_text(jd_text)
            if jd_salaries:
                top_salary = max(jd_salaries)
                if top_salary < floor:
                    return ('hide', f'JD salary ${top_salary:,} below ${floor:,} {bucket} floor')

    return ('pass', None)
