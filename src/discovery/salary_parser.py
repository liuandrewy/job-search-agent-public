"""Salary parsing utilities for job scrapers.

Normalizes salary information from various ATS formats into a standard schema:
- salary_min: int (yearly, in dollars)
- salary_max: int (yearly, in dollars)
- salary_currency: str (default 'USD')
- salary_text: str (original text for display)
"""

import html
import re
from typing import Dict, Optional, Tuple

# Multipliers to convert to yearly salary
INTERVAL_MULTIPLIERS = {
    'yearly': 1,
    'year': 1,
    'annual': 1,
    'annually': 1,
    'monthly': 12,
    'month': 12,
    'weekly': 52,
    'week': 52,
    'hourly': 2080,  # 40 hrs/week * 52 weeks
    'hour': 2080,
    'hr': 2080,
}


def parse_salary_range(
    min_val: Optional[float] = None,
    max_val: Optional[float] = None,
    currency: str = 'USD',
    interval: str = 'yearly',
    text: Optional[str] = None,
) -> Dict:
    """
    Parse structured salary data into normalized format.

    Args:
        min_val: Minimum salary value
        max_val: Maximum salary value
        currency: Currency code
        interval: Pay interval (yearly, monthly, hourly, etc.)
        text: Original text for display

    Returns:
        Dict with salary_min, salary_max, salary_currency, salary_text
    """
    result = {
        'salary_min': None,
        'salary_max': None,
        'salary_currency': currency.upper() if currency else 'USD',
        'salary_text': text,
    }

    # Get multiplier for interval
    interval_lower = (interval or 'yearly').lower()
    multiplier = INTERVAL_MULTIPLIERS.get(interval_lower, 1)

    if min_val is not None:
        result['salary_min'] = int(float(min_val) * multiplier)
    if max_val is not None:
        result['salary_max'] = int(float(max_val) * multiplier)

    # Generate display text if not provided
    if not result['salary_text'] and (result['salary_min'] or result['salary_max']):
        result['salary_text'] = format_salary_text(
            result['salary_min'],
            result['salary_max'],
            result['salary_currency']
        )

    return result


def parse_salary_text(text: str) -> Dict:
    """
    Parse salary from free-form text.

    Handles formats like:
    - "$120,000 - $150,000"
    - "$120k-150k/year"
    - "120000-150000 USD"
    - "$50/hr"

    Args:
        text: Free-form salary text

    Returns:
        Dict with salary_min, salary_max, salary_currency, salary_text
    """
    if not text:
        return {'salary_min': None, 'salary_max': None, 'salary_currency': 'USD', 'salary_text': None}

    # Strip HTML entities and tags before processing
    text = html.unescape(text)                    # &lt; → <, &amp; → &, etc.
    text = re.sub(r'<[^>]+>', ' ', text)           # <div class="..."> → space
    text = re.sub(r'\s+', ' ', text).strip()       # collapse whitespace

    result = {
        'salary_min': None,
        'salary_max': None,
        'salary_currency': 'USD',
        'salary_text': text,
    }

    # Detect currency
    if '€' in text or 'EUR' in text.upper():
        result['salary_currency'] = 'EUR'
    elif '£' in text or 'GBP' in text.upper():
        result['salary_currency'] = 'GBP'
    elif 'CAD' in text.upper():
        result['salary_currency'] = 'CAD'

    # Detect interval
    text_lower = text.lower()
    interval = 'yearly'
    for key in INTERVAL_MULTIPLIERS:
        if key in text_lower:
            interval = key
            break

    multiplier = INTERVAL_MULTIPLIERS.get(interval, 1)

    # Extract numbers - handle $120k, $120,000, 120000 formats
    # Pattern matches: $120,000 or $120k or 120000
    pattern = r'[\$€£]?\s*(\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)\s*[kK]?'
    matches = re.findall(pattern, text)

    if matches:
        values = []
        for match in matches:
            # Remove commas
            num_str = match.replace(',', '')
            try:
                val = float(num_str)
                # Check if 'k' suffix in original text near this number
                if re.search(rf'{re.escape(match)}\s*[kK]', text):
                    val *= 1000
                # If value seems like hourly (< 500), check context
                elif val < 500 and interval == 'yearly':
                    # Probably hourly without explicit marker
                    if '/hr' in text_lower or 'per hour' in text_lower or 'hourly' in text_lower:
                        multiplier = 2080
                values.append(int(val * multiplier))
            except ValueError:
                continue

        if len(values) >= 2:
            result['salary_min'] = min(values[0], values[1])
            result['salary_max'] = max(values[0], values[1])
        elif len(values) == 1:
            # Single value - use as both min and max
            result['salary_min'] = values[0]
            result['salary_max'] = values[0]

    return result


def format_salary_text(
    min_val: Optional[int],
    max_val: Optional[int],
    currency: str = 'USD'
) -> str:
    """Format salary values into display text."""
    symbols = {'USD': '$', 'EUR': '€', 'GBP': '£', 'CAD': 'CA$'}
    symbol = symbols.get(currency, '$')

    def fmt(val: int) -> str:
        if val >= 1000:
            return f"{val // 1000}k"
        return str(val)

    if min_val and max_val and min_val != max_val:
        return f"{symbol}{fmt(min_val)} - {symbol}{fmt(max_val)}"
    elif min_val:
        return f"{symbol}{fmt(min_val)}"
    elif max_val:
        return f"Up to {symbol}{fmt(max_val)}"
    return ""


def parse_lever_salary(categories: Dict) -> Dict:
    """Parse salary from Lever's categories structure."""
    # Lever sometimes has salary in a dedicated field
    # or in categories.commitment or custom fields
    salary_range = categories.get('salaryRange', {})

    if salary_range:
        return parse_salary_range(
            min_val=salary_range.get('min'),
            max_val=salary_range.get('max'),
            currency=salary_range.get('currency', 'USD'),
            interval=salary_range.get('interval', 'yearly'),
        )

    return {'salary_min': None, 'salary_max': None, 'salary_currency': 'USD', 'salary_text': None}


def parse_greenhouse_salary(job: Dict) -> Dict:
    """Parse salary from Greenhouse job data."""
    # Greenhouse may have salary in metadata or content
    metadata = job.get('metadata') or []

    # Check metadata fields
    for field in metadata:
        name = (field.get('name') or '').lower()
        value = field.get('value', '')

        if 'salary' in name or 'compensation' in name:
            if value:
                return parse_salary_text(str(value))

    # Check if salary is mentioned in content
    content = job.get('content', '')
    if content:
        # Look for salary patterns in job description
        salary_patterns = [
            r'salary[:\s]+[\$€£][\d,]+',
            r'compensation[:\s]+[\$€£][\d,]+',
            r'[\$€£]\d{2,3}[,\d]*\s*[-–]\s*[\$€£]?\d{2,3}[,\d]*',
        ]
        for pattern in salary_patterns:
            match = re.search(pattern, content, re.IGNORECASE)
            if match:
                return parse_salary_text(match.group())

    return {'salary_min': None, 'salary_max': None, 'salary_currency': 'USD', 'salary_text': None}


def parse_ashby_salary(job: Dict) -> Dict:
    """Parse salary from Ashby job data."""
    # Ashby may have compensation field
    compensation = job.get('compensation') or job.get('compensationTierSummary')

    if compensation:
        if isinstance(compensation, str):
            return parse_salary_text(compensation)
        elif isinstance(compensation, dict):
            return parse_salary_range(
                min_val=compensation.get('min') or compensation.get('minimum'),
                max_val=compensation.get('max') or compensation.get('maximum'),
                currency=compensation.get('currency', 'USD'),
                interval=compensation.get('interval', 'yearly'),
                text=compensation.get('summary') or compensation.get('text'),
            )

    return {'salary_min': None, 'salary_max': None, 'salary_currency': 'USD', 'salary_text': None}
