"""Fuzzy cross-source dedup merge script (Phase 1).

Finds and merges fuzzy duplicate jobs across the entire visible job set.
Uses normalized title similarity >= threshold with seniority/level guards.

Usage:
    py scripts/fuzzy_dedup_merge.py --dry-run
    py scripts/fuzzy_dedup_merge.py --dry-run --threshold 0.95
    py scripts/fuzzy_dedup_merge.py --execute
    py scripts/fuzzy_dedup_merge.py --execute --output _fuzzy_merge_log.json
"""

import argparse
import json
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
from supabase import create_client

from src.processing.fuzzy_dedup_utils import (
    build_merge_groups,
    normalize_company_for_dedup,
    normalize_title_for_dedup,
    compute_title_similarity,
)

load_dotenv()

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_SERVICE_KEY"]
SUPABASE_ACCESS_TOKEN = os.environ.get("SUPABASE_ACCESS_TOKEN", "")

# Fields to fetch for primary election + carry-forward analysis
JOB_SELECT_FIELDS = (
    "id, title, company_name, canonical_url, source, location_bucket, "
    "resume_fit_score, is_hidden, is_applied, application_id, "
    "first_seen_at, duplicate_of, description_full, enriched_at, "
    "resume_scored_at, triage_verdict, jd_requirements, "
    "salary_min, salary_max, salary_text"
)


def fetch_all_visible_jobs(client) -> List[Dict]:
    """Fetch all visible, non-duplicate jobs."""
    all_jobs = []
    page_size = 1000
    offset = 0
    while True:
        result = (
            client.table("jobs")
            .select(JOB_SELECT_FIELDS)
            .is_("duplicate_of", "null")
            .eq("is_hidden", False)
            .range(offset, offset + page_size - 1)
            .execute()
        )
        all_jobs.extend(result.data)
        if len(result.data) < page_size:
            break
        offset += page_size

    # Also fetch hidden but non-duplicate jobs (they might be in merge groups)
    offset = 0
    while True:
        result = (
            client.table("jobs")
            .select(JOB_SELECT_FIELDS)
            .is_("duplicate_of", "null")
            .eq("is_hidden", True)
            .range(offset, offset + page_size - 1)
            .execute()
        )
        all_jobs.extend(result.data)
        if len(result.data) < page_size:
            break
        offset += page_size

    # Deduplicate by ID (in case of pagination overlap)
    seen_ids = set()
    unique_jobs = []
    for job in all_jobs:
        if job["id"] not in seen_ids:
            seen_ids.add(job["id"])
            unique_jobs.append(job)

    return unique_jobs


def elect_primary(members: List[Dict]) -> Dict:
    """Pick the best representative from a duplicate group.

    Priority (descending):
    1. Applied or tracked jobs (never mark these as dupes)
    2. Has resume_fit_score (scored > unscored)
    3. Higher resume_fit_score
    4. Preferred location_bucket (austin > sf_ny > seattle/remote > other)
    5. Not hidden
    6. Has description_full
    7. Earlier first_seen_at (established listing)
    """
    loc_pref = {"austin": 3, "sf_ny": 2, "seattle": 1, "remote": 1}

    def sort_key(job):
        seen = job.get("first_seen_at") or ""
        try:
            seen_ts = -datetime.fromisoformat(seen).timestamp()
        except (ValueError, TypeError):
            seen_ts = 0
        return (
            1 if (job.get("is_applied") or job.get("application_id")) else 0,
            1 if job.get("resume_fit_score") is not None else 0,
            job.get("resume_fit_score") or 0,
            loc_pref.get(job.get("location_bucket") or "", 0),
            0 if job.get("is_hidden") else 1,
            1 if job.get("description_full") else 0,
            seen_ts,
        )

    members.sort(key=sort_key, reverse=True)
    return members[0]


def analyze_carry_forward(primary: Dict, donors: List[Dict]) -> Dict[str, Any]:
    """Analyze what fields would be carried forward from donors to primary."""
    gains = {}
    for donor in donors:
        # Score
        if not primary.get("resume_fit_score") and donor.get("resume_fit_score"):
            if "resume_fit_score" not in gains or donor["resume_fit_score"] > gains["resume_fit_score"]:
                gains["resume_fit_score"] = donor["resume_fit_score"]
        elif (primary.get("resume_fit_score") or 0) < (donor.get("resume_fit_score") or 0):
            # Donor has higher score — will be carried via GREATEST
            gains["resume_fit_score_upgrade"] = donor["resume_fit_score"]

        # Description
        if not primary.get("description_full") and donor.get("description_full"):
            gains["description_full"] = True

        # Enrichment
        if not primary.get("enriched_at") and donor.get("enriched_at"):
            gains["enriched_at"] = True

        # Triage
        if not primary.get("triage_verdict") and donor.get("triage_verdict"):
            gains["triage_verdict"] = donor["triage_verdict"]

        # JD requirements
        if not primary.get("jd_requirements") and donor.get("jd_requirements"):
            gains["jd_requirements"] = True

        # Salary
        if not primary.get("salary_text") and donor.get("salary_text"):
            gains["salary_text"] = donor["salary_text"]

        # Application
        if not primary.get("is_applied") and donor.get("is_applied"):
            gains["is_applied"] = True
        if not primary.get("application_id") and donor.get("application_id"):
            gains["application_id"] = True

    return gains


def build_merge_plan(
    jobs: List[Dict],
    threshold: float,
) -> List[Dict[str, Any]]:
    """Build the full merge plan: group jobs by company, find fuzzy groups, elect primaries."""
    # Group by normalized company
    company_groups: Dict[str, List[Dict]] = defaultdict(list)
    for job in jobs:
        key = normalize_company_for_dedup(job.get("company_name", ""))
        if key:
            company_groups[key].append(job)

    plan = []
    for company_key, company_jobs in company_groups.items():
        if len(company_jobs) < 2:
            continue

        groups = build_merge_groups(company_jobs, threshold=threshold)
        for group in groups:
            primary = elect_primary(list(group))
            donors = [j for j in group if j["id"] != primary["id"]]
            gains = analyze_carry_forward(primary, donors)

            # Compute similarities for display
            prim_norm = normalize_title_for_dedup(primary.get("title", ""))
            donor_details = []
            for d in donors:
                d_norm = normalize_title_for_dedup(d.get("title", ""))
                sim = compute_title_similarity(prim_norm, d_norm)
                donor_details.append({
                    "id": d["id"],
                    "title": d["title"],
                    "source": d.get("source", ""),
                    "score": d.get("resume_fit_score"),
                    "location": d.get("location_bucket", ""),
                    "is_hidden": d.get("is_hidden", False),
                    "is_applied": d.get("is_applied", False) or bool(d.get("application_id")),
                    "has_description": bool(d.get("description_full")),
                    "similarity": round(sim, 4),
                })

            # Hidden logic: primary is hidden if ANY member was hidden (preserve user intent)
            any_hidden = any(j.get("is_hidden", False) for j in group)
            any_applied = any(j.get("is_applied", False) or j.get("application_id") for j in group)

            cross_source = len(set(j.get("source", "") for j in group)) > 1

            plan.append({
                "company": primary.get("company_name", ""),
                "company_key": company_key,
                "primary": {
                    "id": primary["id"],
                    "title": primary["title"],
                    "source": primary.get("source", ""),
                    "score": primary.get("resume_fit_score"),
                    "location": primary.get("location_bucket", ""),
                    "is_hidden": primary.get("is_hidden", False),
                    "is_applied": primary.get("is_applied", False) or bool(primary.get("application_id")),
                    "has_description": bool(primary.get("description_full")),
                },
                "donors": donor_details,
                "gains": gains,
                "any_hidden": any_hidden,
                "any_applied": any_applied,
                "cross_source": cross_source,
                "group_size": len(group),
            })

    # Filter out groups where all "donors" had the same ID as primary (no-ops)
    plan = [g for g in plan if len(g["donors"]) > 0]

    # Sort by company name for readability
    plan.sort(key=lambda x: x["company"].lower())
    return plan


def generate_merge_sql(plan: List[Dict]) -> str:
    """Generate the SQL merge script from the plan.

    Follows the pattern from migration 034 (Greenhouse alias merge):
    1. Create temp table of (primary_id, donor_id) pairs
    2. Carry forward fields from best donor to primary (COALESCE)
    3. Re-point all FK tables
    4. Mark donors as duplicate_of + hidden
    """
    # Collect all (primary_id, donor_id) pairs
    pairs = []
    for group in plan:
        primary_id = group["primary"]["id"]
        for donor in group["donors"]:
            pairs.append((primary_id, donor["id"]))

    if not pairs:
        return "-- No merge pairs found.\n"

    # Build VALUES list
    values_list = ",\n    ".join(
        f"('{p}'::uuid, '{d}'::uuid)" for p, d in pairs
    )

    sql = f"""-- Fuzzy Cross-Source Dedup Merge
-- Generated: {datetime.now(timezone.utc).isoformat()}
-- Pairs: {len(pairs)}
-- Groups: {len(plan)}

BEGIN;

CREATE TEMP TABLE tmp_fuzzy_counts (
  name text PRIMARY KEY,
  value bigint NOT NULL
) ON COMMIT DROP;

-- Load merge map
CREATE TEMP TABLE tmp_fuzzy_map (
  primary_id uuid NOT NULL,
  donor_id uuid NOT NULL
) ON COMMIT DROP;

INSERT INTO tmp_fuzzy_map (primary_id, donor_id) VALUES
    {values_list};

INSERT INTO tmp_fuzzy_counts(name, value)
SELECT 'merge_pairs', count(*) FROM tmp_fuzzy_map;

-- Pick best donor per primary for field carry-forward
CREATE TEMP TABLE tmp_fuzzy_best_donor ON COMMIT DROP AS
SELECT primary_id, donor_id
FROM (
  SELECT
    m.primary_id,
    m.donor_id,
    row_number() OVER (
      PARTITION BY m.primary_id
      ORDER BY
        CASE WHEN d.resume_fit_score IS NOT NULL THEN 1 ELSE 0 END DESC,
        COALESCE(d.resume_fit_score, 0) DESC,
        CASE WHEN COALESCE(d.is_applied, false) OR d.application_id IS NOT NULL THEN 1 ELSE 0 END DESC,
        CASE WHEN d.description_full IS NOT NULL THEN 1 ELSE 0 END DESC,
        d.first_seen_at ASC NULLS LAST,
        d.id ASC
    ) AS rn
  FROM tmp_fuzzy_map m
  JOIN public.jobs d
    ON d.id = m.donor_id
) ranked
WHERE rn = 1;

-- Carry forward fields from best donor to primary (COALESCE — primary wins)
WITH updated AS (
  UPDATE public.jobs p
  SET
    company_id = COALESCE(p.company_id, d.company_id),
    location = COALESCE(p.location, d.location),
    description_snippet = COALESCE(p.description_snippet, d.description_snippet),
    posted_at = COALESCE(p.posted_at, d.posted_at),
    external_id = COALESCE(p.external_id, d.external_id),
    department = COALESCE(p.department, d.department),
    employment_type = COALESCE(p.employment_type, d.employment_type),
    is_remote = COALESCE(p.is_remote, d.is_remote, false),
    salary_min = COALESCE(p.salary_min, d.salary_min),
    salary_max = COALESCE(p.salary_max, d.salary_max),
    salary_currency = COALESCE(p.salary_currency, d.salary_currency),
    salary_text = COALESCE(p.salary_text, d.salary_text),
    team = COALESCE(p.team, d.team),
    description_html = COALESCE(p.description_html, d.description_html),
    role_tier = COALESCE(p.role_tier, d.role_tier),
    description_full = COALESCE(p.description_full, d.description_full),
    enriched_at = COALESCE(p.enriched_at, d.enriched_at),
    notes = COALESCE(p.notes, d.notes),
    first_seen_at = COALESCE(LEAST(p.first_seen_at, d.first_seen_at), p.first_seen_at, d.first_seen_at),
    last_seen_at = COALESCE(GREATEST(p.last_seen_at, d.last_seen_at), p.last_seen_at, d.last_seen_at),
    location_normalized = COALESCE(p.location_normalized, d.location_normalized),
    location_bucket = COALESCE(p.location_bucket, d.location_bucket),
    search_track = COALESCE(p.search_track, d.search_track),
    role_category = COALESCE(p.role_category, d.role_category),
    locations_list = COALESCE(p.locations_list, d.locations_list),
    passes_title_filter = COALESCE(p.passes_title_filter, d.passes_title_filter),
    enrichment_failure_reason = COALESCE(p.enrichment_failure_reason, d.enrichment_failure_reason),
    jd_requirements = COALESCE(p.jd_requirements, d.jd_requirements),
    triage_verdict = COALESCE(p.triage_verdict, d.triage_verdict),
    triage_fail_reason = COALESCE(p.triage_fail_reason, d.triage_fail_reason),
    triage_run_at = COALESCE(p.triage_run_at, d.triage_run_at),
    -- COALESCE: primary's score wins; donor fills only if primary is NULL
    -- (election already picks highest-scored job as primary, except when applied takes priority)
    resume_fit_score = COALESCE(p.resume_fit_score, d.resume_fit_score),
    resume_fit_reasoning = COALESCE(p.resume_fit_reasoning, d.resume_fit_reasoning),
    resume_skills_gap = COALESCE(p.resume_skills_gap, d.resume_skills_gap),
    resume_scored_at = COALESCE(p.resume_scored_at, d.resume_scored_at),
    resume_role_fit = COALESCE(p.resume_role_fit, d.resume_role_fit),
    resume_seniority_fit = COALESCE(p.resume_seniority_fit, d.resume_seniority_fit),
    resume_industry_fit = COALESCE(p.resume_industry_fit, d.resume_industry_fit),
    resume_skills_fit = COALESCE(p.resume_skills_fit, d.resume_skills_fit),
    resume_description_quality = COALESCE(p.resume_description_quality, d.resume_description_quality),
    resume_seniority_match = COALESCE(p.resume_seniority_match, d.resume_seniority_match),
    resume_salary_available = COALESCE(p.resume_salary_available, d.resume_salary_available),
    resume_scored_by = COALESCE(p.resume_scored_by, d.resume_scored_by),
    resume_likelihood_score = COALESCE(p.resume_likelihood_score, d.resume_likelihood_score),
    resume_energy_fit = COALESCE(p.resume_energy_fit, d.resume_energy_fit),
    resume_autonomy_fit = COALESCE(p.resume_autonomy_fit, d.resume_autonomy_fit),
    resume_sustainability_fit = COALESCE(p.resume_sustainability_fit, d.resume_sustainability_fit),
    -- OR logic: applied if ANY member is applied
    is_applied = COALESCE(p.is_applied, false) OR COALESCE(d.is_applied, false),
    application_id = COALESCE(p.application_id, d.application_id),
    flagged_for_rescore = COALESCE(p.flagged_for_rescore, false) OR COALESCE(d.flagged_for_rescore, false),
    -- OR logic: hidden if ANY member was hidden (preserve user intent)
    is_hidden = COALESCE(p.is_hidden, false) OR COALESCE(d.is_hidden, false),
    updated_at = now()
  FROM tmp_fuzzy_best_donor b
  JOIN public.jobs d
    ON d.id = b.donor_id
  WHERE p.id = b.primary_id
  RETURNING 1
)
INSERT INTO tmp_fuzzy_counts(name, value)
SELECT 'primaries_enriched', count(*) FROM updated;

-- Re-point dependent foreign keys (same pattern as migration 034)

-- requirement_matches: delete conflicts then re-point
WITH deleted AS (
  DELETE FROM public.requirement_matches rm
  USING tmp_fuzzy_map m, public.requirement_matches existing
  WHERE rm.job_id = m.donor_id
    AND existing.job_id = m.primary_id
    AND existing.model = rm.model
  RETURNING 1
)
INSERT INTO tmp_fuzzy_counts(name, value)
SELECT 'requirement_matches_deleted_conflicts', count(*) FROM deleted;

WITH updated AS (
  UPDATE public.requirement_matches rm
  SET job_id = m.primary_id
  FROM tmp_fuzzy_map m
  WHERE rm.job_id = m.donor_id
  RETURNING 1
)
INSERT INTO tmp_fuzzy_counts(name, value)
SELECT 'requirement_matches_repointed', count(*) FROM updated;

-- job_requirements
WITH deleted AS (
  DELETE FROM public.job_requirements jr
  USING tmp_fuzzy_map m, public.job_requirements existing
  WHERE jr.job_id = m.donor_id
    AND existing.job_id = m.primary_id
    AND existing.requirement_id = jr.requirement_id
  RETURNING 1
)
INSERT INTO tmp_fuzzy_counts(name, value)
SELECT 'job_requirements_deleted_conflicts', count(*) FROM deleted;

WITH updated AS (
  UPDATE public.job_requirements jr
  SET job_id = m.primary_id
  FROM tmp_fuzzy_map m
  WHERE jr.job_id = m.donor_id
  RETURNING 1
)
INSERT INTO tmp_fuzzy_counts(name, value)
SELECT 'job_requirements_repointed', count(*) FROM updated;

-- job_sources
WITH deleted AS (
  DELETE FROM public.job_sources js
  USING tmp_fuzzy_map m, public.job_sources existing
  WHERE js.job_id = m.donor_id
    AND existing.raw_job_id = js.raw_job_id
    AND existing.job_id = m.primary_id
  RETURNING 1
)
INSERT INTO tmp_fuzzy_counts(name, value)
SELECT 'job_sources_deleted_conflicts', count(*) FROM deleted;

WITH updated AS (
  UPDATE public.job_sources js
  SET job_id = m.primary_id
  FROM tmp_fuzzy_map m
  WHERE js.job_id = m.donor_id
  RETURNING 1
)
INSERT INTO tmp_fuzzy_counts(name, value)
SELECT 'job_sources_repointed', count(*) FROM updated;

-- applications
WITH updated AS (
  UPDATE public.applications a
  SET job_id = m.primary_id
  FROM tmp_fuzzy_map m
  WHERE a.job_id = m.donor_id
  RETURNING 1
)
INSERT INTO tmp_fuzzy_counts(name, value)
SELECT 'applications_repointed', count(*) FROM updated;

-- apply_queue
WITH updated AS (
  UPDATE public.apply_queue aq
  SET job_id = m.primary_id
  FROM tmp_fuzzy_map m
  WHERE aq.job_id = m.donor_id
  RETURNING 1
)
INSERT INTO tmp_fuzzy_counts(name, value)
SELECT 'apply_queue_repointed', count(*) FROM updated;

-- dedupe_decisions
WITH updated AS (
  UPDATE public.dedupe_decisions dd
  SET matched_job_id = m.primary_id
  FROM tmp_fuzzy_map m
  WHERE dd.matched_job_id = m.donor_id
  RETURNING 1
)
INSERT INTO tmp_fuzzy_counts(name, value)
SELECT 'dedupe_decisions_repointed', count(*) FROM updated;

-- job_feedback
WITH updated AS (
  UPDATE public.job_feedback jf
  SET job_id = m.primary_id
  FROM tmp_fuzzy_map m
  WHERE jf.job_id = m.donor_id
  RETURNING 1
)
INSERT INTO tmp_fuzzy_counts(name, value)
SELECT 'job_feedback_repointed', count(*) FROM updated;

-- job_variants
WITH updated AS (
  UPDATE public.job_variants jv
  SET job_id = m.primary_id
  FROM tmp_fuzzy_map m
  WHERE jv.job_id = m.donor_id
  RETURNING 1
)
INSERT INTO tmp_fuzzy_counts(name, value)
SELECT 'job_variants_repointed', count(*) FROM updated;

-- judge_reviews: delete conflicts then re-point
WITH deleted AS (
  DELETE FROM public.judge_reviews jr
  USING tmp_fuzzy_map m, public.judge_reviews existing
  WHERE jr.job_id = m.donor_id
    AND existing.job_id = m.primary_id
    AND existing.model = jr.model
  RETURNING 1
)
INSERT INTO tmp_fuzzy_counts(name, value)
SELECT 'judge_reviews_deleted_conflicts', count(*) FROM deleted;

WITH updated AS (
  UPDATE public.judge_reviews jr
  SET job_id = m.primary_id
  FROM tmp_fuzzy_map m
  WHERE jr.job_id = m.donor_id
  RETURNING 1
)
INSERT INTO tmp_fuzzy_counts(name, value)
SELECT 'judge_reviews_repointed', count(*) FROM updated;

-- Re-point jobs.duplicate_of pointers (other jobs pointing at a donor)
WITH updated AS (
  UPDATE public.jobs j
  SET duplicate_of = m.primary_id,
      updated_at = now()
  FROM tmp_fuzzy_map m
  WHERE j.duplicate_of = m.donor_id
    AND j.duplicate_of IS DISTINCT FROM m.primary_id
  RETURNING 1
)
INSERT INTO tmp_fuzzy_counts(name, value)
SELECT 'jobs_duplicate_pointer_repointed', count(*) FROM updated;

-- Clear duplicate_of on primaries (in case they were previously donors)
WITH updated AS (
  UPDATE public.jobs p
  SET duplicate_of = NULL,
      updated_at = now()
  FROM (SELECT DISTINCT primary_id FROM tmp_fuzzy_map) m
  WHERE p.id = m.primary_id
    AND p.duplicate_of IS NOT NULL
  RETURNING 1
)
INSERT INTO tmp_fuzzy_counts(name, value)
SELECT 'primaries_cleared_duplicate_of', count(*) FROM updated;

-- Mark donors as duplicates (hidden + duplicate_of set)
WITH updated AS (
  UPDATE public.jobs d
  SET duplicate_of = m.primary_id,
      is_hidden = true,
      updated_at = now()
  FROM tmp_fuzzy_map m
  WHERE d.id = m.donor_id
    AND (
      d.duplicate_of IS DISTINCT FROM m.primary_id
      OR d.is_hidden IS DISTINCT FROM true
    )
  RETURNING 1
)
INSERT INTO tmp_fuzzy_counts(name, value)
SELECT 'donors_marked_hidden_duplicate', count(*) FROM updated;

-- Note: is_hidden is handled atomically in the carry-forward step above
-- using OR logic: primary is hidden if ANY member was hidden (preserve user intent).
-- This runs BEFORE donor rows are mutated, so it reads original donor state.

-- Report
SELECT name, value
FROM tmp_fuzzy_counts
ORDER BY name;

COMMIT;
"""
    return sql


def print_dry_run(plan: List[Dict]) -> None:
    """Print human-readable dry run report."""
    total_donors = sum(len(g["donors"]) for g in plan)
    cross_source = sum(1 for g in plan if g["cross_source"])
    same_source = len(plan) - cross_source

    print("=" * 80)
    print("FUZZY DEDUP MERGE — DRY RUN")
    print("=" * 80)
    print(f"\nGroups: {len(plan)}")
    print(f"Donors to merge: {total_donors}")
    print(f"Cross-source groups: {cross_source}")
    print(f"Same-source groups: {same_source}")

    # Count carry-forward gains
    gains_count = defaultdict(int)
    for g in plan:
        for key in g["gains"]:
            gains_count[key] += 1
    if gains_count:
        print(f"\nFields carried forward to primaries:")
        for key, count in sorted(gains_count.items()):
            print(f"  {key}: {count}")

    # Show all groups
    print(f"\n{'='*80}")
    print("MERGE GROUPS")
    print(f"{'='*80}")

    for i, g in enumerate(plan, 1):
        p = g["primary"]
        print(f"\nGroup {i}: {g['company']} — \"{p['title']}\"")
        sources = {p["source"]} | {d["source"] for d in g["donors"]}
        tag = "CROSS-SOURCE" if g["cross_source"] else "SAME-SOURCE"
        print(f"  [{tag}] sources: {', '.join(sorted(sources))}")
        print(f"  PRIMARY: id={p['id'][:8]}.. src={p['source']} score={p['score']} loc={p['location']}"
              f" desc={'Y' if p['has_description'] else 'N'}"
              f" applied={'Y' if p['is_applied'] else 'N'}"
              f" hidden={'Y' if p['is_hidden'] else 'N'}")
        for d in g["donors"]:
            print(f"  DONOR:   id={d['id'][:8]}.. src={d['source']} score={d['score']} loc={d['location']}"
                  f" desc={'Y' if d['has_description'] else 'N'}"
                  f" applied={'Y' if d['is_applied'] else 'N'}"
                  f" hidden={'Y' if d['is_hidden'] else 'N'}"
                  f" sim={d['similarity']:.0%}")
        if g["gains"]:
            gains_str = ", ".join(f"{k}={v}" for k, v in g["gains"].items())
            print(f"  -> Gains: {gains_str}")

    # Summary
    print(f"\n{'='*80}")
    print("SUMMARY")
    print(f"{'='*80}")
    print(f"Groups: {len(plan)}")
    print(f"Donors to merge: {total_donors}")
    print(f"Cross-source: {cross_source}")
    print(f"Same-source: {same_source}")
    if gains_count:
        print(f"Gains: {dict(gains_count)}")


def execute_merge(plan: List[Dict]) -> None:
    """Execute the merge via Supabase Management API."""
    import requests

    if not SUPABASE_ACCESS_TOKEN:
        print("ERROR: SUPABASE_ACCESS_TOKEN not set in .env")
        sys.exit(1)

    sql = generate_merge_sql(plan)

    print(f"\nExecuting merge SQL ({len(sql)} chars, {sum(len(g['donors']) for g in plan)} pairs)...")

    # Use Supabase Management API
    url = "https://api.supabase.com/v1/projects/your-project-ref/database/query"
    headers = {
        "Authorization": f"Bearer {SUPABASE_ACCESS_TOKEN}",
        "Content-Type": "application/json",
    }

    resp = requests.post(url, headers=headers, json={"query": sql}, timeout=120)

    if resp.status_code != 200:
        print(f"ERROR: API returned {resp.status_code}")
        print(resp.text[:2000])
        sys.exit(1)

    result = resp.json()
    print("\nMerge results:")
    if isinstance(result, list):
        for row in result:
            if isinstance(row, dict):
                for k, v in row.items():
                    print(f"  {k}: {v}")
            else:
                print(f"  {row}")
    else:
        print(json.dumps(result, indent=2)[:3000])

    print("\nMerge complete!")


def main():
    parser = argparse.ArgumentParser(description="Fuzzy cross-source dedup merge")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="Show what would be merged")
    mode.add_argument("--execute", action="store_true", help="Execute the merge")
    mode.add_argument("--sql-only", action="store_true", help="Print SQL without executing")
    parser.add_argument("--threshold", type=float, default=0.95, help="Title similarity threshold (default: 0.95)")
    parser.add_argument("--output", type=str, help="Save plan to JSON file")
    args = parser.parse_args()

    client = create_client(SUPABASE_URL, SUPABASE_KEY)

    print(f"Fetching all visible jobs...")
    jobs = fetch_all_visible_jobs(client)
    print(f"  Fetched {len(jobs)} jobs (visible + hidden, non-duplicate)")

    print(f"Building merge plan at {args.threshold:.0%} threshold...")
    plan = build_merge_plan(jobs, threshold=args.threshold)
    total_donors = sum(len(g["donors"]) for g in plan)
    print(f"  Found {len(plan)} merge groups ({total_donors} donors)")

    if args.output:
        with open(args.output, "w") as f:
            json.dump(plan, f, indent=2, default=str)
        print(f"  Saved plan to {args.output}")

    if args.dry_run:
        print_dry_run(plan)
    elif args.sql_only:
        sql = generate_merge_sql(plan)
        print(sql)
    elif args.execute:
        if not plan:
            print("No merge groups found. Nothing to do.")
            return
        print_dry_run(plan)
        print(f"\n{'='*80}")
        print("EXECUTING MERGE")
        print(f"{'='*80}")
        execute_merge(plan)


if __name__ == "__main__":
    main()
