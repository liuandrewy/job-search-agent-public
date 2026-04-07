#!/usr/bin/env python3
"""Backfill user-facing outbound URLs for Wellfound jobs and applications."""

from __future__ import annotations

import argparse
from typing import Dict, Iterable, List

from src.storage.supabase_client import get_client
from src.utils.job_links import derive_job_outbound_url, is_wellfound_like_url


def batched(records: List[dict], batch_size: int) -> Iterable[List[dict]]:
    for i in range(0, len(records), batch_size):
        yield records[i:i + batch_size]


def fetch_all_jobs(page_size: int) -> List[dict]:
    client = get_client()
    rows: List[dict] = []
    offset = 0

    while True:
        page = (
            client.table("jobs")
            .select("id, source, company_name, title, location, canonical_url, outbound_url")
            .eq("source", "wellfound")
            .order("id")
            .range(offset, offset + page_size - 1)
            .execute()
        )
        data = page.data or []
        if not data:
            break
        rows.extend(data)
        if len(data) < page_size:
            break
        offset += page_size

    return rows


def fetch_all_applications(page_size: int) -> List[dict]:
    client = get_client()
    rows: List[dict] = []
    offset = 0

    while True:
        page = (
            client.table("applications")
            .select("id, job_id, company_name, role_title, apply_url")
            .order("id")
            .range(offset, offset + page_size - 1)
            .execute()
        )
        data = page.data or []
        if not data:
            break
        rows.extend(data)
        if len(data) < page_size:
            break
        offset += page_size

    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--page-size", type=int, default=500)
    parser.add_argument("--batch-size", type=int, default=200)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    client = get_client()

    jobs = fetch_all_jobs(args.page_size)
    job_updates: List[dict] = []
    wellfound_job_urls: Dict[str, str] = {}

    for job in jobs:
        outbound_url = derive_job_outbound_url(job)
        if not outbound_url:
            continue
        wellfound_job_urls[job["id"]] = outbound_url
        if job.get("outbound_url") != outbound_url:
            job_updates.append({"id": job["id"], "outbound_url": outbound_url})

    application_updates: List[dict] = []
    for app in fetch_all_applications(args.page_size):
        target_url = None
        if app.get("job_id") in wellfound_job_urls:
            current_url = app.get("apply_url")
            if not current_url or is_wellfound_like_url(current_url):
                target_url = wellfound_job_urls[app["job_id"]]
        elif is_wellfound_like_url(app.get("apply_url")):
            target_url = derive_job_outbound_url({
                "source": "wellfound",
                "canonical_url": app.get("apply_url"),
                "company_name": app.get("company_name"),
                "title": app.get("role_title"),
            })

        if target_url and app.get("apply_url") != target_url:
            application_updates.append({"id": app["id"], "apply_url": target_url})

    print(
        f"Prepared {len(job_updates)} job updates and "
        f"{len(application_updates)} application updates."
    )

    if args.dry_run:
        return 0

    applied_job_updates = 0
    for batch in batched(job_updates, args.batch_size):
        for update in batch:
            job_id = update["id"]
            payload = {"outbound_url": update["outbound_url"]}
            client.table("jobs").update(payload).eq("id", job_id).execute()
            applied_job_updates += 1
            if applied_job_updates % 100 == 0 or applied_job_updates == len(job_updates):
                print(
                    f"Applied {applied_job_updates}/{len(job_updates)} job updates.",
                    flush=True,
                )

    applied_application_updates = 0
    for batch in batched(application_updates, args.batch_size):
        for update in batch:
            application_id = update["id"]
            payload = {"apply_url": update["apply_url"]}
            client.table("applications").update(payload).eq("id", application_id).execute()
            applied_application_updates += 1
            if (
                applied_application_updates % 100 == 0
                or applied_application_updates == len(application_updates)
            ):
                print(
                    f"Applied {applied_application_updates}/{len(application_updates)} application updates.",
                    flush=True,
                )

    print("Backfill complete.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
