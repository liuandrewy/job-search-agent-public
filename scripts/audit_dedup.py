"""Audit duplicate_of relationships for false positives.

Fetches all jobs with duplicate_of set, compares them to their primary,
and flags potential false positives by similarity tier.
"""

import os
import sys
import json
from collections import defaultdict
from difflib import SequenceMatcher

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from supabase import create_client

from src.processing.fuzzy_dedup_utils import (
    normalize_title_for_dedup,
    normalize_company_for_dedup,
    compute_title_similarity,
    is_seniority_or_level_difference,
    is_false_positive_match,
)

# ── Supabase setup ──────────────────────────────────────────────
from dotenv import load_dotenv
load_dotenv()

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or os.environ["SUPABASE_SERVICE_KEY"]
client = create_client(SUPABASE_URL, SUPABASE_KEY)

SELECT = (
    "id, title, company_name, location_bucket, resume_fit_score, "
    "triage_verdict, first_seen_at, duplicate_of, is_hidden, is_applied, "
    "application_id"
)


def fetch_all_duplicates():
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


def fetch_jobs_by_ids(ids):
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


def classify_pair(dupe, primary):
    """Classify a dupe→primary pair. Returns a dict with analysis."""
    t_dupe = dupe.get("title") or ""
    t_primary = primary.get("title") or ""
    c_dupe_raw = (dupe.get("company_name") or "").strip().lower()
    c_primary_raw = (primary.get("company_name") or "").strip().lower()
    c_dupe_norm = normalize_company_for_dedup(dupe.get("company_name") or "")
    c_primary_norm = normalize_company_for_dedup(primary.get("company_name") or "")

    norm_d = normalize_title_for_dedup(t_dupe)
    norm_p = normalize_title_for_dedup(t_primary)

    raw_sim = SequenceMatcher(None, t_dupe.lower().strip(), t_primary.lower().strip()).ratio()
    norm_sim = compute_title_similarity(norm_d, norm_p)

    seniority_diff = is_seniority_or_level_difference(norm_d, norm_p)
    fp_match = is_false_positive_match(norm_d, norm_p)
    # Compare normalized company names — raw name differences (Crusoe vs Crusoe Energy)
    # are expected cross-ATS variants, not real mismatches
    company_mismatch = c_dupe_norm != c_primary_norm

    # Risk tiers
    flags = []
    if company_mismatch:
        flags.append("COMPANY_MISMATCH")
    if c_dupe_raw != c_primary_raw and not company_mismatch:
        flags.append("COMPANY_NAME_VARIANT")
    if seniority_diff:
        flags.append("SENIORITY_DIFF")
    if fp_match:
        flags.append("FALSE_POSITIVE_GUARD_TRIGGERED")
    if norm_sim < 0.90:
        flags.append("LOW_SIMILARITY")
    elif norm_sim < 0.95:
        flags.append("BELOW_THRESHOLD")
    if dupe.get("is_applied") or dupe.get("application_id"):
        flags.append("APPLIED_JOB_DUPED")
    if primary.get("is_applied") or primary.get("application_id"):
        flags.append("PRIMARY_IS_APPLIED")

    # Determine risk level
    if company_mismatch or seniority_diff or fp_match:
        risk = "HIGH"
    elif norm_sim < 0.95:
        risk = "MEDIUM"
    elif dupe.get("is_applied") or dupe.get("application_id"):
        risk = "MEDIUM"
    else:
        risk = "LOW"

    return {
        "dupe_id": dupe["id"],
        "primary_id": primary["id"],
        "dupe_title": t_dupe,
        "primary_title": t_primary,
        "dupe_company": dupe.get("company_name"),
        "primary_company": primary.get("company_name"),
        "dupe_location": dupe.get("location_bucket"),
        "primary_location": primary.get("location_bucket"),
        "raw_similarity": round(raw_sim, 3),
        "norm_similarity": round(norm_sim, 3),
        "norm_dupe": norm_d,
        "norm_primary": norm_p,
        "seniority_diff": seniority_diff,
        "false_positive_guard": fp_match,
        "company_mismatch": company_mismatch,
        "dupe_score": dupe.get("resume_fit_score"),
        "primary_score": primary.get("resume_fit_score"),
        "dupe_verdict": dupe.get("triage_verdict"),
        "primary_verdict": primary.get("triage_verdict"),
        "dupe_applied": bool(dupe.get("is_applied") or dupe.get("application_id")),
                "flags": flags,
        "risk": risk,
    }


def main():
    print("Fetching all duplicate jobs...")
    dupes = fetch_all_duplicates()
    print(f"Found {len(dupes)} jobs with duplicate_of set")

    if not dupes:
        print("No duplicates to audit.")
        return

    # Fetch all primaries
    primary_ids = list({d["duplicate_of"] for d in dupes})
    print(f"Fetching {len(primary_ids)} primary jobs...")
    primaries = fetch_jobs_by_ids(primary_ids)

    # Classify every pair
    results = []
    orphans = []
    for d in dupes:
        pid = d["duplicate_of"]
        primary = primaries.get(pid)
        if not primary:
            orphans.append(d)
            continue
        results.append(classify_pair(d, primary))

    # Sort by risk (HIGH first), then by similarity ascending
    risk_order = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
    results.sort(key=lambda r: (risk_order[r["risk"]], r["norm_similarity"]))

    # ── Summary ──────────────────────────────────────────────
    by_risk = defaultdict(list)
    for r in results:
        by_risk[r["risk"]].append(r)

    print(f"\n{'='*70}")
    print(f"  DEDUP AUDIT RESULTS")
    print(f"{'='*70}")
    print(f"  Total duplicate pairs:  {len(results)}")
    print(f"  Orphans (missing primary): {len(orphans)}")
    print(f"  HIGH risk:   {len(by_risk['HIGH'])}")
    print(f"  MEDIUM risk: {len(by_risk['MEDIUM'])}")
    print(f"  LOW risk:    {len(by_risk['LOW'])}")
    print(f"{'='*70}\n")

    # -- HIGH risk detail --
    if by_risk["HIGH"]:
        print(f"{'-'*70}")
        print(f"  HIGH RISK -- likely false positives ({len(by_risk['HIGH'])})")
        print(f"{'-'*70}")
        for r in by_risk["HIGH"]:
            _print_pair(r)

    # -- MEDIUM risk detail --
    if by_risk["MEDIUM"]:
        print(f"\n{'-'*70}")
        print(f"  MEDIUM RISK -- worth reviewing ({len(by_risk['MEDIUM'])})")
        print(f"{'-'*70}")
        for r in by_risk["MEDIUM"]:
            _print_pair(r)

    # -- LOW risk summary --
    if by_risk["LOW"]:
        print(f"\n{'-'*70}")
        print(f"  LOW RISK -- {len(by_risk['LOW'])} pairs (exact or near-exact matches)")
        print(f"{'-'*70}")
        # Just show similarity distribution
        sims = [r["norm_similarity"] for r in by_risk["LOW"]]
        exact = sum(1 for s in sims if s == 1.0)
        near = sum(1 for s in sims if 0.95 <= s < 1.0)
        print(f"  Exact (1.0): {exact}  |  Near (0.95-0.99): {near}")
        # Show a few examples of near-matches
        near_matches = [r for r in by_risk["LOW"] if r["norm_similarity"] < 1.0]
        if near_matches:
            print(f"\n  Sample near-matches:")
            for r in near_matches[:10]:
                print(f"    [{r['norm_similarity']:.3f}] {r['dupe_title']}")
                print(f"        vs {r['primary_title']}  @ {r['dupe_company']}")

    # -- Orphans --
    if orphans:
        print(f"\n{'-'*70}")
        print(f"  ORPHANS -- duplicate_of points to missing job ({len(orphans)})")
        print(f"{'-'*70}")
        for o in orphans[:20]:
            print(f"  {o['id'][:8]}  {o['title']}  @ {o['company_name']}")
            print(f"           points to missing: {o['duplicate_of']}")

    # ── Dump full results to JSON ────────────────────────────
    out_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "_dedup_audit.json")
    with open(out_path, "w") as f:
        json.dump(
            {"high": by_risk["HIGH"], "medium": by_risk["MEDIUM"],
             "low_count": len(by_risk["LOW"]), "orphan_count": len(orphans),
             "orphan_ids": [o["id"] for o in orphans]},
            f, indent=2, default=str
        )
    print(f"\nFull results written to {out_path}")


def _print_pair(r):
    flags_str = ", ".join(r["flags"]) if r["flags"] else "none"
    print(f"\n  [{r['risk']}] sim={r['norm_similarity']:.3f} raw={r['raw_similarity']:.3f}  flags: {flags_str}")
    print(f"  DUPE:    {r['dupe_title']}")
    print(f"  PRIMARY: {r['primary_title']}")
    print(f"  Company: {r['dupe_company']}  ->  {r['primary_company']}")
    print(f"  Location: {r['dupe_location']}  ->  {r['primary_location']}")
    if r["dupe_applied"]:
        print(f"  ** DUPE WAS APPLIED **")
    print(f"  IDs: {r['dupe_id'][:8]}..  ->  {r['primary_id'][:8]}..")


if __name__ == "__main__":
    main()
