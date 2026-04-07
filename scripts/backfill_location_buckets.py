"""Canonical backfill for jobs.location_bucket.

Uses the repository's classifier logic in src.processing.filters. Recompute uses both
location/normalized location text and locations_list under precedence
austin > sf_ny > seattle > remote > None.

Usage:
    python -m scripts.backfill_location_buckets --dry-run
    python -m scripts.backfill_location_buckets --apply
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.processing.filters import assign_location_bucket, assign_location_bucket_multi
from src.storage.supabase_client import SupabaseClient


def _normalize_bucket(bucket: Optional[str]) -> str:
    return '<NULL>' if bucket is None else bucket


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
    """Canonical contract: austin > sf_ny > seattle > remote > None."""
    if 'austin' in buckets:
        return 'austin'
    if 'sf_ny' in buckets:
        return 'sf_ny'
    if 'seattle' in buckets:
        return 'seattle'
    if 'remote' in buckets:
        return 'remote'
    return None


def _compute_bucket(job: Dict[str, Any]) -> Optional[str]:
    """Recompute using both locations_list and location text fields."""
    locations_list = _coerce_locations_list(job.get('locations_list'))
    from_locations_list = assign_location_bucket_multi(locations_list) if locations_list else None

    location = (job.get('location') or '').strip()
    location_normalized = (job.get('location_normalized') or '').strip()

    from_location = (
        assign_location_bucket(location, raw_location=location)
        if location
        else None
    )
    from_location_normalized = (
        assign_location_bucket(location_normalized, raw_location=location or location_normalized)
        if location_normalized
        else None
    )

    return _resolve_precedence(from_locations_list, from_location, from_location_normalized)


def _fetch_changes(db: SupabaseClient, page_size: int) -> Dict[str, Any]:
    offset = 0
    total_scanned = 0
    changes: List[Dict[str, Any]] = []
    transitions: Counter[str] = Counter()

    while True:
        result = (
            db.client.table('jobs')
            .select('id,title,company_name,source,canonical_url,location,location_normalized,locations_list,location_bucket,updated_at')
            .order('id')
            .range(offset, offset + page_size - 1)
            .execute()
        )
        rows = result.data or []
        if not rows:
            break

        total_scanned += len(rows)

        for row in rows:
            old_bucket = row.get('location_bucket')
            new_bucket = _compute_bucket(row)
            if old_bucket == new_bucket:
                continue

            transitions[f"{_normalize_bucket(old_bucket)}->{_normalize_bucket(new_bucket)}"] += 1
            changes.append(
                {
                    'id': row.get('id'),
                    'title': row.get('title'),
                    'company_name': row.get('company_name'),
                    'source': row.get('source'),
                    'canonical_url': row.get('canonical_url'),
                    'location': row.get('location'),
                    'location_normalized': row.get('location_normalized'),
                    'locations_list': _coerce_locations_list(row.get('locations_list')),
                    'old_bucket': old_bucket,
                    'new_bucket': new_bucket,
                    'updated_at': row.get('updated_at'),
                }
            )

        if len(rows) < page_size:
            break
        offset += page_size

    return {
        'total_scanned': total_scanned,
        'changes': changes,
        'transitions': transitions,
    }


def _write_audit_reports(mode: str, total_scanned: int, changes: List[Dict[str, Any]], transitions: Counter[str], sample_size: int) -> Dict[str, Path]:
    reports_dir = Path('reports')
    reports_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')
    base_name = f'location_bucket_backfill_{timestamp}'

    json_path = reports_dir / f'{base_name}.json'
    csv_path = reports_dir / f'{base_name}.csv'
    summary_path = reports_dir / f'{base_name}.summary.txt'

    payload = {
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'mode': mode,
        'total_scanned': total_scanned,
        'total_changes': len(changes),
        'transitions': dict(sorted(transitions.items())),
        'changes': changes,
    }
    json_path.write_text(json.dumps(payload, indent=2), encoding='utf-8')

    with csv_path.open('w', newline='', encoding='utf-8') as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=[
                'id',
                'title',
                'company_name',
                'source',
                'location',
                'location_normalized',
                'locations_list',
                'old_bucket',
                'new_bucket',
                'updated_at',
                'canonical_url',
            ],
        )
        writer.writeheader()
        for row in changes:
            out = dict(row)
            out['locations_list'] = json.dumps(out.get('locations_list') or [])
            writer.writerow(out)

    lines = [
        'Location bucket backfill summary',
        f"Generated at: {datetime.now(timezone.utc).isoformat()}",
        f'Mode: {mode}',
        f'Total jobs scanned: {total_scanned}',
        f'Total jobs to change: {len(changes)}',
        '',
        'Transitions:',
    ]

    if transitions:
        for transition, count in sorted(transitions.items()):
            lines.append(f'  {transition} = {count}')
    else:
        lines.append('  (none)')

    lines.append('')
    lines.append(f'Sample changes (up to {sample_size}):')
    for row in changes[:sample_size]:
        lines.append(
            f"  [{_normalize_bucket(row['old_bucket'])} -> {_normalize_bucket(row['new_bucket'])}] "
            f"{row.get('title') or ''} @ {row.get('company_name') or ''} | {row.get('location') or ''}"
        )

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


def _apply_changes(db: SupabaseClient, changes: List[Dict[str, Any]]) -> int:
    applied = 0
    for row in changes:
        (
            db.client.table('jobs')
            .update({'location_bucket': row['new_bucket']})
            .eq('id', row['id'])
            .execute()
        )
        applied += 1
    return applied


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='Backfill jobs.location_bucket using canonical classifier.')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--dry-run', action='store_true', help='Analyze and write audit reports without writing DB changes.')
    mode.add_argument('--apply', action='store_true', help='Apply bucket updates to Supabase after generating audit reports.')
    parser.add_argument('--page-size', type=int, default=1000, help='Rows to fetch per page (default: 1000).')
    parser.add_argument('--sample-size', type=int, default=50, help='Sample rows included in summary report (default: 50).')
    args = parser.parse_args()

    if not args.dry_run and not args.apply:
        args.dry_run = True

    return args


def main() -> int:
    args = parse_args()
    mode = 'APPLY' if args.apply else 'DRY-RUN'

    db = SupabaseClient()
    result = _fetch_changes(db, page_size=args.page_size)
    changes = result['changes']

    paths = _write_audit_reports(
        mode=mode,
        total_scanned=result['total_scanned'],
        changes=changes,
        transitions=result['transitions'],
        sample_size=args.sample_size,
    )

    print(f"Mode: {mode}")
    print(f"Total scanned: {result['total_scanned']}")
    print(f"Total changes: {len(changes)}")
    for transition, count in sorted(result['transitions'].items()):
        print(f"  {transition} = {count}")
    print(f"Audit JSON: {paths['json']}")
    print(f"Audit CSV: {paths['csv']}")
    print(f"Summary: {paths['summary']}")

    if args.apply:
        applied = _apply_changes(db, changes)
        print(f'Applied updates: {applied}')
    else:
        print('Dry-run only. Re-run with --apply to write changes.')

    return 0


if __name__ == '__main__':
    raise SystemExit(main())
