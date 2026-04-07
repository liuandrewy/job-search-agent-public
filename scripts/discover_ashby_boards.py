#!/usr/bin/env python3
"""
Discover Ashby job boards via Common Crawl CDX API.

Standalone script that:
1. Mines Common Crawl for jobs.ashbyhq.com slugs
2. Validates each slug against the Ashby Posting API
3. Scans for relevant Strategy & Ops titles
4. Compares against the current Supabase database
5. Generates a JSON discovery report

Usage:
    python scripts/discover_ashby_boards.py
    python scripts/discover_ashby_boards.py --skip-crawl --limit 50
    python scripts/discover_ashby_boards.py --skip-crawl --skip-validate
"""

import argparse
import json
import logging
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SLUG_CACHE_PATH = PROJECT_ROOT / "_ashby_slugs_from_cc.json"
VALIDATION_CACHE_PATH = PROJECT_ROOT / "_ashby_validation_cache.json"
REPORTS_DIR = PROJECT_ROOT / "reports"

CC_INDEXES = ["CC-MAIN-2026-13", "CC-MAIN-2026-12", "CC-MAIN-2026-09"]
CC_CDX_URL = "https://index.commoncrawl.org/{index}-index"
ASHBY_POSTING_API = "https://api.ashbyhq.com/posting-api/job-board/{slug}"
ASHBY_GRAPHQL_URL = "https://jobs.ashbyhq.com/api/non-user-graphql"

VALIDATION_CACHE_TTL_DAYS = 7
REQUEST_DELAY_SECONDS = 0.3
MAX_WORKERS = 5
MAX_RETRIES = 3
BACKOFF_BASE_SECONDS = 2

# Slugs that are not real company boards
SLUG_BLACKLIST = {"api", "_next", "static", "favicon.ico", "robots.txt"}

# Title keywords for relevance scan (standalone — no project imports)
TITLE_INCLUDE = [
    "strategy",
    "operations",
    "bizops",
    "biz ops",
    "business operations",
    "chief of staff",
    "cos",
    "revenue operations",
    "revops",
    "program manager",
    "business manager",
    "gm",
    "general manager",
]

TITLE_EXCLUDE = [
    "engineer",
    "software",
    "sales",
    "recruiter",
    "nurse",
    "driver",
    "warehouse",
    "retail",
    "customer support",
    "customer service",
    "mechanic",
    "technician",
]

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("ashby_discovery")

# ---------------------------------------------------------------------------
# Thread-safe rate limiter
# ---------------------------------------------------------------------------

_rate_lock = threading.Lock()
_last_request_time = 0.0


def _rate_limited_get(url: str, **kwargs) -> requests.Response:
    """GET with per-call delay enforced across threads."""
    global _last_request_time
    with _rate_lock:
        now = time.monotonic()
        wait = REQUEST_DELAY_SECONDS - (now - _last_request_time)
        if wait > 0:
            time.sleep(wait)
        _last_request_time = time.monotonic()

    return requests.get(url, timeout=30, **kwargs)


def _rate_limited_post(url: str, **kwargs) -> requests.Response:
    """POST with per-call delay enforced across threads."""
    global _last_request_time
    with _rate_lock:
        now = time.monotonic()
        wait = REQUEST_DELAY_SECONDS - (now - _last_request_time)
        if wait > 0:
            time.sleep(wait)
        _last_request_time = time.monotonic()

    return requests.post(url, timeout=30, **kwargs)


# ---------------------------------------------------------------------------
# Step 1: Slug Discovery from Common Crawl
# ---------------------------------------------------------------------------


def discover_slugs_from_commoncrawl() -> set[str]:
    """Query Common Crawl CDX API and extract Ashby company slugs."""
    all_slugs: set[str] = set()

    for index in CC_INDEXES:
        url = CC_CDX_URL.format(index=index)
        params = {
            "url": "jobs.ashbyhq.com/*",
            "output": "json",
            "fl": "url",
            "limit": 20000,
        }
        log.info("Querying Common Crawl index %s ...", index)
        try:
            resp = requests.get(url, params=params, timeout=120)
            if resp.status_code == 404:
                log.warning("Index %s not found, trying next.", index)
                continue
            resp.raise_for_status()
        except requests.RequestException as exc:
            log.warning("Failed to query %s: %s", index, exc)
            continue

        # Parse JSON-lines response
        count_before = len(all_slugs)
        for line in resp.text.strip().splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            raw_url = record.get("url", "")
            slug = _extract_slug(raw_url)
            if slug:
                all_slugs.add(slug)

        new = len(all_slugs) - count_before
        log.info("  %s yielded %d new slugs (total unique: %d)", index, new, len(all_slugs))

        # First successful index is usually enough, but union across all
        # gives better coverage so we continue.

    log.info("Common Crawl total: %d unique slugs", len(all_slugs))
    return all_slugs


def _extract_slug(raw_url: str) -> str | None:
    """Extract the company slug from a jobs.ashbyhq.com URL."""
    try:
        parsed = urlparse(raw_url)
    except Exception:
        return None

    if parsed.hostname not in ("jobs.ashbyhq.com", "www.jobs.ashbyhq.com"):
        return None

    parts = [p for p in parsed.path.strip("/").split("/") if p]
    if not parts:
        return None

    slug = parts[0].lower()

    # Filter garbage slugs
    if slug in SLUG_BLACKLIST:
        return None
    if "." in slug or "%" in slug:
        return None
    if len(slug) < 2:
        return None

    return slug


def merge_and_save_slugs(new_slugs: set[str]) -> set[str]:
    """Merge new slugs with cached file, save back, return union."""
    existing: set[str] = set()
    if SLUG_CACHE_PATH.exists():
        try:
            data = json.loads(SLUG_CACHE_PATH.read_text(encoding="utf-8"))
            if isinstance(data, list):
                existing = set(data)
                log.info("Loaded %d cached slugs from %s", len(existing), SLUG_CACHE_PATH.name)
        except (json.JSONDecodeError, OSError) as exc:
            log.warning("Could not read slug cache: %s", exc)

    merged = existing | new_slugs
    log.info(
        "Merged: %d existing + %d new = %d total (net new: %d)",
        len(existing),
        len(new_slugs),
        len(merged),
        len(merged) - len(existing),
    )

    # Save sorted list
    SLUG_CACHE_PATH.write_text(
        json.dumps(sorted(merged), indent=2) + "\n", encoding="utf-8"
    )
    return merged


# ---------------------------------------------------------------------------
# Step 2: Validate Slugs Against Posting API
# ---------------------------------------------------------------------------


def load_validation_cache() -> dict[str, dict]:
    """Load validation cache, dropping expired entries."""
    if not VALIDATION_CACHE_PATH.exists():
        return {}
    try:
        raw = json.loads(VALIDATION_CACHE_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}

    cutoff = (datetime.now(tz=timezone.utc) - timedelta(days=VALIDATION_CACHE_TTL_DAYS)).isoformat()
    fresh = {}
    expired = 0
    for slug, entry in raw.items():
        if entry.get("validated_at", "") >= cutoff:
            fresh[slug] = entry
        else:
            expired += 1

    if expired:
        log.info("Validation cache: %d fresh, %d expired (dropped)", len(fresh), expired)
    else:
        log.info("Validation cache: %d entries loaded", len(fresh))
    return fresh


def save_validation_cache(cache: dict[str, dict]) -> None:
    """Persist validation cache to disk."""
    VALIDATION_CACHE_PATH.write_text(
        json.dumps(cache, indent=2, default=str) + "\n", encoding="utf-8"
    )


def validate_single_slug(slug: str) -> dict:
    """Validate one slug against the Ashby Posting API. Returns result dict."""
    url = ASHBY_POSTING_API.format(slug=slug) + "?includeCompensation=true"

    for attempt in range(MAX_RETRIES + 1):
        try:
            resp = _rate_limited_get(url)
        except requests.RequestException as exc:
            return {
                "status": "error",
                "error": str(exc),
                "validated_at": datetime.now(tz=timezone.utc).isoformat(),
            }

        if resp.status_code == 429:
            if attempt < MAX_RETRIES:
                backoff = BACKOFF_BASE_SECONDS * (2 ** attempt)
                log.warning("429 for %s, backing off %ds (attempt %d)", slug, backoff, attempt + 1)
                time.sleep(backoff)
                continue
            else:
                return {
                    "status": "rate_limited",
                    "validated_at": datetime.now(tz=timezone.utc).isoformat(),
                }

        if resp.status_code == 404:
            return {
                "status": "dead",
                "validated_at": datetime.now(tz=timezone.utc).isoformat(),
            }

        if resp.status_code != 200:
            return {
                "status": "error",
                "error": f"HTTP {resp.status_code}",
                "validated_at": datetime.now(tz=timezone.utc).isoformat(),
            }

        # 200 OK
        try:
            data = resp.json()
        except (json.JSONDecodeError, ValueError):
            return {
                "status": "error",
                "error": "Invalid JSON",
                "validated_at": datetime.now(tz=timezone.utc).isoformat(),
            }

        jobs = data.get("jobs", [])
        if not jobs:
            return {
                "status": "dormant",
                "job_count": 0,
                "validated_at": datetime.now(tz=timezone.utc).isoformat(),
            }

        titles = [j.get("title", "") for j in jobs]
        locations = list({j.get("location", "") for j in jobs if j.get("location")})

        return {
            "status": "active",
            "job_count": len(jobs),
            "titles": titles,
            "locations": locations,
            "validated_at": datetime.now(tz=timezone.utc).isoformat(),
        }

    # Should not reach here, but safety net
    return {
        "status": "error",
        "error": "Max retries exhausted",
        "validated_at": datetime.now(tz=timezone.utc).isoformat(),
    }


def validate_slugs(slugs: set[str], limit: int | None = None) -> dict[str, dict]:
    """Validate all slugs with caching and parallel execution."""
    cache = load_validation_cache()

    # Determine which slugs need validation
    to_validate = []
    for s in sorted(slugs):
        if s in cache:
            continue
        to_validate.append(s)

    if limit and len(to_validate) > limit:
        log.info("Limiting validation to %d of %d unvalidated slugs", limit, len(to_validate))
        to_validate = to_validate[:limit]

    cached_count = len(slugs) - len(to_validate)
    log.info(
        "Validation: %d total slugs, %d cached, %d to validate",
        len(slugs), cached_count, len(to_validate),
    )

    if not to_validate:
        log.info("All slugs already cached. Skipping validation.")
        return {s: cache[s] for s in slugs if s in cache}

    # Parallel validation
    completed = 0
    total = len(to_validate)

    def _validate_and_track(slug: str) -> tuple[str, dict]:
        result = validate_single_slug(slug)
        return slug, result

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = {pool.submit(_validate_and_track, s): s for s in to_validate}

        for future in as_completed(futures):
            slug, result = future.result()
            cache[slug] = result
            completed += 1

            if completed % 100 == 0 or completed == total:
                active = sum(1 for v in cache.values() if v.get("status") == "active")
                log.info(
                    "Progress: %d/%d validated (%d active so far)",
                    completed, total, active,
                )

            # Save cache periodically (every 200)
            if completed % 200 == 0:
                save_validation_cache(cache)

    # Final save
    save_validation_cache(cache)

    # Return only entries for the requested slugs
    return {s: cache[s] for s in slugs if s in cache}


# ---------------------------------------------------------------------------
# Step 3: Relevance Scan
# ---------------------------------------------------------------------------


def _title_is_relevant(title: str) -> bool:
    """Check if a job title matches our Strategy & Ops keywords."""
    lower = title.lower()
    has_include = any(kw in lower for kw in TITLE_INCLUDE)
    has_exclude = any(kw in lower for kw in TITLE_EXCLUDE)
    return has_include and not has_exclude


def scan_relevance(validated: dict[str, dict]) -> dict[str, dict]:
    """Tag each active board with relevance based on job titles."""
    relevant_count = 0
    irrelevant_count = 0

    for slug, info in validated.items():
        if info.get("status") != "active":
            continue

        titles = info.get("titles", [])
        matching = [t for t in titles if _title_is_relevant(t)]

        if matching:
            info["relevant"] = True
            info["relevant_titles"] = matching
            relevant_count += 1
        else:
            info["relevant"] = False
            info["relevant_titles"] = []
            irrelevant_count += 1

    log.info(
        "Relevance scan: %d relevant boards, %d irrelevant",
        relevant_count, irrelevant_count,
    )
    return validated


# ---------------------------------------------------------------------------
# Step 3b: Fetch Company Names via GraphQL (active + relevant only)
# ---------------------------------------------------------------------------

GRAPHQL_QUERY = """query ApiOrganizationFromHostedJobsPageName($organizationHostedJobsPageName: String!) {
  organization: organizationFromHostedJobsPageName(organizationHostedJobsPageName: $organizationHostedJobsPageName) {
    name
  }
}"""


def fetch_company_name(slug: str) -> str | None:
    """Fetch the company name for a slug via Ashby's GraphQL endpoint."""
    payload = {
        "operationName": "ApiOrganizationFromHostedJobsPageName",
        "variables": {"organizationHostedJobsPageName": slug},
        "query": GRAPHQL_QUERY,
    }
    try:
        resp = _rate_limited_post(
            ASHBY_GRAPHQL_URL,
            json=payload,
            headers={"Content-Type": "application/json"},
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
        org = data.get("data", {}).get("organization")
        if org:
            return org.get("name")
    except (requests.RequestException, json.JSONDecodeError, ValueError):
        pass
    return None


def enrich_company_names(validated: dict[str, dict]) -> None:
    """Fetch company names for boards that are active AND relevant."""
    targets = [
        slug for slug, info in validated.items()
        if info.get("status") == "active" and info.get("relevant")
        and not info.get("company_name")
    ]
    if not targets:
        log.info("No boards need company name enrichment.")
        return

    log.info("Fetching company names for %d relevant boards ...", len(targets))
    completed = 0

    def _fetch(slug: str) -> tuple[str, str | None]:
        return slug, fetch_company_name(slug)

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = {pool.submit(_fetch, s): s for s in targets}
        for future in as_completed(futures):
            slug, name = future.result()
            if name:
                validated[slug]["company_name"] = name
            completed += 1
            if completed % 50 == 0 or completed == len(targets):
                log.info("  Company names: %d/%d fetched", completed, len(targets))

    # Merge enriched names back into the full cache (not just the filtered subset)
    full_cache = load_validation_cache()
    for slug in targets:
        if validated.get(slug, {}).get("company_name"):
            if slug in full_cache:
                full_cache[slug]["company_name"] = validated[slug]["company_name"]
    save_validation_cache(full_cache)


# ---------------------------------------------------------------------------
# Step 4: Compare Against Current Database
# ---------------------------------------------------------------------------


def get_tracked_ashby_slugs() -> dict[str, dict]:
    """Fetch active Ashby companies from Supabase. Returns {slug: {id, name}}."""
    load_dotenv(PROJECT_ROOT / ".env")
    supabase_url = os.getenv("SUPABASE_URL")
    supabase_key = os.getenv("SUPABASE_SERVICE_KEY")

    if not supabase_url or not supabase_key:
        log.error("SUPABASE_URL or SUPABASE_SERVICE_KEY not set in .env")
        return {}

    url = f"{supabase_url}/rest/v1/companies"
    params = {
        "select": "id,name,ats_provider,ats_token",
        "ats_provider": "eq.ashby",
        "is_active": "eq.true",
    }
    headers = {
        "apikey": supabase_key,
        "Authorization": f"Bearer {supabase_key}",
    }

    try:
        resp = requests.get(url, params=params, headers=headers, timeout=30)
        resp.raise_for_status()
        rows = resp.json()
    except (requests.RequestException, json.JSONDecodeError) as exc:
        log.error("Failed to query Supabase: %s", exc)
        return {}

    result = {}
    for row in rows:
        token = row.get("ats_token", "")
        if token:
            result[token.lower()] = {
                "id": row.get("id"),
                "name": row.get("name", ""),
            }

    log.info("Database has %d active Ashby companies", len(result))
    return result


def compare_with_database(
    validated: dict[str, dict],
) -> dict:
    """Compare validated CC slugs against the DB. Returns comparison dict."""
    tracked = get_tracked_ashby_slugs()
    tracked_slugs = set(tracked.keys())

    cc_slugs = set(validated.keys())

    already_tracked = cc_slugs & tracked_slugs
    tracked_not_in_cc = tracked_slugs - cc_slugs
    new_from_cc = cc_slugs - tracked_slugs
    new_and_relevant = {
        s for s in new_from_cc
        if validated.get(s, {}).get("relevant")
    }

    log.info(
        "Comparison: %d already tracked, %d tracked-not-in-CC, %d new, %d new+relevant",
        len(already_tracked), len(tracked_not_in_cc), len(new_from_cc), len(new_and_relevant),
    )

    return {
        "already_tracked": len(already_tracked),
        "tracked_not_in_cc": len(tracked_not_in_cc),
        "new_from_cc": len(new_from_cc),
        "new_and_relevant": len(new_and_relevant),
        "tracked_not_in_cc_list": sorted(tracked_not_in_cc),
        "new_and_relevant_slugs": sorted(new_and_relevant),
    }


# ---------------------------------------------------------------------------
# Step 5: Insert New Companies
# ---------------------------------------------------------------------------


def insert_new_companies(validated: dict[str, dict], comparison: dict) -> int:
    """Insert new relevant companies into Supabase. Returns count inserted."""
    load_dotenv(PROJECT_ROOT / ".env")
    supabase_url = os.getenv("SUPABASE_URL")
    supabase_key = os.getenv("SUPABASE_SERVICE_KEY")

    if not supabase_url or not supabase_key:
        log.error("SUPABASE_URL or SUPABASE_SERVICE_KEY not set — skipping insert")
        return 0

    new_slugs = set(comparison.get("new_and_relevant_slugs", []))
    if not new_slugs:
        log.info("No new relevant companies to insert.")
        return 0

    headers = {
        "apikey": supabase_key,
        "Authorization": f"Bearer {supabase_key}",
        "Content-Type": "application/json",
        "Prefer": "resolution=merge-duplicates,return=minimal",
    }

    rows = []
    for slug in sorted(new_slugs):
        info = validated.get(slug, {})
        name = info.get("company_name") or slug
        rows.append({
            "name": name,
            "ats_provider": "ashby",
            "ats_token": slug,
            "careers_url": f"https://jobs.ashbyhq.com/{slug}",
            "is_active": True,
        })

    log.info("Inserting %d new Ashby companies ...", len(rows))
    inserted = 0
    batch_size = 50

    for i in range(0, len(rows), batch_size):
        batch = rows[i : i + batch_size]
        resp = requests.post(
            f"{supabase_url}/rest/v1/companies",
            headers=headers,
            json=batch,
            params={"on_conflict": "ats_provider,ats_token"},
            timeout=30,
        )
        if resp.status_code in (200, 201):
            inserted += len(batch)
        else:
            log.error("Insert batch failed: %s %s", resp.status_code, resp.text[:200])

    log.info("Inserted %d new companies (of %d attempted)", inserted, len(rows))
    return inserted


# ---------------------------------------------------------------------------
# Step 6: Generate Report
# ---------------------------------------------------------------------------


def build_report(
    slugs_discovered: int,
    validated: dict[str, dict],
    comparison: dict,
) -> dict:
    """Build the final JSON report."""
    # Validation stats
    active = sum(1 for v in validated.values() if v.get("status") == "active")
    dormant = sum(1 for v in validated.values() if v.get("status") == "dormant")
    dead = sum(1 for v in validated.values() if v.get("status") == "dead")

    # Relevance stats
    relevant = sum(
        1 for v in validated.values()
        if v.get("status") == "active" and v.get("relevant")
    )
    irrelevant = sum(
        1 for v in validated.values()
        if v.get("status") == "active" and v.get("relevant") is False
    )

    # Top new companies (new + relevant, sorted by job_count desc)
    new_relevant_slugs = set(comparison.get("new_and_relevant_slugs", []))
    top_new = []
    for slug in new_relevant_slugs:
        info = validated.get(slug, {})
        top_new.append({
            "slug": slug,
            "name": info.get("company_name", ""),
            "job_count": info.get("job_count", 0),
            "relevant_titles": info.get("relevant_titles", []),
            "locations": info.get("locations", []),
        })
    top_new.sort(key=lambda x: x["job_count"], reverse=True)

    report = {
        "run_date": datetime.now(tz=timezone.utc).strftime("%Y-%m-%d"),
        "slugs_discovered": slugs_discovered,
        "validation": {
            "active": active,
            "dormant": dormant,
            "dead": dead,
        },
        "relevance": {
            "relevant_boards": relevant,
            "irrelevant_boards": irrelevant,
        },
        "comparison": {
            "already_tracked": comparison["already_tracked"],
            "tracked_not_in_cc": comparison["tracked_not_in_cc"],
            "new_from_cc": comparison["new_from_cc"],
            "new_and_relevant": comparison["new_and_relevant"],
        },
        "top_new_companies": top_new[:100],  # Cap at 100 for readability
        "tracked_not_in_cc": comparison.get("tracked_not_in_cc_list", []),
    }

    return report


def print_summary(report: dict) -> None:
    """Print a human-readable summary to stdout."""
    print("\n" + "=" * 60)
    print("  ASHBY DISCOVERY REPORT")
    print("=" * 60)
    print(f"  Run date:           {report['run_date']}")
    print(f"  Slugs discovered:   {report['slugs_discovered']}")
    print()

    v = report["validation"]
    print("  VALIDATION")
    print(f"    Active boards:    {v['active']}")
    print(f"    Dormant (empty):  {v['dormant']}")
    print(f"    Dead (404):       {v['dead']}")
    print()

    r = report["relevance"]
    print("  RELEVANCE (Strategy & Ops titles)")
    print(f"    Relevant boards:  {r['relevant_boards']}")
    print(f"    Irrelevant:       {r['irrelevant_boards']}")
    print()

    c = report["comparison"]
    print("  DATABASE COMPARISON")
    print(f"    Already tracked:  {c['already_tracked']}")
    print(f"    Tracked not in CC:{c['tracked_not_in_cc']}")
    print(f"    New from CC:      {c['new_from_cc']}")
    print(f"    New + relevant:   {c['new_and_relevant']}")
    print()

    top = report.get("top_new_companies", [])
    if top:
        print(f"  TOP NEW COMPANIES (showing {min(len(top), 20)} of {len(top)})")
        for i, co in enumerate(top[:20], 1):
            name_display = co["name"] or co["slug"]
            locs = ", ".join(co["locations"][:3]) if co["locations"] else "N/A"
            print(f"    {i:>2}. {name_display} ({co['job_count']} jobs) [{locs}]")
            for title in co["relevant_titles"][:3]:
                print(f"        - {title}")
        print()

    missing = report.get("tracked_not_in_cc", [])
    if missing:
        print(f"  TRACKED BUT NOT IN CC ({len(missing)} slugs)")
        for s in missing[:20]:
            print(f"    - {s}")
        if len(missing) > 20:
            print(f"    ... and {len(missing) - 20} more")
        print()

    print("=" * 60)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Discover Ashby job boards via Common Crawl"
    )
    parser.add_argument(
        "--skip-crawl",
        action="store_true",
        help="Skip Common Crawl fetch, use cached slugs",
    )
    parser.add_argument(
        "--skip-validate",
        action="store_true",
        help="Skip Posting API validation, use cached results",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Only validate first N unvalidated slugs (for testing)",
    )
    parser.add_argument(
        "--insert",
        action="store_true",
        help="Insert new relevant companies into the database",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="Output report path (default: reports/ashby_discovery_{date}.json)",
    )
    args = parser.parse_args()

    start_time = time.monotonic()
    log.info("Starting Ashby discovery run")

    # Step 1: Discover slugs
    if args.skip_crawl:
        log.info("Skipping Common Crawl fetch (--skip-crawl)")
        if SLUG_CACHE_PATH.exists():
            try:
                data = json.loads(SLUG_CACHE_PATH.read_text(encoding="utf-8"))
                all_slugs = set(data) if isinstance(data, list) else set()
            except (json.JSONDecodeError, OSError):
                all_slugs = set()
            log.info("Loaded %d slugs from cache", len(all_slugs))
        else:
            log.error("No slug cache found at %s. Run without --skip-crawl first.", SLUG_CACHE_PATH)
            sys.exit(1)
    else:
        cc_slugs = discover_slugs_from_commoncrawl()
        all_slugs = merge_and_save_slugs(cc_slugs)

    slugs_discovered = len(all_slugs)

    # Step 2: Validate slugs
    if args.skip_validate:
        log.info("Skipping validation (--skip-validate)")
        cache = load_validation_cache()
        # Use cached entries for our slug set
        validated = {s: cache[s] for s in all_slugs if s in cache}
        log.info("Using %d cached validation entries (of %d slugs)", len(validated), len(all_slugs))
    else:
        validated = validate_slugs(all_slugs, limit=args.limit)

    # Step 3: Relevance scan
    validated = scan_relevance(validated)

    # Persist relevance flags back to the full cache
    full_cache = load_validation_cache()
    for slug, info in validated.items():
        if slug in full_cache and "relevant" in info:
            full_cache[slug]["relevant"] = info["relevant"]
            full_cache[slug]["relevant_titles"] = info.get("relevant_titles", [])
    save_validation_cache(full_cache)

    # Step 3b: Enrich company names for relevant boards
    enrich_company_names(validated)

    # Step 4: Compare with database
    comparison = compare_with_database(validated)

    # Step 5: Insert new relevant companies if --insert
    if args.insert:
        insert_new_companies(validated, comparison)

    # Step 6: Generate report
    report = build_report(slugs_discovered, validated, comparison)

    # Save report
    if args.output:
        output_path = Path(args.output)
    else:
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        date_str = datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")
        output_path = REPORTS_DIR / f"ashby_discovery_{date_str}.json"

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8"
    )
    log.info("Report saved to %s", output_path)

    # Print summary
    print_summary(report)

    elapsed = time.monotonic() - start_time
    log.info("Done in %.1f seconds", elapsed)


if __name__ == "__main__":
    main()
