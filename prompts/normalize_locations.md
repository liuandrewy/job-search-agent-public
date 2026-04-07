# Location Normalization

Normalize all freeform `location` strings in the jobs table to canonical values.

## Step 1: Pull Distinct Locations

Run this Python script to fetch all distinct location values that haven't been normalized yet:

```python
import json, sys, os
sys.path.insert(0, os.getcwd())
from src.storage.supabase_client import SupabaseClient

db = SupabaseClient()
jobs = []
offset = 0
while True:
    page = (db.client.table('jobs')
        .select('location')
        .not_.is_('location', 'null')
        .is_('location_normalized', 'null')
        .range(offset, offset + 999)
        .execute())
    jobs.extend(page.data)
    if len(page.data) < 1000:
        break
    offset += 1000

# Count distinct values
from collections import Counter
counts = Counter(j['location'] for j in jobs)
distinct = sorted(counts.items(), key=lambda x: -x[1])

print(f"Total jobs to normalize: {len(jobs)}")
print(f"Distinct location values: {len(distinct)}")
print()
for loc, count in distinct:
    print(f"  {count:4d}x  {loc}")
```

## Step 2: Build Mapping

Read the distinct location values from Step 1. Build a JSON mapping from each freeform value to a canonical value.

**Canonical format rules:**
- Austin variants ("Austin, TX", "Austin", "Austin, Texas, United States", "Austin, TX 78701 (Downtown area)", "Austin, TEXAS") → `"Austin, TX"`
- Hybrid Austin ("Hybrid - Austin, TX", "Austin, TX (Hybrid)") → `"Hybrid - Austin, TX"`
- US remote variants ("Remote", "Remote, US", "Remote - US", "Anywhere (US)", "United States (Remote)") → `"Remote (US)"`
- Non-US remote ("Remote - Worldwide", "Remote (Global)") → `"Remote"`
- Other US cities → `"{City}, {ST}"` format (e.g. "San Francisco, CA", "New York, NY")
- Hybrid other cities → `"Hybrid - {City}, {ST}"`
- Multi-city listings (3+ cities) → `"Multiple Locations"`
- Just "US" / "United States" with no city → `"United States"`
- Strip zip codes, neighborhoods, building names, parenthetical details
- If a location mentions both a specific city AND remote (e.g. "Austin, TX or Remote"), use `"Austin, TX / Remote"`

Output the mapping as a Python dict literal, e.g.:

```python
mapping = {
    "Austin, TX": "Austin, TX",
    "Austin, Texas, United States": "Austin, TX",
    "Austin, TX 78701 (Downtown area)": "Austin, TX",
    "Remote": "Remote (US)",
    "Remote, US": "Remote (US)",
    "San Francisco, CA, USA": "San Francisco, CA",
    # ... etc
}
```

## Step 3: Write Back

Run a Python script that applies the mapping. One UPDATE per distinct value (not per job):

```python
import sys, os
sys.path.insert(0, os.getcwd())
from src.storage.supabase_client import SupabaseClient

db = SupabaseClient()

mapping = {
    # <-- paste the mapping dict from Step 2 here
}

updated = 0
for raw, canonical in mapping.items():
    result = (db.client.table('jobs')
        .update({'location_normalized': canonical})
        .eq('location', raw)
        .is_('location_normalized', 'null')
        .execute())
    count = len(result.data) if result.data else 0
    if count > 0:
        print(f"  {count:3d} jobs: {raw!r} → {canonical!r}")
        updated += count

print(f"\nTotal updated: {updated}")
```

## Step 4: Summary

Print the distribution of canonical values and total updated:

```python
import sys, os
sys.path.insert(0, os.getcwd())
from src.storage.supabase_client import SupabaseClient
from collections import Counter

db = SupabaseClient()
jobs = []
offset = 0
while True:
    page = (db.client.table('jobs')
        .select('location_normalized')
        .not_.is_('location_normalized', 'null')
        .range(offset, offset + 999)
        .execute())
    jobs.extend(page.data)
    if len(page.data) < 1000:
        break
    offset += 1000

counts = Counter(j['location_normalized'] for j in jobs)
print(f"Normalized locations ({len(jobs)} total jobs):\n")
for loc, count in sorted(counts.items(), key=lambda x: -x[1]):
    print(f"  {count:4d}  {loc}")

# Check for any remaining unnormalized
remaining = (db.client.table('jobs')
    .select('id', count='exact')
    .not_.is_('location', 'null')
    .is_('location_normalized', 'null')
    .execute())
print(f"\nRemaining unnormalized: {remaining.count}")
```
