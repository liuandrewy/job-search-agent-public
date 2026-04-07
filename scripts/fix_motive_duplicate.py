"""
Fix Motive duplicate company records in Supabase.

CORRECT: f1f8826e-3492-4dca-a3e4-131e00bdfe15 (ats_token=gomotive, 45 jobs) — Motive (logistics)
WRONG:   f0ee070f-c5c9-4478-a8e1-2b64dd07d30f (ats_token=motive, 6 jobs)   — actually "We Are Motive" (creative agency)

The 6 jobs under the WRONG company are actually legitimate Motive (logistics) jobs from
builtin/wellfound that got mis-linked because the company name "Motive" fuzzy-matched the wrong record.

raw_jobs under company_token=motive are genuinely "We Are Motive" creative agency Greenhouse jobs
and do NOT need to be re-pointed.

This script:
1. Lists jobs linked to the WRONG company
2. Checks for duplicates under the CORRECT company
3. Re-points non-duplicate jobs to the correct company
4. Marks duplicate jobs with duplicate_of + is_hidden + re-points company_id
5. Checks job_sources for any raw_job linkages to fix
6. Checks applications table
7. Deactivates the wrong company record and renames it
"""
import os
import sys
import requests
from dotenv import load_dotenv
from difflib import SequenceMatcher

load_dotenv()

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_SERVICE_KEY"]

WRONG_COMPANY_ID = "f0ee070f-c5c9-4478-a8e1-2b64dd07d30f"
CORRECT_COMPANY_ID = "f1f8826e-3492-4dca-a3e4-131e00bdfe15"

HEADERS = {
    "apikey": SUPABASE_KEY,
    "Authorization": f"Bearer {SUPABASE_KEY}",
    "Content-Type": "application/json",
    "Prefer": "return=representation",
}


def api_get(table, params=None):
    """GET from Supabase REST API."""
    url = f"{SUPABASE_URL}/rest/v1/{table}"
    resp = requests.get(url, headers=HEADERS, params=params)
    resp.raise_for_status()
    return resp.json()


def api_patch(table, params, body):
    """PATCH (update) rows in Supabase REST API."""
    url = f"{SUPABASE_URL}/rest/v1/{table}"
    resp = requests.patch(url, headers=HEADERS, params=params, json=body)
    resp.raise_for_status()
    return resp.json()


def normalize_title(t):
    """Normalize title for comparison."""
    if not t:
        return ""
    return t.lower().strip().replace(",", "").replace("-", " ").replace("  ", " ")


def titles_match(t1, t2):
    """Check if two titles are fuzzy-equal (95% threshold)."""
    n1, n2 = normalize_title(t1), normalize_title(t2)
    if n1 == n2:
        return True
    return SequenceMatcher(None, n1, n2).ratio() >= 0.95


def main():
    dry_run = "--execute" not in sys.argv
    if dry_run:
        print("=" * 70)
        print("  DRY RUN -- pass --execute to apply changes")
        print("=" * 70)
    else:
        print("=" * 70)
        print("  EXECUTING -- changes will be applied!")
        print("=" * 70)
    print()

    changes_made = []

    # ==================================================================
    # Step 1: List jobs under WRONG company
    # ==================================================================
    print("STEP 1: Jobs linked to WRONG company (f0ee070f)")
    print("-" * 60)
    wrong_jobs = api_get("jobs", {
        "company_id": f"eq.{WRONG_COMPANY_ID}",
        "select": "id,title,company_name,source,canonical_url,is_hidden,duplicate_of,location",
    })
    print(f"  Found {len(wrong_jobs)} jobs:")
    for j in wrong_jobs:
        print(f"    - [{j['source']}] {j['title']}")
        print(f"      company_name={j['company_name']}, location={j.get('location')}")
        print(f"      id={j['id']}")
        print(f"      hidden={j['is_hidden']}, dup_of={j['duplicate_of']}")
    print()

    if not wrong_jobs:
        print("  No jobs found -- nothing to do!")
        return

    # ==================================================================
    # Step 2: Get all jobs under CORRECT company for dupe check
    # ==================================================================
    print("STEP 2: Checking for duplicates under CORRECT company (f1f8826e)")
    print("-" * 60)
    correct_jobs = api_get("jobs", {
        "company_id": f"eq.{CORRECT_COMPANY_ID}",
        "select": "id,title,canonical_url,source",
    })
    print(f"  CORRECT company has {len(correct_jobs)} jobs")
    print()

    # Match wrong jobs against correct jobs
    dupes = {}       # wrong_job_id -> correct_job_id
    no_dupes = []    # wrong_job_ids with no match

    for wj in wrong_jobs:
        found_dupe = None
        for cj in correct_jobs:
            # Check exact title match
            if titles_match(wj['title'], cj['title']):
                found_dupe = cj
                break
            # Check canonical URL match
            if wj.get('canonical_url') and cj.get('canonical_url'):
                if wj['canonical_url'] == cj['canonical_url']:
                    found_dupe = cj
                    break

        if found_dupe:
            dupes[wj['id']] = found_dupe['id']
            print(f"  DUPE FOUND: '{wj['title']}'")
            print(f"    matches -> '{found_dupe['title']}' ({found_dupe['id'][:8]}...)")
        else:
            no_dupes.append(wj['id'])
            print(f"  NO DUPE: '{wj['title']}' -- will re-point company_id only")

    print()
    print(f"  Summary: {len(dupes)} duplicates, {len(no_dupes)} unique")
    print()

    # ==================================================================
    # Step 3: Re-point non-duplicate jobs
    # ==================================================================
    print("STEP 3: Re-point unique jobs to correct company")
    print("-" * 60)
    for job_id in no_dupes:
        job = next(j for j in wrong_jobs if j['id'] == job_id)
        desc = f"Re-point '{job['title']}' ({job_id[:8]}) company_id -> {CORRECT_COMPANY_ID[:8]}..."
        print(f"  {desc}")
        if not dry_run:
            api_patch("jobs", {"id": f"eq.{job_id}"}, {
                "company_id": CORRECT_COMPANY_ID,
            })
        changes_made.append(desc)
    if not no_dupes:
        print("  (none)")
    print()

    # ==================================================================
    # Step 4: Mark duplicate jobs
    # ==================================================================
    print("STEP 4: Mark duplicate jobs (duplicate_of + is_hidden + re-point)")
    print("-" * 60)
    for wrong_id, correct_id in dupes.items():
        job = next(j for j in wrong_jobs if j['id'] == wrong_id)
        desc = f"Mark '{job['title']}' ({wrong_id[:8]}) as dupe of {correct_id[:8]}, hidden=true"
        print(f"  {desc}")
        if not dry_run:
            api_patch("jobs", {"id": f"eq.{wrong_id}"}, {
                "company_id": CORRECT_COMPANY_ID,
                "duplicate_of": correct_id,
                "is_hidden": True,
            })
        changes_made.append(desc)
    if not dupes:
        print("  (none)")
    print()

    # ==================================================================
    # Step 5: Check raw_jobs / job_sources
    # ==================================================================
    print("STEP 5: Check raw_jobs and job_sources")
    print("-" * 60)

    # raw_jobs uses company_token, not company_id
    # company_token=motive are genuine creative agency jobs -- leave them alone
    raw_motive = api_get("raw_jobs", {
        "company_token": "eq.motive",
        "select": "id,title,source",
    })
    print(f"  raw_jobs with company_token='motive': {len(raw_motive)} (creative agency -- leaving as-is)")

    # Check job_sources for the wrong jobs -- these link raw_jobs to canonical jobs
    wrong_job_ids = [j['id'] for j in wrong_jobs]
    for wj in wrong_jobs:
        sources = api_get("job_sources", {
            "job_id": f"eq.{wj['id']}",
            "select": "id,job_id,raw_job_id",
        })
        if sources:
            for s in sources:
                print(f"  job_sources link: raw_job {s['raw_job_id'][:8]}... -> job '{wj['title']}'")
                # If this job is a dupe, re-point the job_sources to the correct job
                if wj['id'] in dupes:
                    correct_job_id = dupes[wj['id']]
                    desc = f"Re-point job_source {s['id'][:8]} from job {wj['id'][:8]} to {correct_job_id[:8]}"
                    print(f"    -> {desc}")
                    if not dry_run:
                        api_patch("job_sources", {"id": f"eq.{s['id']}"}, {
                            "job_id": correct_job_id,
                        })
                    changes_made.append(desc)
    print()

    # ==================================================================
    # Step 6: Check applications table
    # ==================================================================
    print("STEP 6: Applications referencing wrong-company jobs")
    print("-" * 60)

    apps_found = False
    for wj in wrong_jobs:
        apps = api_get("applications", {
            "job_id": f"eq.{wj['id']}",
            "select": "id,job_id,stage,company_name,role_title",
        })
        if apps:
            apps_found = True
            for app in apps:
                print(f"  Application {app['id'][:8]}... for '{wj['title']}' (stage={app['stage']})")
                if wj['id'] in dupes:
                    correct_job_id = dupes[wj['id']]
                    desc = f"Re-point application {app['id'][:8]} job_id -> {correct_job_id[:8]}"
                    print(f"    -> {desc}")
                    if not dry_run:
                        api_patch("applications", {"id": f"eq.{app['id']}"}, {
                            "job_id": correct_job_id,
                        })
                    changes_made.append(desc)
                else:
                    print(f"    -> Job already re-pointed to correct company, app is fine")

    if not apps_found:
        print("  No applications reference these jobs")
    print()

    # ==================================================================
    # Step 7: Deactivate wrong company
    # ==================================================================
    print("STEP 7: Deactivate wrong company record")
    print("-" * 60)

    wrong_company = api_get("companies", {
        "id": f"eq.{WRONG_COMPANY_ID}",
        "select": "id,name,ats_token,ats_provider,is_active,zero_result_streak",
    })
    if wrong_company:
        c = wrong_company[0]
        print(f"  Current state:")
        print(f"    name         = '{c['name']}'")
        print(f"    ats_token    = {c['ats_token']}")
        print(f"    ats_provider = {c.get('ats_provider')}")
        print(f"    is_active    = {c['is_active']}")
        print(f"    zero_streak  = {c['zero_result_streak']}")
        print()
        desc = "Deactivate company: rename to 'We Are Motive (creative agency)', is_active=false"
        print(f"  {desc}")
        if not dry_run:
            api_patch("companies", {"id": f"eq.{WRONG_COMPANY_ID}"}, {
                "name": "We Are Motive (creative agency)",
                "is_active": False,
            })
        changes_made.append(desc)
    print()

    # ==================================================================
    # Summary
    # ==================================================================
    print("=" * 70)
    if dry_run:
        print("  DRY RUN SUMMARY -- would make these changes:")
    else:
        print("  EXECUTION SUMMARY -- changes applied:")
    print("=" * 70)
    for i, change in enumerate(changes_made, 1):
        print(f"  {i}. {change}")
    print()
    if dry_run:
        print(f"  Total: {len(changes_made)} changes")
        print("  Run with --execute to apply.")
    else:
        print(f"  Total: {len(changes_made)} changes applied successfully!")


if __name__ == "__main__":
    main()
