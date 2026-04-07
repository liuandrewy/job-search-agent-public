"""Un-dup false positive duplicate_of relationships.

Reads the audit JSON, identifies true false positives, and clears
their duplicate_of pointers.

Usage:
    py scripts/fix_false_positive_dupes.py --dry-run    # Show what would be fixed
    py scripts/fix_false_positive_dupes.py --execute     # Apply fixes
"""

import argparse
import json
import os
import sys
from collections import defaultdict
from difflib import SequenceMatcher

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
from supabase import create_client

from src.processing.fuzzy_dedup_utils import (
    normalize_title_for_dedup,
    normalize_company_for_dedup,
    compute_title_similarity,
    is_seniority_or_level_difference,
    is_false_positive_match,
)

load_dotenv()

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or os.environ["SUPABASE_SERVICE_KEY"]

SELECT = (
    "id, title, company_name, location_bucket, resume_fit_score, "
    "triage_verdict, first_seen_at, duplicate_of, is_hidden, is_applied, "
    "application_id"
)


def fetch_all_duplicates(client):
    """Fetch all jobs where duplicate_of IS NOT NULL (paginated)."""
    dupes = []
    page_size = 1000
    offset = 0
    while True:
        result = (
            client.table("jobs")
            .select(SELECT)
            .not_.is_("duplicate_of", "null")
            .range(offset, offset + page_size - 1)
            .execute()
        )
        batch = result.data or []
        dupes.extend(batch)
        if len(batch) < page_size:
            break
        offset += page_size
    return dupes


def fetch_jobs_by_ids(client, ids):
    """Fetch jobs by a list of IDs (chunked)."""
    jobs = {}
    chunk_size = 100
    for i in range(0, len(ids), chunk_size):
        chunk = ids[i : i + chunk_size]
        result = (
            client.table("jobs")
            .select(SELECT)
            .in_("id", chunk)
            .execute()
        )
        for row in result.data or []:
            jobs[row["id"]] = row
    return jobs


def is_false_positive(dupe, primary):
    """Return (True, reason) if this pair should be un-duped."""
    t_dupe = dupe.get("title") or ""
    t_primary = primary.get("title") or ""

    norm_d = normalize_title_for_dedup(t_dupe)
    norm_p = normalize_title_for_dedup(t_primary)
    norm_sim = compute_title_similarity(norm_d, norm_p)

    c_dupe_norm = normalize_company_for_dedup(dupe.get("company_name") or "")
    c_primary_norm = normalize_company_for_dedup(primary.get("company_name") or "")

    # Different companies (after normalization) — always false positive
    if c_dupe_norm != c_primary_norm:
        return True, f"company_mismatch ({c_dupe_norm} vs {c_primary_norm})"

    # Seniority/level difference — different roles
    if is_seniority_or_level_difference(norm_d, norm_p):
        return True, f"seniority_diff ({norm_d} vs {norm_p})"

    # False positive guard (C-suite, function prefix, location code)
    if is_false_positive_match(norm_d, norm_p):
        return True, f"fp_guard ({norm_d} vs {norm_p})"

    # Title similarity well below threshold — URL merge victim
    if norm_sim < 0.90:
        return True, f"low_similarity {norm_sim:.3f} ({norm_d} vs {norm_p})"

    return False, ""


def main():
    parser = argparse.ArgumentParser(description="Fix false positive dedup merges")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--execute", action="store_true")
    args = parser.parse_args()

    client = create_client(SUPABASE_URL, SUPABASE_KEY)

    print("Fetching all duplicate jobs...")
    dupes = fetch_all_duplicates(client)
    print(f"Found {len(dupes)} jobs with duplicate_of set")

    primary_ids = list({d["duplicate_of"] for d in dupes})
    print(f"Fetching {len(primary_ids)} primary jobs...")
    primaries = fetch_jobs_by_ids(client, primary_ids)

    # Find false positives
    to_fix = []
    for d in dupes:
        pid = d["duplicate_of"]
        primary = primaries.get(pid)
        if not primary:
            continue
        fp, reason = is_false_positive(d, primary)
        if fp:
            to_fix.append({
                "dupe_id": d["id"],
                "primary_id": pid,
                "dupe_title": d.get("title"),
                "primary_title": primary.get("title"),
                "dupe_company": d.get("company_name"),
                "primary_company": primary.get("company_name"),
                "reason": reason,
                "dupe_applied": bool(d.get("is_applied") or d.get("application_id")),
            })

    # Group by reason category
    by_reason = defaultdict(list)
    for item in to_fix:
        cat = item["reason"].split("(")[0].strip().split(" ")[0]
        by_reason[cat].append(item)

    print(f"\n{'='*70}")
    print(f"  FALSE POSITIVES TO FIX: {len(to_fix)}")
    print(f"{'='*70}")
    for cat, items in sorted(by_reason.items()):
        print(f"  {cat}: {len(items)}")
    print()

    for item in to_fix:
        applied_tag = " ** APPLIED **" if item["dupe_applied"] else ""
        print(f"  [{item['reason']}]{applied_tag}")
        print(f"    {item['dupe_title']}  @  {item['dupe_company']}")
        print(f"    -> {item['primary_title']}  @  {item['primary_company']}")

    if not to_fix:
        print("No false positives found.")
        return

    if args.dry_run:
        print(f"\nDry run complete. {len(to_fix)} pairs would be un-duped.")
        return

    # Execute: clear duplicate_of for false positives
    print(f"\nClearing duplicate_of for {len(to_fix)} false positives...")
    fixed = 0
    failed = 0
    chunk_size = 50
    dupe_ids = [item["dupe_id"] for item in to_fix]

    for i in range(0, len(dupe_ids), chunk_size):
        chunk = dupe_ids[i : i + chunk_size]
        try:
            client.table("jobs").update({"duplicate_of": None}).in_("id", chunk).execute()
            fixed += len(chunk)
            print(f"  Fixed {fixed}/{len(dupe_ids)}")
        except Exception as e:
            print(f"  ERROR on chunk {i // chunk_size + 1}: {e}")
            failed += len(chunk)

    print(f"\nDone. Fixed: {fixed}, Failed: {failed}")

    # Save log
    log_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "_dedup_fixes.json")
    with open(log_path, "w") as f:
        json.dump(to_fix, f, indent=2, default=str)
    print(f"Fix log written to {log_path}")


if __name__ == "__main__":
    main()
