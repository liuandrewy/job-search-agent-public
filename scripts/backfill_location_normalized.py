"""Backfill jobs.location_normalized from raw jobs.location.

Conservative default scope targets stale mappings where raw location encodes US-remote
intent but location_normalized is a non-remote value (e.g., "Ann Arbor, MI"), and
canonical recomputation is "Remote (US)".

Usage:
    python -m scripts.backfill_location_normalized --dry-run
    python -m scripts.backfill_location_normalized --apply

To disable conservative scope and rewrite all changed rows:
    python -m scripts.backfill_location_normalized --dry-run --all-rows
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.processing.data_cleanup import normalize_location
from src.storage.supabase_client import SupabaseClient

US_MARKERS_RE = re.compile(r'\b(US|U\.S\.A?|USA|United States)\b', re.IGNORECASE)


def _norm(value: Optional[str]) -> str:
    return '<NULL>' if value is None else value


def _is_remote_intent(location_raw: str) -> bool:
    text = location_raw.lower()
    return 'remote' in text or 'remote-working' in text


def _is_remote_normalized(value: Optional[str]) -> bool:
    return bool(value and value.startswith('Remote'))


def _is_us_remote_intent(location_raw: str) -> bool:
    return _is_remote_intent(location_raw) and bool(US_MARKERS_RE.search(location_raw))


def _coerce(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _fetch_changes(db: SupabaseClient, page_size: int, all_rows: bool) -> Dict[str, Any]:
    offset = 0
    total_scanned = 0
    changes: List[Dict[str, Any]] = []
    transitions: Counter[str] = Counter()

    while True:
        result = (
            db.client.table('jobs')
            .select('id,title,company_name,source,canonical_url,location,location_normalized,updated_at')
            .order('id')
            .range(offset, offset + page_size - 1)
            .execute()
        )
        rows = result.data or []
        if not rows:
            break

        total_scanned += len(rows)

        for row in rows:
            location_raw = _coerce(row.get('location'))
            if not location_raw:
                continue

            old_normalized = _coerce(row.get('location_normalized'))
            new_normalized = normalize_location(location_raw)

            if old_normalized == new_normalized:
                continue

            if not all_rows:
                # Conservative mode: only rewrite legacy stale mappings for US-remote intent.
                if not _is_us_remote_intent(location_raw):
                    continue
                if new_normalized != 'Remote (US)':
                    continue
                if _is_remote_normalized(old_normalized):
                    continue

            transitions[f"{_norm(old_normalized)}->{_norm(new_normalized)}"] += 1
            changes.append(
                {
                    'id': row.get('id'),
                    'title': row.get('title'),
                    'company_name': row.get('company_name'),
                    'source': row.get('source'),
                    'canonical_url': row.get('canonical_url'),
                    'location': location_raw,
                    'old_location_normalized': old_normalized,
                    'new_location_normalized': new_normalized,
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


def _write_audit_reports(mode: str, total_scanned: int, changes: List[Dict[str, Any]], transitions: Counter[str], sample_size: int, all_rows: bool) -> Dict[str, Path]:
    reports_dir = Path('reports')
    reports_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')
    base_name = f'location_normalized_backfill_{timestamp}'

    json_path = reports_dir / f'{base_name}.json'
    csv_path = reports_dir / f'{base_name}.csv'
    summary_path = reports_dir / f'{base_name}.summary.txt'

    payload = {
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'mode': mode,
        'all_rows': all_rows,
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
                'old_location_normalized',
                'new_location_normalized',
                'updated_at',
                'canonical_url',
            ],
        )
        writer.writeheader()
        for row in changes:
            writer.writerow(row)

    lines = [
        'Location normalization backfill summary',
        f"Generated at: {datetime.now(timezone.utc).isoformat()}",
        f'Mode: {mode}',
        f'All-rows mode: {all_rows}',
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
            f"  [{_norm(row['old_location_normalized'])} -> {_norm(row['new_location_normalized'])}] "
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
            .update({'location_normalized': row['new_location_normalized']})
            .eq('id', row['id'])
            .execute()
        )
        applied += 1
    return applied


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='Backfill jobs.location_normalized from canonical normalization.')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--dry-run', action='store_true', help='Analyze and write audit reports without DB writes.')
    mode.add_argument('--apply', action='store_true', help='Apply updates to Supabase after generating audit reports.')
    parser.add_argument('--page-size', type=int, default=1000, help='Rows per page (default: 1000).')
    parser.add_argument('--sample-size', type=int, default=50, help='Sample rows in summary report (default: 50).')
    parser.add_argument(
        '--all-rows',
        action='store_true',
        help='Disable conservative scope and rewrite all changed rows.',
    )
    args = parser.parse_args()

    if not args.dry_run and not args.apply:
        args.dry_run = True

    return args


def main() -> int:
    args = parse_args()
    mode = 'APPLY' if args.apply else 'DRY-RUN'

    db = SupabaseClient()
    result = _fetch_changes(db, page_size=args.page_size, all_rows=args.all_rows)
    changes = result['changes']

    paths = _write_audit_reports(
        mode=mode,
        total_scanned=result['total_scanned'],
        changes=changes,
        transitions=result['transitions'],
        sample_size=args.sample_size,
        all_rows=args.all_rows,
    )

    print(f"Mode: {mode}")
    print(f"All-rows mode: {args.all_rows}")
    print(f"Total scanned: {result['total_scanned']}")
    print(f"Total changes: {len(changes)}")
    for transition, count in sorted(result['transitions'].items()):
        safe_transition = transition.encode('ascii', errors='replace').decode('ascii')
        print(f"  {safe_transition} = {count}")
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
