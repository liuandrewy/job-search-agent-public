"""Operational checks for location bucket anomalies."""

from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

from src.processing.filters import EXCLUDED_CITIES
from src.storage.supabase_client import SupabaseClient

DEFAULT_ANOMALY_TERMS: Sequence[str] = tuple(sorted(set([*EXCLUDED_CITIES, 'costa mesa'])))


def find_location_term_hits(location: str, terms: Iterable[str]) -> List[str]:
    """Return matched anomaly terms found in a location string."""
    if not location:
        return []
    lower = location.lower()
    return [term for term in terms if term in lower]


def fetch_austin_anomalies(
    db: SupabaseClient,
    page_size: int,
    terms: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Find rows classified as austin that contain excluded location terms."""
    scan_terms = tuple(terms or DEFAULT_ANOMALY_TERMS)
    offset = 0
    total_scanned = 0
    anomalies: List[Dict[str, Any]] = []

    while True:
        result = (
            db.client.table('jobs')
            .select('id,title,company_name,source,location,location_bucket,canonical_url,updated_at')
            .eq('location_bucket', 'austin')
            .order('id')
            .range(offset, offset + page_size - 1)
            .execute()
        )
        rows = result.data or []
        if not rows:
            break

        total_scanned += len(rows)

        for row in rows:
            hits = find_location_term_hits(row.get('location') or '', scan_terms)
            if not hits:
                continue
            anomalies.append(
                {
                    'id': row.get('id'),
                    'title': row.get('title'),
                    'company_name': row.get('company_name'),
                    'source': row.get('source'),
                    'location': row.get('location'),
                    'location_bucket': row.get('location_bucket'),
                    'matched_terms': hits,
                    'updated_at': row.get('updated_at'),
                    'canonical_url': row.get('canonical_url'),
                }
            )

        if len(rows) < page_size:
            break
        offset += page_size

    return {
        'checked_terms': list(scan_terms),
        'total_scanned': total_scanned,
        'anomaly_count': len(anomalies),
        'anomalies': anomalies,
    }


def write_austin_anomaly_reports(
    result: Dict[str, Any],
    sample_size: int,
    reports_dir: Path = Path('reports'),
) -> Dict[str, Path]:
    """Write JSON/CSV/summary artifacts for anomaly findings."""
    reports_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')
    base_name = f'austin_anomaly_check_{timestamp}'

    json_path = reports_dir / f'{base_name}.json'
    csv_path = reports_dir / f'{base_name}.csv'
    summary_path = reports_dir / f'{base_name}.summary.txt'

    payload = {
        'generated_at': datetime.now(timezone.utc).isoformat(),
        **result,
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
                'location_bucket',
                'matched_terms',
                'updated_at',
                'canonical_url',
            ],
        )
        writer.writeheader()
        for row in result['anomalies']:
            out = dict(row)
            out['matched_terms'] = ','.join(out.get('matched_terms') or [])
            writer.writerow(out)

    lines = [
        'Austin anomaly check summary',
        f"Generated at: {datetime.now(timezone.utc).isoformat()}",
        f"Total austin rows scanned: {result['total_scanned']}",
        f"Anomalies found: {result['anomaly_count']}",
        f"Checked terms: {', '.join(result['checked_terms'])}",
        '',
        f'Sample anomalies (up to {sample_size}):',
    ]

    if result['anomalies']:
        for row in result['anomalies'][:sample_size]:
            terms = ', '.join(row['matched_terms'])
            lines.append(
                f"  [{terms}] {row.get('title') or ''} @ {row.get('company_name') or ''} | {row.get('location') or ''}"
            )
    else:
        lines.append('  (none)')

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


def run_austin_anomaly_check(
    db: Optional[SupabaseClient] = None,
    page_size: int = 1000,
    sample_size: int = 50,
    terms: Optional[Sequence[str]] = None,
    write_reports: bool = True,
) -> Dict[str, Any]:
    """Run anomaly check and optionally persist report artifacts."""
    client = db or SupabaseClient()
    result = fetch_austin_anomalies(client, page_size=page_size, terms=terms)

    reports: Dict[str, Path] = {}
    if write_reports:
        reports = write_austin_anomaly_reports(result, sample_size=sample_size)

    return {
        **result,
        'reports': reports,
    }
