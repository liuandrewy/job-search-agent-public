"""Deactivate duplicate/malformed Workday company entries.

7 companies have TWO entries: one with a proper Workday careers URL
(e.g. https://company.wd5.myworkdayjobs.com/en-US/External)
and one with a bare stub URL (e.g. https://companyname).

This script identifies the bad entries and sets is_active=false.
"""

import sys, os, json

# Ensure project root is on sys.path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.storage.supabase_client import SupabaseClient

BAD_TOKENS = ["disney", "globalfoundries", "workday", "bonterra", "sailpoint", "q2ebanking", "yeticoolers"]

def main():
    db = SupabaseClient()

    # Fetch all Workday companies
    result = (
        db.client.table("companies")
        .select("id, name, ats_provider, ats_token, careers_url, is_active")
        .eq("ats_provider", "workday")
        .execute()
    )
    all_workday = result.data
    print(f"Total Workday company entries: {len(all_workday)}\n")

    # Group by ats_token to find duplicates
    by_token = {}
    for c in all_workday:
        token = (c.get("ats_token") or "").lower()
        by_token.setdefault(token, []).append(c)

    bad_ids = []

    for token in BAD_TOKENS:
        entries = by_token.get(token, [])
        if not entries:
            print(f"[{token}] NOT FOUND in Workday companies")
            continue

        print(f"=== {token} ({len(entries)} entries) ===")
        for e in entries:
            url = e.get("careers_url") or ""
            # A proper Workday URL contains myworkdayjobs.com or a path segment
            is_proper = "myworkdayjobs.com" in url or "/en-US/" in url or "/External" in url
            tag = "GOOD" if is_proper else "BAD "
            active = e.get("is_active")
            print(f"  [{tag}] id={e['id']}  active={active}  url={url}")
            if not is_proper:
                bad_ids.append(e["id"])
        print()

    if not bad_ids:
        print("No malformed entries found. Nothing to do.")
        return

    print(f"--- Deactivating {len(bad_ids)} malformed entries ---")
    for bid in bad_ids:
        resp = (
            db.client.table("companies")
            .update({"is_active": False})
            .eq("id", bid)
            .execute()
        )
        updated = resp.data
        if updated:
            print(f"  Deactivated id={bid}  name={updated[0].get('name')}")
        else:
            print(f"  WARNING: update returned no data for id={bid}")

    print(f"\nDone. {len(bad_ids)} entries set to is_active=false.")


if __name__ == "__main__":
    main()
