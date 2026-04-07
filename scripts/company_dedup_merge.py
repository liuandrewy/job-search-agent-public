#!/usr/bin/env python3
"""
One-time batch company deduplication.

Identifies duplicate companies by normalized name, picks a canonical winner
(most jobs, prefer active, prefer clean name), re-points jobs, and deactivates donors.

Usage:
    python scripts/company_dedup_merge.py                    # dry-run (default)
    python scripts/company_dedup_merge.py --execute          # execute merges
    python scripts/company_dedup_merge.py --show-skipped     # also show skipped ambiguous groups
"""

import argparse
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

import dotenv

dotenv.load_dotenv()

from supabase import create_client

# ── Ambiguous names: generic words that could be different companies ──────────
AMBIGUOUS_NAMES = {
    "ans", "atlas", "augment", "flash", "hive", "range", "relay", "rex", "sage",
    "source", "super", "titan", "moment", "nominal", "cedar",
    "glide", "remote", "fetch", "january", "odyssey", "runway",
}

# ── Known-same overrides: ambiguous names that ARE the same company ───────────
KNOWN_SAME = {
    # Add entries here as you confirm them, e.g.:
    # "relay": True,
}


def normalize_company_name(name: str) -> str:
    """Normalize a company name for dedup grouping."""
    key = name.lower().replace("-", " ").replace("_", " ").strip()
    for suffix in [" inc", " llc", " ltd", " corp", " co", " technologies", " technology"]:
        if key.endswith(suffix):
            key = key[: -len(suffix)].strip()
    key = re.sub(r"[^a-z0-9 ]", "", key).strip()
    key = re.sub(r" +", " ", key)
    return key


def pick_canonical(companies: list[dict], job_counts: dict[str, int]) -> tuple[dict, list[dict]]:
    """Pick the canonical company from a group. Returns (canonical, donors)."""
    # Score each candidate
    scored = []
    for c in companies:
        jc = job_counts.get(c["id"], 0)
        active = 1 if c["is_active"] else 0
        # Penalize trailing spaces in name
        name_clean = 0 if c["name"].strip() != c["name"] else 1
        scored.append((jc, active, name_clean, c))

    # Sort: most jobs first, then active, then clean name
    scored.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)

    canonical = scored[0][3]
    donors = [s[3] for s in scored[1:]]
    return canonical, donors


def main():
    parser = argparse.ArgumentParser(description="Company dedup merge")
    parser.add_argument("--execute", action="store_true", help="Execute merges (default: dry-run)")
    parser.add_argument("--show-skipped", action="store_true", help="Show skipped ambiguous groups")
    parser.add_argument("--include-ambiguous", action="store_true",
                        help="Include ambiguous groups (use with caution)")
    args = parser.parse_args()

    sb = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_KEY"])

    # ── Fetch all companies ──────────────────────────────────────────────
    print("Fetching companies...")
    all_companies = []
    offset = 0
    while True:
        r = sb.table("companies").select(
            "id,name,ats_provider,ats_token,is_active"
        ).range(offset, offset + 999).execute()
        all_companies.extend(r.data)
        if len(r.data) < 1000:
            break
        offset += 1000
    print(f"  {len(all_companies)} companies fetched")

    # ── Build duplicate groups ───────────────────────────────────────────
    norm = defaultdict(list)
    for c in all_companies:
        key = normalize_company_name(c.get("name") or "")
        if key:
            norm[key].append(c)

    all_groups = {k: v for k, v in norm.items() if len(v) > 1}
    print(f"  {len(all_groups)} duplicate groups found")

    # ── Separate ambiguous vs confident ──────────────────────────────────
    confident_groups = {}
    skipped_groups = {}
    for key, companies in all_groups.items():
        if key in KNOWN_SAME:
            confident_groups[key] = companies
        elif key in AMBIGUOUS_NAMES and not args.include_ambiguous:
            skipped_groups[key] = companies
        else:
            confident_groups[key] = companies

    print(f"  {len(confident_groups)} groups to merge, {len(skipped_groups)} skipped (ambiguous)")

    if args.show_skipped and skipped_groups:
        print("\n-- Skipped (ambiguous) groups --")
        for key, companies in sorted(skipped_groups.items()):
            tokens = [f"{c['name']} ({c['ats_provider']}/{c['ats_token']})" for c in companies]
            print(f"  {key}: {', '.join(tokens)}")

    # ── Count jobs per company ───────────────────────────────────────────
    dupe_ids = [c["id"] for group in confident_groups.values() for c in group]
    print(f"\nCounting jobs for {len(dupe_ids)} company IDs...")
    job_counts = defaultdict(int)
    for i in range(0, len(dupe_ids), 50):
        chunk = dupe_ids[i : i + 50]
        r = sb.table("jobs").select("company_id").in_("company_id", chunk).execute()
        for j in r.data:
            job_counts[j["company_id"]] += 1

    # ── Build merge plan ─────────────────────────────────────────────────
    merge_plan = []
    for key, companies in sorted(confident_groups.items()):
        canonical, donors = pick_canonical(companies, job_counts)
        donor_details = []
        total_donor_jobs = 0
        for d in donors:
            jc = job_counts.get(d["id"], 0)
            total_donor_jobs += jc
            donor_details.append({
                "id": d["id"],
                "name": d["name"],
                "ats_provider": d["ats_provider"],
                "ats_token": d["ats_token"],
                "is_active": d["is_active"],
                "job_count": jc,
            })

        merge_plan.append({
            "group_key": key,
            "canonical": {
                "id": canonical["id"],
                "name": canonical["name"],
                "ats_provider": canonical["ats_provider"],
                "ats_token": canonical["ats_token"],
                "is_active": canonical["is_active"],
                "job_count": job_counts.get(canonical["id"], 0),
            },
            "donors": donor_details,
            "jobs_to_repoint": total_donor_jobs,
        })

    # ── Print merge plan ─────────────────────────────────────────────────
    total_repoints = sum(m["jobs_to_repoint"] for m in merge_plan)
    total_donors = sum(len(m["donors"]) for m in merge_plan)
    print(f"\n{'=' * 70}")
    print(f"MERGE PLAN: {len(merge_plan)} groups, {total_donors} donors -> {total_repoints} jobs to re-point")
    print(f"{'=' * 70}")

    for m in merge_plan:
        c = m["canonical"]
        print(f"\n  {m['group_key']}:")
        print(f"    * KEEP: {c['name']} ({c['ats_provider']}/{c['ats_token']}) "
              f"[{c['job_count']} jobs, active={c['is_active']}]")
        for d in m["donors"]:
            print(f"    -> MERGE: {d['name']} ({d['ats_provider']}/{d['ats_token']}) "
                  f"[{d['job_count']} jobs, active={d['is_active']}]")

    # ── Save plan to JSON ────────────────────────────────────────────────
    plan_path = Path("_company_dedup_plan.json")
    plan_path.write_text(json.dumps(merge_plan, indent=2))
    print(f"\nPlan saved to {plan_path}")

    if not args.execute:
        print("\n  *** DRY RUN — pass --execute to apply ***")
        return

    # ── Execute merges ───────────────────────────────────────────────────
    print(f"\n{'=' * 70}")
    print("EXECUTING MERGES...")
    print(f"{'=' * 70}")

    merged_count = 0
    repointed_count = 0
    errors = []

    for m in merge_plan:
        canonical_id = m["canonical"]["id"]
        for d in m["donors"]:
            donor_id = d["id"]
            try:
                # 1. Re-point jobs from donor to canonical
                if d["job_count"] > 0:
                    r = sb.table("jobs").update(
                        {"company_id": canonical_id}
                    ).eq("company_id", donor_id).execute()
                    repointed_count += len(r.data)
                    print(f"  OK {m['group_key']}: re-pointed {len(r.data)} jobs "
                          f"from {d['ats_provider']}/{d['ats_token']} -> {m['canonical']['ats_token']}")

                # 2. Set canonical_company_id on donor (keeps it active for discovery
                #    but future jobs resolve to canonical automatically)
                sb.table("companies").update(
                    {"canonical_company_id": canonical_id}
                ).eq("id", donor_id).execute()
                merged_count += 1

            except Exception as e:
                errors.append({"group": m["group_key"], "donor_id": donor_id, "error": str(e)})
                print(f"  ERR ERROR {m['group_key']} donor {donor_id}: {e}")

    print(f"\n{'=' * 70}")
    print(f"DONE: {merged_count} donors linked to canonical, {repointed_count} jobs re-pointed")
    if errors:
        print(f"  {len(errors)} errors:")
        for e in errors:
            print(f"    {e['group']}: {e['error']}")
    print(f"{'=' * 70}")


if __name__ == "__main__":
    main()
