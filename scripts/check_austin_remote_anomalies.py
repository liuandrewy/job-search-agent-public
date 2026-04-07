"""Operational anomaly check for austin bucket misclassifications.

Finds jobs where location_bucket='austin' but location text contains excluded terms.
Writes JSON/CSV/summary artifacts under reports/.
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.processing.location_bucket_anomalies import run_austin_anomaly_check


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='Find austin rows containing excluded location terms.')
    parser.add_argument('--page-size', type=int, default=1000, help='Rows to fetch per page (default: 1000).')
    parser.add_argument('--sample-size', type=int, default=50, help='Sample rows in summary report (default: 50).')
    parser.add_argument('--fail-on-findings', action='store_true', help='Exit with code 1 when anomalies are found.')
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    result = run_austin_anomaly_check(page_size=args.page_size, sample_size=args.sample_size)

    print(f"Total scanned: {result['total_scanned']}")
    print(f"Anomalies found: {result['anomaly_count']}")
    print(f"Checked terms: {', '.join(result['checked_terms'])}")

    reports = result.get('reports') or {}
    if reports:
        print(f"Audit JSON: {reports['json']}")
        print(f"Audit CSV: {reports['csv']}")
        print(f"Summary: {reports['summary']}")

    if args.fail_on_findings and result['anomaly_count']:
        return 1

    return 0


if __name__ == '__main__':
    raise SystemExit(main())
