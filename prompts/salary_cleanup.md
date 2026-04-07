# Salary Data Cleanup

Normalize all `salary_text` values in the `jobs` table to a clean, uniform format.

## Step 1: Pull Current Salary Data

Write and run a Python script to fetch all jobs with non-null salary_text:

```python
import json, sys, os
sys.path.insert(0, os.getcwd())
from src.storage.supabase_client import SupabaseClient

db = SupabaseClient()
jobs = []
offset = 0
while True:
    page = (db.client.table('jobs')
        .select('id, salary_text, salary_min, salary_max, salary_currency')
        .not_.is_('salary_text', 'null')
        .range(offset, offset + 999)
        .execute())
    jobs.extend(page.data)
    if len(page.data) < 1000:
        break
    offset += 1000

with open('tmp_salary_audit.json', 'w') as f:
    json.dump(jobs, f, default=str, indent=2)
print(f"Fetched {len(jobs)} jobs with salary_text")

# Show unique patterns
from collections import Counter
samples = Counter()
for j in jobs:
    t = j['salary_text']
    samples[t] += 1
for val, count in samples.most_common(50):
    print(f"  [{count}x] {repr(val)}")
```

Review the output to understand all the messy formats before proceeding.

## Step 2: Normalize Each Value

Read `tmp_salary_audit.json` and produce a cleaned version. For each job, generate a new `salary_text` following these rules:

### Target Format
- **Range:** `$120k - $150k`
- **Single value:** `$120k`
- **Hourly:** `$50 - $65/hr`
- **No useful data:** set to `null`

### Normalization Rules

1. **Strip JSON artifacts** — curly braces, square brackets, quotes, key names like `"min":`, `"max":`, `"currency":`, etc.
2. **Strip redundant words** — "annually", "per year", "a year", "yearly", "per annum", "USD", "Salary:", "Estimated:", "Full-time"
3. **Compact large numbers** — `$120,000` → `$120k`, `$85,000.00` → `$85k`. Round to nearest $1k.
4. **Standardize ranges** — use ` - ` (space-dash-space) as separator. Convert `$120,000-$150,000` or `$120k–150k` or `$120K to $150K` all to `$120k - $150k`.
5. **Preserve hourly rates** — keep `/hr` suffix for hourly wages. Normalize `per hour`, `/hour`, `hourly` to `/hr`.
6. **Add dollar sign** — if missing but the numbers are clearly USD salaries, prefix with `$`.
7. **Handle "k" variants** — `120K`, `120k`, `120,000` all become `120k`.
8. **Drop junk** — if salary_text is just noise (empty JSON `{}`, `"null"`, `"N/A"`, `"competitive"`, `"DOE"`, etc.), set to `null`.
9. **Fallback to min/max** — if salary_text is junk but `salary_min` and `salary_max` exist, reconstruct: `$120k - $150k`. If only `salary_min`, use `$120k+`. If only `salary_max`, use `Up to $150k`.

### Examples
| Before | After |
|--------|-------|
| `$120,000.00 - $150,000.00 a year` | `$120k - $150k` |
| `{"min": 120000, "max": 150000}` | `$120k - $150k` |
| `120000-150000 USD annually` | `$120k - $150k` |
| `$50.00 - $65.00 per hour` | `$50 - $65/hr` |
| `$120K - $150K` | `$120k - $150k` |
| `Competitive` | `null` |
| `$85,000` | `$85k` |
| `85k-120k` | `$85k - $120k` |

## Step 3: Write Back

Write results to the database in batches:

```python
import json, sys, os
sys.path.insert(0, os.getcwd())
from src.storage.supabase_client import SupabaseClient

db = SupabaseClient()

updates = []  # <-- list of {"id": "...", "salary_text": "...", "salary_min": ..., "salary_max": ...}

for u in updates:
    payload = {'salary_text': u['salary_text']}
    # Also backfill salary_min/salary_max if they were null but we parsed numbers
    if u.get('salary_min') is not None:
        payload['salary_min'] = u['salary_min']
    if u.get('salary_max') is not None:
        payload['salary_max'] = u['salary_max']
    db.client.table('jobs').update(payload).eq('id', u['id']).execute()

print(f"Updated {len(updates)} jobs")
```

## Step 4: Summary

Print:
- Total jobs processed
- How many were already clean vs needed fixing
- How many had salary_text set to null (junk removed)
- How many had salary_min/salary_max backfilled
- 10 sample before/after pairs showing the transformation

Then clean up: delete `tmp_salary_audit.json`.
