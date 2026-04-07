#!/usr/bin/env python3
"""Data sanitation agent for job location and salary normalization."""

import json
import re
from pathlib import Path
from typing import Optional, Dict, Any, List, Tuple


def normalize_location(location: Optional[str]) -> Optional[str]:
    """
    Normalize location to canonical forms.

    Returns None if already clean or null. Otherwise returns normalized form.
    Canonical forms: Austin, TX | Remote (US) | Hybrid - City, ST | City, ST | Multiple Locations
    """
    if not location:
        return None

    location = location.strip()

    # Handle obvious multi-location cases
    if any(x in location.lower() for x in ['multiple', 'various', 'across', 'nationwide']):
        return 'Multiple Locations'

    # Check if it's already in canonical form
    if location == 'Remote (US)':
        return None  # Already clean
    if location == 'Multiple Locations':
        return None  # Already clean
    if re.match(r'^[A-Z][a-z]+, [A-Z]{2}$', location):
        return None  # Already in City, ST format
    if re.match(r'^Hybrid - [A-Z][a-z]+, [A-Z]{2}$', location):
        return None  # Already in Hybrid format

    # Handle remote variations
    if 'remote' in location.lower():
        if 'us' in location.lower() or 'usa' in location.lower() or 'united states' in location.lower():
            return 'Remote (US)'
        elif 'uk' in location.lower():
            return 'Remote (UK)'
        else:
            return 'Remote (US)'  # Default to US if not specified

    # Handle hybrid variations
    if 'hybrid' in location.lower():
        # Extract city from hybrid location
        # e.g., "Hybrid - San Francisco, CA" or "Hybrid San Francisco"
        hybrid_match = re.search(r'hybrid[:\s-]+([^,]+(?:,\s*[A-Z]{2})?)', location, re.IGNORECASE)
        if hybrid_match:
            city_part = hybrid_match.group(1).strip()
            if not re.match(r'^[A-Z][a-z]+, [A-Z]{2}$', city_part):
                # Try to normalize the city part
                city_part = _normalize_city_state(city_part)
            return f'Hybrid - {city_part}' if city_part else None
        return None

    # Handle Bay Area variations
    if 'bay area' in location.lower() or 'san francisco bay' in location.lower():
        return 'San Francisco, CA'

    # Handle location with state abbreviation already present
    state_pattern = r'([A-Za-z\s]+),?\s+([A-Z]{2})(?:\s|$)'
    match = re.search(state_pattern, location)
    if match:
        city = match.group(1).strip()
        state = match.group(2).upper()
        # Capitalize city properly
        city = ' '.join(w.capitalize() for w in city.split())
        return f'{city}, {state}'

    # Try to normalize as city, state
    normalized = _normalize_city_state(location)
    return normalized if normalized else None


def _normalize_city_state(city_state: str) -> Optional[str]:
    """Normalize a city-state string to 'City, ST' format."""
    city_state = city_state.strip()

    # Handle comma-separated
    if ',' in city_state:
        parts = [p.strip() for p in city_state.split(',')]
        if len(parts) == 2:
            city, state = parts
            state = state.upper()
            if len(state) == 2:
                city = ' '.join(w.capitalize() for w in city.split())
                return f'{city}, {state}'

    # Handle space-separated (last token might be state)
    parts = city_state.split()
    if len(parts) >= 2:
        potential_state = parts[-1].upper()
        if len(potential_state) == 2 and potential_state.isalpha():
            city = ' '.join(parts[:-1])
            city = ' '.join(w.capitalize() for w in city.split())
            return f'{city}, {potential_state}'

    return None


def normalize_salary_text(salary_text: Optional[str]) -> Optional[str]:
    """
    Normalize salary text to clean forms like '$120k - $150k' or '$120k'.

    Returns None if already clean or null.
    """
    if not salary_text:
        return None

    salary_text = salary_text.strip()

    # Check if already in canonical form: $XXXk - $YYYk or $XXXk or $XX - $YY/hr
    if re.match(r'^\$\d+k\s*-\s*\$\d+k$', salary_text, re.IGNORECASE):
        return None  # Already clean
    if re.match(r'^\$\d+k$', salary_text, re.IGNORECASE):
        return None  # Already clean
    if re.match(r'^\$\d+\s*-\s*\$\d+/hr$', salary_text, re.IGNORECASE):
        return None  # Already clean

    # Extract salary ranges
    amounts = re.findall(r'\$[\d,]+(?:\.\d{2})?(?:\s*(?:K|k|\/hr|/hr))?', salary_text)

    if not amounts:
        return None  # No salary signal found

    # Determine if hourly or annual
    is_hourly = '/hr' in salary_text.lower()

    cleaned = []
    for amount in amounts:
        amount = amount.strip()
        # Remove $ and normalize
        num_part = amount.replace('$', '').replace(',', '')

        # Extract just the number
        match = re.match(r'([\d.]+)', num_part)
        if match:
            num = match.group(1)
            # Remove trailing .00 and convert to k if annual
            if '.' in num:
                num = str(float(num))

            if is_hourly:
                cleaned.append(f'${num}/hr')
            else:
                # Convert to k if > 1000
                if float(num) >= 1000:
                    k_val = int(float(num) / 1000)
                    cleaned.append(f'${k_val}k')
                else:
                    cleaned.append(f'${int(float(num))}')

    if len(cleaned) >= 2:
        return f'{cleaned[0]} - {cleaned[1]}'
    elif len(cleaned) == 1:
        return cleaned[0]

    return None


def extract_salary_min_max(salary_text: Optional[str]) -> Tuple[Optional[int], Optional[int]]:
    """
    Extract salary_min and salary_max from salary_text.

    Returns (min, max) both in raw dollars (not thousands).
    """
    if not salary_text:
        return None, None

    salary_text = salary_text.strip()

    # Find all numeric amounts with currency
    amounts = re.findall(r'\$?([\d,]+(?:\.\d{2})?)', salary_text)

    if not amounts:
        return None, None

    # Check if hourly
    is_hourly = '/hr' in salary_text.lower()

    try:
        nums = [float(a.replace(',', '')) for a in amounts[:2]]  # Take first 2 amounts

        if len(nums) >= 2:
            min_val = min(nums)
            max_val = max(nums)
        elif len(nums) == 1:
            min_val = max_val = nums[0]
        else:
            return None, None

        # If already in thousands (typical for salaries), scale up
        if min_val < 1000 and not is_hourly:
            min_val *= 1000
        if max_val < 1000 and not is_hourly:
            max_val *= 1000

        # For hourly, don't convert (keep as hourly rate)
        if is_hourly:
            return int(min_val), int(max_val)
        else:
            return int(min_val), int(max_val)
    except (ValueError, IndexError):
        return None, None


def process_jobs(jobs: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Process all jobs and generate updates."""
    updates = []

    for job in jobs:
        update = {'id': job['id']}

        # Location normalization
        location_norm = normalize_location(job.get('location'))
        if location_norm is not None:
            update['location_normalized'] = location_norm

        # Salary text normalization
        salary_norm = normalize_salary_text(job.get('salary_text'))
        if salary_norm is not None:
            update['salary_text'] = salary_norm

        # Salary min/max extraction
        # Only update if salary_text has a value (normalized or original)
        salary_to_parse = job.get('salary_text')
        if salary_to_parse:
            min_val, max_val = extract_salary_min_max(salary_to_parse)
            if min_val is not None and job.get('salary_min') != min_val:
                update['salary_min'] = min_val
            if max_val is not None and job.get('salary_max') != max_val:
                update['salary_max'] = max_val

        # Only include in output if something actually changed
        if len(update) > 1:  # More than just 'id'
            updates.append(update)

    return {'updates': updates}


def main():
    input_path = Path('/root/Job Search Bot/_tmp_unscored_jobs.json')
    output_path = Path('/root/Job Search Bot/_tmp_haiku_sanitation_updates.json')

    # Adjust paths for Windows — update to your project directory
    input_path = Path(os.path.join(os.path.dirname(os.path.dirname(__file__)), '_tmp_unscored_jobs.json'))
    output_path = Path(os.path.join(os.path.dirname(os.path.dirname(__file__)), '_tmp_haiku_sanitation_updates.json'))

    print(f'Reading {input_path}...')
    with open(input_path, 'r', encoding='utf-8') as f:
        jobs = json.load(f)

    print(f'Processing {len(jobs)} jobs...')
    result = process_jobs(jobs)

    print(f'Generated {len(result["updates"])} updates')

    print(f'Writing to {output_path}...')
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(result, f, indent=2)

    print('Done!')

    # Print sample updates
    if result['updates']:
        print('\nSample updates (first 5):')
        for update in result['updates'][:5]:
            print(f'  {update}')


if __name__ == '__main__':
    main()
