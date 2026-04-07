"""Deterministic pre-submit validator for auto-apply forms.

All checks are pure Python — no LLM involved. Validates filled form
fields against PROFILE values before submission.

Usage:
    from src.apply.validator import validate_fields
    result = validate_fields(fields, job)
    if not result.passed:
        for issue in result.issues:
            print(f"[{issue.severity}] {issue.category}: {issue.message}")
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from src.apply.answer_profile import PROFILE

# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class Issue:
    """A single validation issue."""
    category: str       # identity, zip, required, salary, qualification, url, education
    message: str
    severity: str       # 'block' or 'note'
    field_id: str = ''


@dataclass
class ValidateResult:
    """Result of running all validation checks."""
    passed: bool
    issues: list[Issue] = field(default_factory=list)
    fields_checked: int = 0


# ---------------------------------------------------------------------------
# Compiled patterns
# ---------------------------------------------------------------------------

# Field label patterns for classification
_FIRST_NAME_RE = re.compile(r'\bfirst\s*name\b', re.I)
_LAST_NAME_RE = re.compile(r'\blast\s*name\b', re.I)
_EMAIL_RE = re.compile(r'\be-?mail\b', re.I)
_PHONE_RE = re.compile(r'\bphone\b|\bmobile\b|\bcell\b', re.I)
_ZIP_RE = re.compile(r'\bzip\b|\bpostal\b', re.I)
_SALARY_RE = re.compile(
    r'\b(salary|compensation|pay)\s*(expectations?|requirements?|desired|range)\b'
    r'|\b(desired|expected|target)\s*(salary|compensation|pay)\b',
    re.I,
)
_LINKEDIN_RE = re.compile(r'\blinkedin\b', re.I)
_GRAD_YEAR_RE = re.compile(r'\b(graduation|grad)\s*(year|date)\b|\byear\s*(of\s*)?(graduation|grad)\b', re.I)

# Qualification stretch patterns — questions where answering "Yes" would be
# dishonest given the candidate's ~1 year PM experience.
_STRETCH_PATTERNS = [
    re.compile(r'(3|4|5|6|7|8|9|10)\+?\s*years?\s*(of\s*)?(product\s+manage|PM\b)', re.I),
    re.compile(r'(5|6|7|8|9|10)\+?\s*years?\s*(of\s*)?(project\s+manage|program\s+manage)', re.I),
    re.compile(r'(5|6|7|8|9|10)\+?\s*years?\s*(of\s*)?engineer', re.I),
    re.compile(r'(3|4|5|6|7|8|9|10)\+?\s*years?\s*(of\s*)?(hardware|firmware|embedded)', re.I),
]

# Salary parsing: captures number and optional K suffix separately
_SALARY_VALUE_RE = re.compile(r'\$?\s*([\d,]+(?:\.\d+)?)\s*([Kk])?')

# Expected PROFILE values (digits only for phone comparison)
_EXPECTED_PHONE_DIGITS = re.compile(r'\D', re.I).sub('', PROFILE.get('phone', ''))
_EXPECTED_EMAIL = (PROFILE.get('email') or '').lower()
_EXPECTED_FIRST = (PROFILE.get('name') or '').split()[0].lower() if PROFILE.get('name') else ''
_EXPECTED_LAST = (PROFILE.get('name') or '').split()[-1].lower() if PROFILE.get('name') else ''


# ---------------------------------------------------------------------------
# Main validation function
# ---------------------------------------------------------------------------


def validate_fields(fields: list[dict], job: dict) -> ValidateResult:
    """Validate form fields against PROFILE and job context.

    Args:
        fields: List of field dicts, each with keys:
            - id (str): field reference / selector
            - label (str): human-readable label or question text
            - value (str): current field value
            - required (bool): whether field is required
            - select_display (str, optional): displayed select text
        job: Job dict with salary_min, salary_max, _location_bucket, etc.

    Returns:
        ValidateResult with passed=True if no blocking issues.
    """
    issues: list[Issue] = []
    checked = 0

    for f in fields:
        label = (f.get('label') or f.get('text') or '').strip()
        value = (f.get('value') or f.get('select_display') or '').strip()
        fid = f.get('id') or ''
        required = f.get('required', False)

        checked += 1

        # --- Identity checks ---
        if _FIRST_NAME_RE.search(label):
            if value and value.lower() != _EXPECTED_FIRST:
                issues.append(Issue(
                    category='identity',
                    message=f'First name "{value}" does not match PROFILE "{_EXPECTED_FIRST}"',
                    severity='block',
                    field_id=fid,
                ))

        if _LAST_NAME_RE.search(label):
            if value and value.lower() != _EXPECTED_LAST:
                issues.append(Issue(
                    category='identity',
                    message=f'Last name "{value}" does not match PROFILE "{_EXPECTED_LAST}"',
                    severity='block',
                    field_id=fid,
                ))

        if _EMAIL_RE.search(label) and not _ZIP_RE.search(label):
            if value and value.lower() != _EXPECTED_EMAIL:
                issues.append(Issue(
                    category='identity',
                    message=f'Email "{value}" does not match PROFILE "{_EXPECTED_EMAIL}"',
                    severity='block',
                    field_id=fid,
                ))

        if _PHONE_RE.search(label):
            value_digits = re.sub(r'\D', '', value)
            if value_digits and value_digits != _EXPECTED_PHONE_DIGITS:
                issues.append(Issue(
                    category='identity',
                    message=f'Phone digits "{value_digits}" do not match PROFILE "{_EXPECTED_PHONE_DIGITS}"',
                    severity='block',
                    field_id=fid,
                ))

        # --- Zip check ---
        if _ZIP_RE.search(label):
            if value and value.strip() != '00000':
                issues.append(Issue(
                    category='zip',
                    message=f'Zip "{value}" should be 00000',
                    severity='block',
                    field_id=fid,
                ))

        # --- Required fields ---
        if required and not value:
            issues.append(Issue(
                category='required',
                message=f'Required field "{label}" is empty',
                severity='block',
                field_id=fid,
            ))

        # --- Salary range ---
        if _SALARY_RE.search(label) and value:
            salary_val = _parse_salary(value)
            if salary_val is not None:
                if salary_val < 180_000 or salary_val > 220_000:
                    issues.append(Issue(
                        category='salary',
                        message=f'Salary ${salary_val:,} outside $180K-$220K range',
                        severity='block',
                        field_id=fid,
                    ))

        # --- Qualification honesty ---
        for pattern in _STRETCH_PATTERNS:
            if pattern.search(label):
                if value and value.lower() in ('yes', 'true', 'y'):
                    issues.append(Issue(
                        category='qualification',
                        message=f'Answered "Yes" to stretch question: "{label}"',
                        severity='block',
                        field_id=fid,
                    ))
                break  # Only match first pattern

        # --- URL format ---
        if _LINKEDIN_RE.search(label) and value:
            if not value.startswith('https://'):
                issues.append(Issue(
                    category='url',
                    message=f'LinkedIn URL "{value}" missing https:// prefix',
                    severity='block',
                    field_id=fid,
                ))

        # --- Education: graduation year ---
        if _GRAD_YEAR_RE.search(label) and value:
            try:
                year = int(re.search(r'\d{4}', value).group())
                if year < 2009 or year > 2016:
                    issues.append(Issue(
                        category='education',
                        message=f'Graduation year {year} outside 2009-2016 range',
                        severity='block',
                        field_id=fid,
                    ))
            except (AttributeError, ValueError):
                pass  # Can't parse year — not a blocking issue

    has_blocker = any(iss.severity == 'block' for iss in issues)
    return ValidateResult(
        passed=not has_blocker,
        issues=issues,
        fields_checked=checked,
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _parse_salary(value: str) -> Optional[int]:
    """Parse a salary string to an integer.

    Handles formats: "$200K", "$200,000", "200000", "$200k", "200K", "$200k".
    Returns None if unparseable.
    """
    m = _SALARY_VALUE_RE.search(value)
    if not m:
        return None
    num_str = m.group(1).replace(',', '')
    try:
        num = float(num_str)
    except ValueError:
        return None

    # Group 2 captures the K/k suffix if present
    has_k = m.group(2) is not None
    if has_k and num < 1_000:
        num *= 1_000

    return int(num)
