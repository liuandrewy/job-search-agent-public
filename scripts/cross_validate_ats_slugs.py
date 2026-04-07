"""Cross-validate ATS slugs across Lever, Greenhouse, and Ashby.

Finds companies whose board died on one ATS but is alive on another,
indicating they switched providers. Outputs actionable results for DB updates.

Usage:
    python scripts/cross_validate_ats_slugs.py [--dry-run] [--concurrency 10]
"""

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent

# ATS board URL patterns — a 200 with job content = alive
ATS_URLS = {
    "greenhouse": "https://job-boards.greenhouse.io/{slug}",
    "lever": "https://jobs.lever.co/{slug}",
    "ashby": "https://jobs.ashbyhq.com/{slug}",
}


def load_validation_cache(name: str) -> dict:
    """Load a validation cache JSON, return {slug: {status, ...}}."""
    path = ROOT / f"_{name}_validation_cache.json"
    if not path.exists():
        print(f"  [WARN] No cache file: {path.name}")
        return {}
    with open(path) as f:
        return json.load(f)


def get_dead_slugs(cache: dict) -> set:
    return {slug for slug, v in cache.items() if v.get("status") == "dead"}


def check_slug_alive(slug: str, ats: str, timeout: float = 10.0) -> bool:
    """Check if a slug is alive on the given ATS. Returns True if board exists with jobs."""
    url = ATS_URLS[ats].format(slug=slug)
    try:
        resp = requests.get(url, timeout=timeout, allow_redirects=True)
        if resp.status_code != 200:
            return False
        text = resp.text.lower()
        # 404 pages / empty boards
        if "page not found" in text or "no open positions" in text:
            return False
        # Greenhouse: look for job links
        if ats == "greenhouse":
            return 'class="opening"' in text or "job-board" in text
        # Lever: look for posting divs
        if ats == "lever":
            return "posting-title" in text or "postings-group" in text
        # Ashby: empty/fake boards return a 6343-byte shell page with generic
        # "Jobs" title. Real boards are much larger and include the company name
        # in the <title>.
        if ats == "ashby":
            if len(resp.text) < 8000:
                return False  # generic shell page
            return True
        return True
    except (requests.RequestException, Exception):
        return False


def cross_validate(dead_slugs: set, source_ats: str, target_ats: str,
                   concurrency: int = 10) -> list:
    """Check dead slugs from source_ats against target_ats. Returns list of alive matches."""
    matches = []
    total = len(dead_slugs)
    if total == 0:
        return matches

    print(f"\n  Checking {total} dead {source_ats} slugs against {target_ats}...")

    done = 0
    alive_count = 0

    def _check(slug):
        return slug, check_slug_alive(slug, target_ats)

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = {pool.submit(_check, s): s for s in sorted(dead_slugs)}
        for fut in as_completed(futures):
            slug, is_alive = fut.result()
            done += 1
            if is_alive:
                alive_count += 1
                matches.append(slug)
                print(f"    [{done}/{total}] FOUND: {slug} -> alive on {target_ats}")
            elif done % 200 == 0:
                print(f"    [{done}/{total}] ... ({alive_count} found so far)")

    return matches


def main():
    parser = argparse.ArgumentParser(description="Cross-validate ATS slugs")
    parser.add_argument("--dry-run", action="store_true", help="Skip DB updates")
    parser.add_argument("--concurrency", type=int, default=10, help="Parallel requests")
    args = parser.parse_args()

    print("Loading validation caches...")
    caches = {}
    for ats in ["lever", "greenhouse", "ashby"]:
        caches[ats] = load_validation_cache(ats)
        dead = get_dead_slugs(caches[ats])
        alive_count = len(caches[ats]) - len(dead)
        print(f"  {ats}: {len(caches[ats])} total, {alive_count} alive, {len(dead)} dead")

    # Build cross-check pairs: for each ATS, check dead slugs against the other two
    pairs = [
        ("lever", "greenhouse"),
        ("lever", "ashby"),
        ("greenhouse", "lever"),
        ("greenhouse", "ashby"),
        ("ashby", "lever"),
        ("ashby", "greenhouse"),
    ]

    all_results = {}
    for source, target in pairs:
        dead = get_dead_slugs(caches[source])
        # Skip slugs already known alive on target
        already_alive = {s for s, v in caches[target].items() if v.get("status") != "dead"}
        # Only check slugs that exist in source's dead list (the slug itself may not
        # exist in target cache at all — that's exactly what we want to discover)
        candidates = dead  # check all dead source slugs against target
        matches = cross_validate(candidates, source, target, args.concurrency)
        key = f"{source}_dead_on_{target}"
        all_results[key] = matches

    # Summary
    print("\n" + "=" * 60)
    print("RESULTS SUMMARY")
    print("=" * 60)

    actionable = []
    for source, target in pairs:
        key = f"{source}_dead_on_{target}"
        matches = all_results[key]
        if matches:
            print(f"\n  {source} -> {target}: {len(matches)} swapped")
            for slug in sorted(matches):
                print(f"    {slug}")
                actionable.append({
                    "slug": slug,
                    "dead_on": source,
                    "alive_on": target,
                })

    if not actionable:
        print("\n  No ATS swaps detected.")
        return

    # Save results
    out_path = ROOT / "_ats_swap_results.json"
    with open(out_path, "w") as f:
        json.dump(actionable, f, indent=2)
    print(f"\n  Saved {len(actionable)} results to {out_path.name}")

    if args.dry_run:
        print("\n  [DRY RUN] Skipping DB updates.")
        return

    # Apply updates: add new companies for swapped slugs
    print(f"\n  Updating database...")
    from dotenv import load_dotenv
    load_dotenv()
    from src.storage.supabase_client import get_client
    sb = get_client()

    added = 0
    skipped = 0
    for item in actionable:
        slug = item["slug"]
        target_ats = item["alive_on"]

        # Check if already exists on target ATS
        existing = (sb.table("companies")
                    .select("id,name,ats_provider,ats_token")
                    .eq("ats_provider", target_ats)
                    .eq("ats_token", slug)
                    .execute())
        if existing.data:
            skipped += 1
            continue

        # Check if exists on dead ATS (to get the company name)
        old = (sb.table("companies")
               .select("id,name,ats_provider,ats_token,industry")
               .eq("ats_provider", item["dead_on"])
               .eq("ats_token", slug)
               .execute())

        if old.data:
            name = old.data[0]["name"]
            industry = old.data[0].get("industry")
        else:
            # Format slug as name
            name = slug.replace("-", " ").replace("_", " ").title()
            industry = None

        insert = {
            "name": name,
            "ats_provider": target_ats,
            "ats_token": slug,
            "is_active": True,
        }
        if industry:
            insert["industry"] = industry

        sb.table("companies").insert(insert).execute()
        added += 1
        print(f"    Added: {name} ({slug}) on {target_ats}")

    print(f"\n  Done: {added} added, {skipped} already existed")


if __name__ == "__main__":
    main()
