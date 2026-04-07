#!/usr/bin/env python3
"""Discover Workday job boards via Common Crawl CDX API.

Mines Common Crawl for *.myworkdayjobs.com URLs, extracts company slugs
and site names, validates each board, and inserts new companies into Supabase.

Usage:
    python scripts/discover_workday_boards.py                  # full pipeline
    python scripts/discover_workday_boards.py --skip-crawl     # use cached slugs
    python scripts/discover_workday_boards.py --validate-only  # validate cached, skip crawl
    python scripts/discover_workday_boards.py --dry-run        # no DB writes
"""

import argparse
import json
import re
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SLUG_CACHE = PROJECT_ROOT / "_workday_slugs_from_cc.json"
VALIDATION_CACHE = PROJECT_ROOT / "_workday_validation_cache.json"

# Common Crawl indexes (recent ones)
CC_INDEXES = ["CC-MAIN-2026-12", "CC-MAIN-2026-08", "CC-MAIN-2026-04",
              "CC-MAIN-2025-21", "CC-MAIN-2025-08"]
CC_CDX_URL = "https://index.commoncrawl.org/{index}-index"

# Workday API template
WD_API = "https://{company}.wd{n}.myworkdayjobs.com/wday/cxs/{company}/{site}/jobs"

# Slugs to ignore
BLACKLIST = {
    "www", "community", "impl", "wd1", "wd2", "wd3", "wd4", "wd5",
    "wday", "cxs", "myview", "preview",
}


def extract_workday_info(url: str) -> dict | None:
    """Extract company, wd_number, and site from a Workday URL.

    URLs look like: https://company.wd5.myworkdayjobs.com/en-US/SiteName/job/Title_ID
    or: https://company.wd5.myworkdayjobs.com/SiteName
    """
    m = re.match(
        r'https?://([a-z0-9_-]+)\.wd(\d+)\.myworkdayjobs\.com(?:/(?:en-US/)?([^/?#]+))?',
        url, re.IGNORECASE
    )
    if not m:
        return None

    company = m.group(1).lower()
    wd_num = int(m.group(2))
    site = m.group(3) or ""

    if company in BLACKLIST:
        return None
    if len(company) < 2:
        return None
    # Skip job detail paths — we want board-level slugs
    if site.lower() in ("job", "jobs", "wday", "cxs", ""):
        site = ""

    return {"company": company, "wd_num": wd_num, "site": site}


def discover_from_commoncrawl() -> dict:
    """Query CC CDX for *.myworkdayjobs.com URLs, return {company: {wd_num, sites}}."""
    boards = {}  # company -> {wd_num: int, sites: set}

    # Query each wd number separately to avoid CDX timeout on broad wildcards
    wd_domains = [f"*.wd{n}.myworkdayjobs.com/*" for n in range(1, 13)]

    for index in CC_INDEXES:
        for domain in wd_domains:
            url = CC_CDX_URL.format(index=index)
            params = {
                "url": domain,
                "output": "json",
                "fl": "url",
                "limit": 50000,
            }
            wd_label = domain.split(".")[1]
            print(f"  {index} / {wd_label}...", end=" ", flush=True)
            try:
                resp = requests.get(url, params=params, timeout=120)
                if resp.status_code == 404:
                    print("not found")
                    continue
                resp.raise_for_status()
            except requests.RequestException as e:
                print(f"error: {e}")
                continue

            count_before = len(boards)
            for line in resp.text.strip().splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                raw_url = record.get("url", "")
                info = extract_workday_info(raw_url)
                if not info:
                    continue

                company = info["company"]
                if company not in boards:
                    boards[company] = {"wd_num": info["wd_num"], "sites": set()}
                if info["site"]:
                    boards[company]["sites"].add(info["site"])
                if info["wd_num"] > boards[company]["wd_num"]:
                    boards[company]["wd_num"] = info["wd_num"]

            new = len(boards) - count_before
            if new > 0:
                print(f"+{new} (total: {len(boards)})")
            else:
                print(f"0 new")

    print(f"\nCommon Crawl total: {len(boards)} unique Workday companies")
    return boards


def save_slug_cache(boards: dict):
    """Save boards dict to cache (convert sets to lists for JSON)."""
    serializable = {}
    for company, info in boards.items():
        serializable[company] = {
            "wd_num": info["wd_num"],
            "sites": sorted(info["sites"]) if isinstance(info["sites"], set) else info["sites"],
        }
    SLUG_CACHE.write_text(json.dumps(serializable, indent=2) + "\n", encoding="utf-8")
    print(f"Saved {len(serializable)} companies to {SLUG_CACHE.name}")


def load_slug_cache() -> dict:
    """Load cached boards, converting sites back to sets."""
    if not SLUG_CACHE.exists():
        return {}
    data = json.loads(SLUG_CACHE.read_text(encoding="utf-8"))
    for company in data:
        data[company]["sites"] = set(data[company].get("sites", []))
    return data


def validate_board(company: str, wd_num: int, sites: set) -> dict | None:
    """Validate a Workday board. Returns result dict or None."""
    # Try known sites first, then common fallbacks
    candidates = list(sites)
    for fallback in ["External", "careers", "Jobs", "ExternalSite",
                     f"{company}_External_Career", "en-US/External"]:
        if fallback not in candidates:
            candidates.append(fallback)

    for site in candidates:
        url = WD_API.format(company=company, n=wd_num, site=site)
        try:
            r = requests.post(url, timeout=5, json={
                "appliedFacets": {}, "limit": 1, "offset": 0, "searchText": ""
            })
            if r.status_code == 200:
                data = r.json()
                total = data.get("total", 0)
                if total > 0:
                    return {
                        "status": "active",
                        "job_count": total,
                        "wd_num": wd_num,
                        "site": site,
                        "careers_url": f"https://{company}.wd{wd_num}.myworkdayjobs.com/{site}",
                    }
        except Exception:
            pass

    # Try other wd numbers if the known one failed
    for alt_n in [1, 5, 3, 2, 4]:
        if alt_n == wd_num:
            continue
        for site in ["External", "careers", "Jobs"]:
            url = WD_API.format(company=company, n=alt_n, site=site)
            try:
                r = requests.post(url, timeout=5, json={
                    "appliedFacets": {}, "limit": 1, "offset": 0, "searchText": ""
                })
                if r.status_code == 200:
                    data = r.json()
                    total = data.get("total", 0)
                    if total > 0:
                        return {
                            "status": "active",
                            "job_count": total,
                            "wd_num": alt_n,
                            "site": site,
                            "careers_url": f"https://{company}.wd{alt_n}.myworkdayjobs.com/{site}",
                        }
            except Exception:
                pass

    return None


def validate_all(boards: dict, concurrency: int = 5) -> dict:
    """Validate all boards, return {company: result}."""
    # Load existing cache
    cache = {}
    if VALIDATION_CACHE.exists():
        try:
            cache = json.loads(VALIDATION_CACHE.read_text(encoding="utf-8"))
        except Exception:
            pass

    to_validate = {c: info for c, info in boards.items() if c not in cache}
    print(f"\nValidating {len(to_validate)} boards ({len(cache)} cached)...")

    done = 0
    active = 0

    def _validate(company, info):
        return company, validate_board(company, info["wd_num"], info["sites"])

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = {pool.submit(_validate, c, info): c for c, info in to_validate.items()}
        for fut in as_completed(futures):
            company, result = fut.result()
            done += 1
            if result:
                cache[company] = result
                active += 1
                print(f"  [{done}/{len(to_validate)}] ACTIVE: {company} "
                      f"({result['job_count']} jobs, wd{result['wd_num']}/{result['site']})")
            else:
                cache[company] = {"status": "dead"}
                if done % 100 == 0:
                    print(f"  [{done}/{len(to_validate)}] ... ({active} active so far)")

            # Save every 200
            if done % 200 == 0:
                VALIDATION_CACHE.write_text(json.dumps(cache, indent=2) + "\n", encoding="utf-8")

    VALIDATION_CACHE.write_text(json.dumps(cache, indent=2) + "\n", encoding="utf-8")
    total_active = sum(1 for v in cache.values() if v.get("status") == "active")
    total_dead = sum(1 for v in cache.values() if v.get("status") == "dead")
    print(f"\nValidation complete: {total_active} active, {total_dead} dead")
    return cache


def insert_new_companies(cache: dict, dry_run: bool = False):
    """Insert active Workday boards into companies table."""
    import os
    from supabase import create_client
    sb = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_KEY"])

    # Get existing workday companies
    existing = set()
    offset = 0
    while True:
        batch = sb.table("companies").select("ats_token").eq("ats_provider", "workday").range(offset, offset + 999).execute()
        for r in batch.data:
            existing.add(r["ats_token"])
        if len(batch.data) < 1000:
            break
        offset += 1000

    active = {c: v for c, v in cache.items() if v.get("status") == "active" and c not in existing}
    print(f"\nNew active boards not in DB: {len(active)} (existing workday: {len(existing)})")

    if dry_run:
        print("[DRY RUN] Would add:")
        for c, v in sorted(active.items())[:30]:
            print(f"  {c:30s} wd{v['wd_num']}/{v['site']} ({v['job_count']} jobs)")
        if len(active) > 30:
            print(f"  ... and {len(active) - 30} more")
        return 0

    added = 0
    errors = 0
    for company, info in sorted(active.items()):
        name = company.replace("-", " ").replace("_", " ").title()
        try:
            sb.table("companies").insert({
                "name": name,
                "ats_provider": "workday",
                "ats_token": company,
                "careers_url": info.get("careers_url", ""),
                "is_active": True,
            }).execute()
            added += 1
        except Exception as e:
            if "23505" in str(e):
                pass  # dupe
            else:
                errors += 1
                if errors <= 3:
                    print(f"  Error: {company}: {e}")

    print(f"Added: {added} | Errors: {errors}")
    return added


def main():
    parser = argparse.ArgumentParser(description="Discover Workday job boards via Common Crawl")
    parser.add_argument("--skip-crawl", action="store_true", help="Use cached slugs")
    parser.add_argument("--validate-only", action="store_true", help="Skip crawl, just validate")
    parser.add_argument("--dry-run", action="store_true", help="No DB writes")
    parser.add_argument("--concurrency", type=int, default=5)
    args = parser.parse_args()

    # Phase 1: Discover from Common Crawl
    if args.skip_crawl or args.validate_only:
        boards = load_slug_cache()
        print(f"Loaded {len(boards)} cached Workday slugs")
    else:
        print("Phase 1: Mining Common Crawl for Workday boards...")
        boards = discover_from_commoncrawl()

        # Merge with existing cache
        existing = load_slug_cache()
        for company, info in existing.items():
            if company not in boards:
                boards[company] = info
            else:
                boards[company]["sites"] |= info["sites"]

        save_slug_cache(boards)

    # Phase 2: Validate
    print(f"\nPhase 2: Validating {len(boards)} Workday boards...")
    cache = validate_all(boards, args.concurrency)

    # Phase 3: Insert
    added = insert_new_companies(cache, args.dry_run)

    # Summary
    total_active = sum(1 for v in cache.values() if v.get("status") == "active")
    print(f"\n=== SUMMARY ===")
    print(f"Total Workday slugs: {len(boards)}")
    print(f"Active boards: {total_active}")
    print(f"New companies added: {added}")


if __name__ == "__main__":
    main()
