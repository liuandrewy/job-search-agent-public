#!/usr/bin/env python3
"""Indeed scraper via Chrome DevTools Protocol (CDP).

Launches your real Chrome with remote debugging, navigates to Indeed,
and runs the job scraper automatically. Results are sent to the dashboard
ingest API or saved locally as fallback.

Usage:
    py scripts/indeed_cdp_scrape.py
    py scripts/indeed_cdp_scrape.py --dashboard-url http://localhost:3000
    py scripts/indeed_cdp_scrape.py --connect --port 9222
    py scripts/indeed_cdp_scrape.py --profile  # use your real Chrome profile (Chrome must be closed)
"""

import argparse
import json
import os
import sys

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.discovery.indeed_cdp import IndeedCDPSession, is_port_open

# ---------------------------------------------------------------------------
# Search config — keep in sync with dashboard/src/lib/indeed-scraper.ts
# ---------------------------------------------------------------------------

SEARCH_QUERIES = [
    "strategy and operations",
    "chief of staff",
    "bizops",
    "strategic initiatives",
    "corporate strategy",
    "business operations manager",
    "program manager operations",
    "general manager tech",
    "strategic finance manager",
    "corporate development",
    "business transformation manager",
    "marketplace operations",
    "pricing strategy manager",
    "operating partner",
    "portfolio operations",
    "product manager AI",
    "AI operations manager",
    "automation manager",
]

DEFAULT_LOCATION = "Austin, TX"
PAGES_PER_QUERY = 2
FROMAGE = 14
REQUEST_DELAY = 5


# ---------------------------------------------------------------------------
# Dashboard integration
# ---------------------------------------------------------------------------


def send_to_dashboard(dashboard_url, payload):
    """POST results to the dashboard ingest API."""
    import requests as req

    print(f"\nSending {len(payload['jobs'])} jobs to {dashboard_url} ...")
    try:
        req.post(f"{dashboard_url}/api/indeed/status", timeout=5)
    except Exception:
        pass

    try:
        resp = req.post(
            f"{dashboard_url}/api/indeed/ingest",
            json=payload,
            timeout=60,
        )
        if resp.ok:
            data = resp.json()
            new = data.get("new_jobs", 0)
            existing = data.get("existing_jobs", 0)
            filtered = data.get("filtered_out", 0)
            print(f"Dashboard: {new} new, {existing} existing, {filtered} filtered out")
            return True
        else:
            print(f"Dashboard error {resp.status_code}: {resp.text[:300]}")
            return False
    except Exception as e:
        print(f"Could not reach dashboard: {e}")
        return False


def save_fallback(payload):
    """Save results to a local JSON file."""
    path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "_indeed_results.json",
    )
    with open(path, "w") as f:
        json.dump(payload, f, indent=2)
    print(f"Results saved to {path}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main():
    parser = argparse.ArgumentParser(
        description="Indeed scraper via Chrome CDP",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--port", type=int, default=9222,
                        help="Chrome debugging port (default: 9222)")
    parser.add_argument("--dashboard-url", default="http://localhost:3000",
                        help="Dashboard URL for sending results")
    parser.add_argument("--location", default=DEFAULT_LOCATION,
                        help=f"Search location (default: {DEFAULT_LOCATION})")
    parser.add_argument("--delay", type=float, default=REQUEST_DELAY,
                        help=f"Seconds between requests (default: {REQUEST_DELAY})")
    parser.add_argument("--connect", action="store_true",
                        help="Attach to already-running Chrome (don't launch a new one)")
    parser.add_argument("--profile", action="store_true",
                        help="Use your real Chrome profile (Chrome must be closed first)")
    parser.add_argument("--no-send", action="store_true",
                        help="Don't send to dashboard, only save locally")
    args = parser.parse_args()

    if args.connect and not is_port_open(args.port):
        print(f"No Chrome debugging server on port {args.port}.")
        print(f"Launch Chrome with:  chrome --remote-debugging-port={args.port}")
        sys.exit(1)

    try:
        with IndeedCDPSession(port=args.port, use_profile=args.profile) as session:
            if not session.navigate_to_indeed(args.location):
                print("Failed to navigate to Indeed.")
                sys.exit(1)

            print(f"Scraping {len(SEARCH_QUERIES)} queries x {PAGES_PER_QUERY} pages "
                  f"({args.location}, last {FROMAGE} days)\n")

            all_jobs = session.search_all(
                queries=SEARCH_QUERIES,
                location=args.location,
                pages_per_query=PAGES_PER_QUERY,
                delay=args.delay,
                fromage=FROMAGE,
            )

            payload = {"type": "indeed-jobs", "jobs": all_jobs, "pages": 0}
            print(f"\nDone: {len(all_jobs)} unique jobs.")

            if all_jobs:
                print("\nSample:")
                for j in all_jobs[:5]:
                    sal = f"  ({j['salary']})" if j.get("salary") else ""
                    print(f"  {j['title']} @ {j['company']}{sal}")
                if len(all_jobs) > 5:
                    print(f"  ... +{len(all_jobs) - 5} more")

            if not all_jobs:
                print("\nNo jobs scraped.")
                sys.exit(1)

            sent = False
            if not args.no_send:
                sent = send_to_dashboard(args.dashboard_url, payload)

            if not sent:
                save_fallback(payload)

            print(f"\nFinished: {len(all_jobs)} jobs.")

    except KeyboardInterrupt:
        print("\nInterrupted.")
    except RuntimeError as e:
        print(f"ERROR: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
