#!/usr/bin/env python3
"""One-shot cleanup: strip HTML from existing salary_text records in the DB."""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.storage.supabase_client import SupabaseClient
from src.processing.data_cleanup import normalize_salary

def main():
    db = SupabaseClient()

    # Fetch jobs with HTML in salary_text
    result = db.client.table('jobs').select(
        'id, salary_text, salary_min, salary_max'
    ).or_(
        'salary_text.like.%<%,salary_text.like.%&lt;%,salary_text.like.%&amp;%,salary_text.like.%&gt;%'
    ).limit(500).execute()

    jobs = result.data
    print(f"Found {len(jobs)} jobs with HTML in salary_text")

    updated = 0
    for job in jobs:
        new_text, new_min, new_max = normalize_salary(
            job['salary_text'], job.get('salary_min'), job.get('salary_max')
        )

        payload = {}
        if new_text != job['salary_text']:
            payload['salary_text'] = new_text
        if new_min != job.get('salary_min'):
            payload['salary_min'] = new_min
        if new_max != job.get('salary_max'):
            payload['salary_max'] = new_max

        if payload:
            db.client.table('jobs').update(payload).eq('id', job['id']).execute()
            updated += 1
            print(f"  Fixed: {job['salary_text'][:80]}... -> {new_text}")

    print(f"\nDone. Updated {updated}/{len(jobs)} records.")

if __name__ == '__main__':
    main()
