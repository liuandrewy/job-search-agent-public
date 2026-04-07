"""Validate location bucket contract against known anomaly patterns.

Checks:
1) No invalid austin rows for Seattle/Costa Mesa location text.
2) Outreach "Strategic Program Director" is not classified as austin.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.processing.filters import assign_location_bucket, assign_location_bucket_multi
from src.storage.supabase_client import SupabaseClient


CHECK_TERMS = ('seattle', 'costa mesa')


def _coerce_locations_list(value: Any) -> List[str]:
    if isinstance(value, list):
        return [str(v) for v in value if v]

    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return []
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return [str(v) for v in parsed if v]
        except json.JSONDecodeError:
            return []

    return []


def _resolve_precedence(*buckets: Optional[str]) -> Optional[str]:
    if 'austin' in buckets:
        return 'austin'
    if 'sf_ny' in buckets:
        return 'sf_ny'
    if 'seattle' in buckets:
        return 'seattle'
    if 'remote' in buckets:
        return 'remote'
    return None


def _recompute_bucket(row: Dict[str, Any]) -> Optional[str]:
    locations_list = _coerce_locations_list(row.get('locations_list'))
    from_locations_list = assign_location_bucket_multi(locations_list) if locations_list else None

    location = (row.get('location') or '').strip()
    location_normalized = (row.get('location_normalized') or '').strip()

    from_location = assign_location_bucket(location, raw_location=location) if location else None
    from_location_normalized = (
        assign_location_bucket(location_normalized, raw_location=location or location_normalized)
        if location_normalized
        else None
    )

    return _resolve_precedence(from_locations_list, from_location, from_location_normalized)


def _fetch_candidate_rows(db: SupabaseClient, page_size: int) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    offset = 0

    while True:
        result = (
            db.client.table('jobs')
            .select('id,title,company_name,location,location_normalized,locations_list,location_bucket,canonical_url,updated_at')
            .eq('location_bucket', 'austin')
            .or_('location.ilike.*seattle*,location.ilike.*costa%20mesa*')
            .order('id')
            .range(offset, offset + page_size - 1)
            .execute()
        )

        page = result.data or []
        if not page:
            break

        rows.extend(page)
        if len(page) < page_size:
            break
        offset += page_size

    return rows


def _fetch_outreach_known_case(db: SupabaseClient) -> List[Dict[str, Any]]:
    result = (
        db.client.table('jobs')
        .select('id,title,company_name,location,location_bucket,canonical_url,updated_at')
        .ilike('company_name', '%Outreach%')
        .ilike('title', '%Strategic Program Director%')
        .order('updated_at', desc=True)
        .limit(20)
        .execute()
    )
    return result.data or []


def _write_reports(
    invalid_rows: List[Dict[str, Any]],
    outreach_rows: List[Dict[str, Any]],
    sample_size: int,
) -> Dict[str, Path]:
    reports_dir = Path('reports')
    reports_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')
    base = f'location_bucket_validation_{timestamp}'

    json_path = reports_dir / f'{base}.json'
    csv_path = reports_dir / f'{base}.csv'
    summary_path = reports_dir / f'{base}.summary.txt'

    payload = {
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'checked_terms': list(CHECK_TERMS),
        'invalid_austin_rows': invalid_rows,
        'invalid_count': len(invalid_rows),
        'outreach_known_case_rows': outreach_rows,
        'outreach_known_case_passed': all(
            row.get('location_bucket') != 'austin' for row in outreach_rows
        ) if outreach_rows else False,
    }
    json_path.write_text(json.dumps(payload, indent=2), encoding='utf-8')

    with csv_path.open('w', newline='', encoding='utf-8') as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=[
                'id',
                'title',
                'company_name',
                'location',
                'location_normalized',
                'location_bucket',
                'recomputed_bucket',
                'canonical_url',
                'updated_at',
            ],
        )
        writer.writeheader()
        for row in invalid_rows:
            writer.writerow(row)

    known_case_pass = payload['outreach_known_case_passed']
    lines = [
        'Location bucket validation summary',
        f"Generated at: {datetime.now(timezone.utc).isoformat()}",
        f"Checked terms in austin rows: {', '.join(CHECK_TERMS)}",
        f'Invalid rows found: {len(invalid_rows)}',
        f'Outreach known-case rows found: {len(outreach_rows)}',
        f'Outreach known-case passed: {known_case_pass}',
        '',
        f'Sample invalid rows (up to {sample_size}):',
    ]

    if invalid_rows:
        for row in invalid_rows[:sample_size]:
            lines.append(
                f"  [{row['location_bucket']} -> {row['recomputed_bucket']}] "
                f"{row.get('title') or ''} @ {row.get('company_name') or ''} | {row.get('location') or ''}"
            )
    else:
        lines.append('  (none)')

    lines.extend(
        [
            '',
            'Outreach known-case rows:',
        ]
    )
    if outreach_rows:
        for row in outreach_rows[:sample_size]:
            lines.append(
                f"  [{row.get('location_bucket')}] {row.get('title') or ''} @ "
                f"{row.get('company_name') or ''} | {row.get('location') or ''}"
            )
    else:
        lines.append('  (not found)')

    lines.extend(
        [
            '',
            f'Audit JSON: {json_path}',
            f'Audit CSV: {csv_path}',
            f'Summary: {summary_path}',
        ]
    )

    summary_path.write_text('\n'.join(lines) + '\n', encoding='utf-8')

    return {
        'json': json_path,
        'csv': csv_path,
        'summary': summary_path,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='Validate location bucket anomaly checks and known cases.')
    parser.add_argument('--page-size', type=int, default=1000, help='Rows per page for Supabase scans.')
    parser.add_argument('--sample-size', type=int, default=50, help='Sample size for summary output.')
    parser.add_argument('--fail-on-findings', action='store_true', help='Exit with code 1 if invalid rows are found or known-case fails.')
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    db = SupabaseClient()

    candidates = _fetch_candidate_rows(db, page_size=args.page_size)
    invalid_rows: List[Dict[str, Any]] = []

    for row in candidates:
        recomputed = _recompute_bucket(row)
        if recomputed == 'austin':
            continue
        invalid_rows.append(
            {
                'id': row.get('id'),
                'title': row.get('title'),
                'company_name': row.get('company_name'),
                'location': row.get('location'),
                'location_normalized': row.get('location_normalized'),
                'location_bucket': row.get('location_bucket'),
                'recomputed_bucket': recomputed,
                'canonical_url': row.get('canonical_url'),
                'updated_at': row.get('updated_at'),
            }
        )

    outreach_rows = _fetch_outreach_known_case(db)
    known_case_pass = bool(outreach_rows) and all(
        row.get('location_bucket') != 'austin' for row in outreach_rows
    )

    reports = _write_reports(invalid_rows, outreach_rows, sample_size=args.sample_size)

    print(f"Candidate rows scanned: {len(candidates)}")
    print(f"Invalid rows found: {len(invalid_rows)}")
    print(f"Outreach known-case rows found: {len(outreach_rows)}")
    print(f"Outreach known-case passed: {known_case_pass}")
    print(f"Audit JSON: {reports['json']}")
    print(f"Audit CSV: {reports['csv']}")
    print(f"Summary: {reports['summary']}")

    if args.fail_on_findings and (invalid_rows or not known_case_pass):
        return 1

    return 0


if __name__ == '__main__':
    raise SystemExit(main())
