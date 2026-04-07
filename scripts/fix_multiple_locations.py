"""Fix jobs with 'Multiple Locations' that contain SF/NY or Austin keywords."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.storage.supabase_client import SupabaseClient
from src.processing.filters import assign_location_bucket
from collections import Counter

db = SupabaseClient()

print("Fixing jobs with 'Multiple Locations' in location_normalized...\n")

# Fetch all jobs with "Multiple Locations"
jobs = []
offset = 0
while True:
    result = db.client.table('jobs').select(
        'id, title, company_name, location, location_normalized, location_bucket'
    ).eq('location_normalized', 'Multiple Locations').range(offset, offset + 999).execute()

    jobs.extend(result.data or [])
    if len(result.data or []) < 1000:
        break
    offset += 1000

print(f"Found {len(jobs)} jobs with 'Multiple Locations'\n")

# Analyze which should be reassigned
updates = []
bucket_changes = Counter()

for job in jobs:
    job_id = job['id']
    raw_location = job['location'] or ''
    current_bucket = job['location_bucket']

    # Use improved assign_location_bucket with raw location fallback
    new_bucket = assign_location_bucket('Multiple Locations', raw_location=raw_location)

    if new_bucket != current_bucket:
        old_bucket_name = current_bucket or "None (filtered)"
        new_bucket_name = new_bucket or "None (filtered)"

        updates.append({
            'id': job_id,
            'new_bucket': new_bucket,
        })
        bucket_changes[f"{old_bucket_name} -> {new_bucket_name}"] += 1

        # Print interesting changes
        if new_bucket and current_bucket is None:
            print(f"[RECOVERED] {job['company_name']}: {job['title']}")
            print(f"  Raw: {raw_location}")
            print(f"  New bucket: {new_bucket_name}\n")

print(f"\nBucket changes summary:")
for change, count in sorted(bucket_changes.items(), key=lambda x: -x[1]):
    print(f"  {count:3d}  {change}")

# Apply updates
print(f"\nApplying {len(updates)} updates to database...")
for i, update in enumerate(updates, 1):
    db.client.table('jobs').update({
        'location_bucket': update['new_bucket']
    }).eq('id', update['id']).execute()

    if i % 50 == 0:
        print(f"  ... {i} updated")

print(f"\nComplete! Fixed {len(updates)} jobs")
