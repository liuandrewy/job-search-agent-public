"""Fuzzy dedup analysis script.

Queries all visible, non-duplicate jobs from Supabase, then runs fuzzy
matching on (title, company_name) pairs at several tolerance thresholds.
Reports candidate duplicate sets for human review.
"""

import json
import os
import re
import sys
from collections import defaultdict
from difflib import SequenceMatcher
from itertools import combinations
from typing import Dict, List, Tuple

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
from supabase import create_client

load_dotenv()

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_SERVICE_KEY"]


def normalize_company(name: str) -> str:
    """Normalize company name for comparison."""
    if not name:
        return ""
    t = name.strip().lower()
    t = t.replace("&", " and ")
    # Strip common suffixes
    t = re.sub(r"\b(inc\.?|llc|ltd\.?|corp\.?|corporation|co\.?|company|technologies|technology|labs|software|holdings|group)\b", "", t)
    t = re.sub(r"[^a-z0-9 ]", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def normalize_title(title: str) -> str:
    """Normalize job title for comparison."""
    if not title:
        return ""
    t = title.strip().lower()
    replacements = [
        ("senior vice president", "senior vice president"),
        ("executive vice president", "executive vice president"),
        ("svp ", "senior vice president "),
        ("evp ", "executive vice president "),
        ("vp ", "vice president "),
        ("v.p.", "vice president"),
        ("sr.", "senior"),
        ("sr ", "senior "),
        ("jr.", "junior"),
        ("jr ", "junior "),
        ("mgr.", "manager"),
        ("mgr ", "manager "),
        ("mgr,", "manager,"),
        ("mgmt", "management"),
        ("dir.", "director"),
        ("dir ", "director "),
        ("assoc.", "associate"),
        ("assoc ", "associate "),
        ("coord.", "coordinator"),
        ("coord ", "coordinator "),
        ("eng.", "engineer"),
        ("eng ", "engineer "),
        ("ops", "operations"),
        ("dev ", "development "),
        ("admin ", "administration "),
        ("&", "and"),
        (" - ", " "),
        ("/", " "),
        (",", " "),
        (".", " "),
    ]
    for old, new in replacements:
        t = t.replace(old, new)
    t = re.sub(r"[^\w\s]", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def fetch_all_visible_jobs(client) -> List[Dict]:
    """Fetch all visible, non-duplicate jobs."""
    all_jobs = []
    page_size = 1000
    offset = 0
    while True:
        result = (
            client.table("jobs")
            .select("id, title, company_name, canonical_url, source, location_bucket, resume_fit_score, is_hidden, first_seen_at")
            .is_("duplicate_of", "null")
            .eq("is_hidden", False)
            .range(offset, offset + page_size - 1)
            .execute()
        )
        all_jobs.extend(result.data)
        if len(result.data) < page_size:
            break
        offset += page_size
    return all_jobs


def compute_similarity(a: str, b: str) -> float:
    """Compute SequenceMatcher ratio between two strings."""
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def group_by_company(jobs: List[Dict]) -> Dict[str, List[Dict]]:
    """Group jobs by normalized company name."""
    groups = defaultdict(list)
    for job in jobs:
        key = normalize_company(job.get("company_name", ""))
        if key:
            groups[key].append(job)
    return groups


def find_fuzzy_duplicates(jobs: List[Dict], title_threshold: float) -> List[Dict]:
    """Find fuzzy duplicate pairs within a list of same-company jobs.

    Returns list of match dicts with both jobs and similarity score.
    """
    matches = []
    for i, j in combinations(range(len(jobs)), 2):
        a = jobs[i]
        b = jobs[j]
        t_a = normalize_title(a.get("title", ""))
        t_b = normalize_title(b.get("title", ""))
        sim = compute_similarity(t_a, t_b)
        if sim >= title_threshold:
            matches.append({
                "job_a_id": a["id"],
                "job_a_title": a["title"],
                "job_a_source": a.get("source", ""),
                "job_a_url": a.get("canonical_url", ""),
                "job_a_score": a.get("resume_fit_score"),
                "job_a_location": a.get("location_bucket", ""),
                "job_b_id": b["id"],
                "job_b_title": b["title"],
                "job_b_source": b.get("source", ""),
                "job_b_url": b.get("canonical_url", ""),
                "job_b_score": b.get("resume_fit_score"),
                "job_b_location": b.get("location_bucket", ""),
                "company": a.get("company_name", ""),
                "title_similarity": round(sim, 4),
                "normalized_a": t_a,
                "normalized_b": t_b,
                "same_source": a.get("source", "") == b.get("source", ""),
                "cross_source": a.get("source", "") != b.get("source", ""),
            })
    return matches


def classify_match(match: Dict) -> str:
    """Classify a match as TRUE_DUPE, LIKELY_DUPE, or DIFFERENT_ROLE."""
    sim = match["title_similarity"]
    na = match["normalized_a"]
    nb = match["normalized_b"]

    # Exact normalized title = definitely same role
    if na == nb:
        return "TRUE_DUPE"

    # Very high similarity (>= 0.95) = almost certainly same
    if sim >= 0.95:
        return "TRUE_DUPE"

    # Check if the difference is just level/seniority
    # e.g. "Senior Manager" vs "Manager" — these are DIFFERENT roles
    seniority_words = {"senior", "junior", "lead", "principal", "staff", "associate", "intern"}
    words_a = set(na.split())
    words_b = set(nb.split())
    diff = words_a.symmetric_difference(words_b)

    if diff and diff.issubset(seniority_words):
        return "DIFFERENT_ROLE"

    # Check for number differences (e.g. "Strategy Manager II" vs "Strategy Manager III")
    nums_a = set(re.findall(r"\b(?:i{1,3}|iv|v|vi{0,3}|\d+)\b", na))
    nums_b = set(re.findall(r"\b(?:i{1,3}|iv|v|vi{0,3}|\d+)\b", nb))
    if nums_a != nums_b and sim < 0.95:
        return "DIFFERENT_ROLE"

    if sim >= 0.85:
        return "LIKELY_DUPE"

    return "BORDERLINE"


def main():
    print("=" * 80)
    print("FUZZY DEDUP ANALYSIS")
    print("=" * 80)

    client = create_client(SUPABASE_URL, SUPABASE_KEY)

    print("\nFetching all visible, non-duplicate jobs...")
    jobs = fetch_all_visible_jobs(client)
    print(f"  Total visible jobs: {len(jobs)}")

    company_groups = group_by_company(jobs)
    multi_job_companies = {k: v for k, v in company_groups.items() if len(v) > 1}
    print(f"  Companies with >1 job: {len(multi_job_companies)}")
    print(f"  Total jobs in multi-job companies: {sum(len(v) for v in multi_job_companies.values())}")

    # Test multiple thresholds
    thresholds = [0.80, 0.85, 0.90, 0.92, 0.95, 1.0]

    for threshold in thresholds:
        print(f"\n{'='*80}")
        print(f"THRESHOLD: {threshold:.0%} title similarity")
        print(f"{'='*80}")

        all_matches = []
        for company_key, company_jobs in multi_job_companies.items():
            matches = find_fuzzy_duplicates(company_jobs, threshold)
            all_matches.extend(matches)

        if not all_matches:
            print("  No matches found at this threshold.")
            continue

        # Classify matches
        for m in all_matches:
            m["classification"] = classify_match(m)

        # Stats
        cross_source = [m for m in all_matches if m["cross_source"]]
        same_source = [m for m in all_matches if m["same_source"]]

        true_dupes = [m for m in all_matches if m["classification"] == "TRUE_DUPE"]
        likely_dupes = [m for m in all_matches if m["classification"] == "LIKELY_DUPE"]
        different = [m for m in all_matches if m["classification"] == "DIFFERENT_ROLE"]
        borderline = [m for m in all_matches if m["classification"] == "BORDERLINE"]

        print(f"\n  Total pairs found: {len(all_matches)}")
        print(f"    Cross-source: {len(cross_source)}")
        print(f"    Same-source:  {len(same_source)}")
        print(f"\n  Classification:")
        print(f"    TRUE_DUPE:      {len(true_dupes)}")
        print(f"    LIKELY_DUPE:    {len(likely_dupes)}")
        print(f"    DIFFERENT_ROLE: {len(different)}")
        print(f"    BORDERLINE:     {len(borderline)}")

        # Show cross-source duplicates (the ones we care about most)
        if cross_source and threshold >= 0.85:
            print(f"\n  --- Cross-source matches (most interesting) ---")
            # Sort by similarity desc
            cross_source.sort(key=lambda x: x["title_similarity"], reverse=True)
            for m in cross_source[:30]:  # Show top 30
                tag = m["classification"]
                print(f"\n  [{tag}] {m['title_similarity']:.0%} | {m['company']}")
                print(f"    A: {m['job_a_title']}")
                print(f"       src={m['job_a_source']} loc={m['job_a_location']} score={m['job_a_score']}")
                print(f"    B: {m['job_b_title']}")
                print(f"       src={m['job_b_source']} loc={m['job_b_location']} score={m['job_b_score']}")
            if len(cross_source) > 30:
                print(f"\n  ... and {len(cross_source) - 30} more cross-source matches")

        # Show same-source matches at exact threshold only
        if same_source and threshold == 0.92:
            print(f"\n  --- Same-source matches (possible re-posts / level variants) ---")
            same_source.sort(key=lambda x: x["title_similarity"], reverse=True)
            for m in same_source[:20]:
                tag = m["classification"]
                print(f"\n  [{tag}] {m['title_similarity']:.0%} | {m['company']}")
                print(f"    A: {m['job_a_title']} (score={m['job_a_score']})")
                print(f"    B: {m['job_b_title']} (score={m['job_b_score']})")
            if len(same_source) > 20:
                print(f"\n  ... and {len(same_source) - 20} more same-source matches")

    # Save full results at the recommended threshold for deeper review
    print(f"\n{'='*80}")
    print("SAVING DETAILED RESULTS")
    print(f"{'='*80}")

    recommended_threshold = 0.85
    all_matches = []
    for company_key, company_jobs in multi_job_companies.items():
        matches = find_fuzzy_duplicates(company_jobs, recommended_threshold)
        all_matches.extend(matches)

    for m in all_matches:
        m["classification"] = classify_match(m)

    output_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "_fuzzy_dedup_results.json")
    with open(output_path, "w") as f:
        json.dump(all_matches, f, indent=2, default=str)
    print(f"  Saved {len(all_matches)} matches (>={recommended_threshold:.0%}) to _fuzzy_dedup_results.json")

    # Summary recommendation
    print(f"\n{'='*80}")
    print("RECOMMENDATION")
    print(f"{'='*80}")

    # Re-run at 0.92 for the final recommendation
    rec_matches = []
    for company_key, company_jobs in multi_job_companies.items():
        matches = find_fuzzy_duplicates(company_jobs, 0.92)
        rec_matches.extend(matches)
    for m in rec_matches:
        m["classification"] = classify_match(m)

    true_at_92 = len([m for m in rec_matches if m["classification"] == "TRUE_DUPE"])
    likely_at_92 = len([m for m in rec_matches if m["classification"] == "LIKELY_DUPE"])
    diff_at_92 = len([m for m in rec_matches if m["classification"] == "DIFFERENT_ROLE"])

    print(f"\n  At 92% threshold: {len(rec_matches)} pairs")
    print(f"    {true_at_92} true dupes + {likely_at_92} likely dupes = {true_at_92 + likely_at_92} actionable")
    print(f"    {diff_at_92} false positives (different seniority/level)")
    print(f"\n  The existing system uses 0.92 in identity_phase_a.py for MERGE_MEDIUM")
    print(f"  and 0.84 for REVIEW_REQUIRED. Based on this analysis:")
    if diff_at_92 > 0:
        print(f"  - 0.92 has {diff_at_92} false positives from seniority/level differences")
        print(f"  - Consider adding seniority-aware filtering before merge")
    if true_at_92 + likely_at_92 > 0:
        print(f"  - {true_at_92 + likely_at_92} genuine duplicates can be merged")


if __name__ == "__main__":
    main()
