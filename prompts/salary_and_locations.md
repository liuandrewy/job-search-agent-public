# Salary & Location Cleanup

> **CODEBASE IS READ-ONLY.** Do NOT create, edit, or delete any source code files (.py, .ts, .tsx, .js, .json, .md in src/ or dashboard/). Do NOT modify configuration files, package files, or migration scripts.

Run the built-in regex normalizer on new jobs (last 7 days). This uses compiled regex
patterns derived from 6000+ real salary entries and handles all observed ATS formats.

---

## Step 1: Run the normalizer

```python
import json, sys, os
from datetime import datetime, timedelta, timezone
sys.path.insert(0, os.getcwd())
from src.storage.supabase_client import SupabaseClient
from src.processing.data_cleanup import normalize_salary, normalize_location

db = SupabaseClient()
since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()

# Fetch new jobs
jobs = []
offset = 0
while True:
    page = (db.client.table('jobs')
        .select('id, salary_text, salary_min, salary_max, location, location_normalized')
        .gte('created_at', since)
        .range(offset, offset + 999)
        .execute())
    jobs.extend(page.data)
    if len(page.data) < 1000:
        break
    offset += 1000

print(f"Fetched {len(jobs)} jobs from last 7 days")

salary_updates = 0
location_updates = 0
for j in jobs:
    payload = {}

    # Salary normalization
    if j.get('salary_text'):
        new_text, new_min, new_max = normalize_salary(
            j['salary_text'], j.get('salary_min'), j.get('salary_max'))
        if new_text != j.get('salary_text'):
            payload['salary_text'] = new_text
            if new_min is not None: payload['salary_min'] = new_min
            if new_max is not None: payload['salary_max'] = new_max

    # Location normalization (only if not already normalized)
    if j.get('location') and not j.get('location_normalized'):
        norm = normalize_location(j['location'])
        if norm:
            payload['location_normalized'] = norm

    if payload:
        db.client.table('jobs').update(payload).eq('id', j['id']).execute()
        if 'salary_text' in payload: salary_updates += 1
        if 'location_normalized' in payload: location_updates += 1

print(f"Done: {salary_updates} salary, {location_updates} location updates")
```

## Step 2: Verify

```python
import re, sys, os
from datetime import datetime, timedelta, timezone
sys.path.insert(0, os.getcwd())
from src.storage.supabase_client import SupabaseClient
from collections import Counter

db = SupabaseClient()
since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()

# Check salary cleanliness
jobs = []
offset = 0
while True:
    page = (db.client.table('jobs')
        .select('salary_text')
        .not_.is_('salary_text', 'null')
        .gte('created_at', since)
        .range(offset, offset + 999)
        .execute())
    jobs.extend(page.data)
    if len(page.data) < 1000:
        break
    offset += 1000

clean = sum(1 for j in jobs if re.match(
    r'^\$\d+k( - \$\d+k)?$|^\$\d+( - \$\d+)?/hr$|^\$\d+k\+$|^Up to \$\d+k$',
    j['salary_text']))
print(f"Salary: {clean}/{len(jobs)} clean ({100*clean/len(jobs):.1f}%)")

# Check location coverage
unnorm = db.client.table('jobs').select('id', count='exact').not_.is_(
    'location', 'null').is_('location_normalized', 'null').gte(
    'created_at', since).execute()
print(f"Locations: {unnorm.count} unnormalized remaining")
```

---

## Covered patterns (auto-handled by regex)

| Pattern | Example | Source |
|---------|---------|--------|
| Full dollar range | `$180,000 - $440,000` | Greenhouse, Lever |
| Wellfound K+perks | `$200K – $250K • Offers Equity` | Wellfound |
| JSON dict (single) | `{'unit': 'USD', 'amount': '155000.0'}` | Ashby |
| JSON dict (range) | `{'unit': 'USD', 'max_value': '297000.0', 'min_value': '198000.0'}` | Ashby |
| En-dash separator | `$120k – $150k` | Various |
| Salary: prefix | `Salary: $100,000` | Indeed |
| Trailing comma | `$108,000 - $135,000,` | Workday |
| Missing $ on second | `$120,000 - 135,000` | Various |
| Hourly | `$50 - $65/hr` | Various |
| Junk → null | `Competitive`, `DOE`, `No equity` | Various |
| Non-USD → null | `₹15L - ₹20L`, `€50k` | International |
| Equity % → null | `1.0% – 10.0%` | Wellfound |
