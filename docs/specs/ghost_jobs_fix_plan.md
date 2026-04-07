# Ghost Jobs Fix Plan: Duplicates & Zombie Unhides

## Root Causes (confirmed)

1. **Dedup re-election resurrects hidden jobs** — `_elect_dedup_primary()` prefers non-hidden jobs, flipping primary away from user-hidden jobs
2. **URL variants bypass dedup** — same job at different URLs creates separate rows; title-dedup requires exact match
3. **Batch-scoped dedup** — Phase 5e only checks current pipeline batch, misses cross-source dupes

## Fix A: Cascade Hide to Dedup Group (P0)

**File:** `dashboard/src/app/api/jobs/hide/route.ts`

**Current behavior:** Sets `is_hidden` on a single job by ID.

**New behavior:** When hiding a job:
1. Query the job to get its `duplicate_of` value
2. Determine the group root: if `duplicate_of` is set, the root is `duplicate_of`; otherwise the root is the job itself
3. Update ALL jobs where `id = root OR duplicate_of = root` to `is_hidden = isHidden`

**Pseudocode:**
```typescript
// 1. Fetch the target job to find its dedup group
const { data: job } = await db.from('jobs').select('id, duplicate_of').eq('id', jobId).single()

// 2. Determine the group root
const groupRoot = job.duplicate_of || job.id

// 3. Hide/unhide the entire group
// Hide the root itself
await db.from('jobs').update({ is_hidden: isHidden }).eq('id', groupRoot)
// Hide all duplicates pointing to this root
await db.from('jobs').update({ is_hidden: isHidden }).eq('duplicate_of', groupRoot)
```

**Edge cases:**
- Job has no duplicates → behaves exactly as before (single update)
- Unhiding → also unhides the group (user can re-hide individually if needed)
- Job is a duplicate (not primary) → still finds the root and hides the whole group

## Fix B: Propagate Hidden on Dedup Flip (P0)

**File:** `src/storage/supabase_client.py` — `mark_title_duplicates()`

**Current behavior (line 1087-1095):** After electing a new primary, sets `duplicate_of` but doesn't touch `is_hidden`.

**New behavior:** After electing a new primary, check if ANY member of the group is hidden. If so, mark the new primary as hidden too. This prevents the dedup flip from ever creating a visible job from a group where the user intended everything hidden.

**Change at line ~1085:**
```python
primary = self._elect_dedup_primary(members)

# Check if any member in the group was hidden (user intent to hide this listing)
any_hidden = any(m.get('is_hidden') for m in members)

for job in members:
    if job['id'] == primary['id']:
        # Ensure primary has no duplicate_of pointer
        update = {'duplicate_of': None}
        if any_hidden:
            update['is_hidden'] = True
        if job.get('duplicate_of') or any_hidden:
            self.client.table('jobs').update(update).eq('id', job['id']).execute()
    else:
        # Mark as duplicate
        update = {'duplicate_of': primary['id']}
        if any_hidden:
            update['is_hidden'] = True
        self.client.table('jobs').update(update).eq('id', job['id']).execute()
        marked += 1
```

**Why check `any_hidden` instead of just old-primary-hidden:** If the user hid ANY member of the group, they don't want to see this listing at all. Propagating to the whole group respects that intent.

## Fix C: Fuzzy Title Normalization (P1)

**File:** `src/storage/supabase_client.py` — new `_normalize_title_for_dedup()` static method + update `mark_title_duplicates()`

**Add a normalization function:**
```python
@staticmethod
def _normalize_title_for_dedup(title: str) -> str:
    """Normalize title for dedup comparison (fuzzy match)."""
    t = title.strip().lower()
    # Expand common abbreviations
    replacements = {
        'sr.': 'senior', 'sr ': 'senior ', 'jr.': 'junior', 'jr ': 'junior ',
        'mgr': 'manager', 'mgmt': 'management', 'dir.': 'director',
        'dir ': 'director ', 'vp ': 'vice president ', 'v.p.': 'vice president',
        'svp': 'senior vice president', 'evp': 'executive vice president',
        'assoc.': 'associate', 'assoc ': 'associate ',
        'eng.': 'engineer', 'eng ': 'engineer ',
        'ops': 'operations', 'dev': 'development',
        'admin': 'administration', 'coord': 'coordinator',
        '&': 'and', ' - ': ' ', '  ': ' ',
    }
    for old, new in replacements.items():
        t = t.replace(old, new)
    # Strip punctuation except spaces
    t = re.sub(r'[^\w\s]', '', t)
    # Collapse whitespace
    t = re.sub(r'\s+', ' ', t).strip()
    return t
```

**Update `mark_title_duplicates()` line ~1079:**
```python
# Replace exact match with fuzzy match
normalized_title = self._normalize_title_for_dedup(title_lower)
members = [m for m in members
           if self._normalize_title_for_dedup(m['title'].strip().lower()) == normalized_title
           and (m.get('company_name') or '').strip().lower() == company_lower]
```

**Also update the lookup pairs (line ~1046):**
```python
unique_pairs = list({(self._normalize_title_for_dedup(t.strip().lower()), c.strip().lower())
                     for t, c in title_company_pairs if t and c})
```

## Fix D: Enhanced URL Canonicalization (P1)

**File:** `src/utils/url_normalizer.py` — extend `normalize_url()`

**Add Greenhouse/Lever host alias normalization:**
```python
# In normalize_url(), after existing normalization:
# Normalize Greenhouse host variants
hostname = parsed.netloc.lower()
if 'greenhouse.io' in hostname:
    # job-boards.greenhouse.io → boards.greenhouse.io
    # job-boards.eu.greenhouse.io → boards.greenhouse.io
    hostname = re.sub(r'^job-boards\.(eu\.)?greenhouse\.io', 'boards.greenhouse.io', hostname)
    # Remove www. prefix
    hostname = hostname.removeprefix('www.')
```

**Also add external_id-based dedup in `mark_title_duplicates()`:**
After the title-based grouping, also check if any jobs in the DB share the same `(source, external_id)` with different `canonical_url`. This catches URL variants where the ATS job ID is the same.

This is a secondary enhancement — title normalization (Fix C) handles most cases.

## Fix E: Periodic Full-Table Dedup Sweep (P2)

**File:** New `scripts/full_dedup_sweep.py`

**Purpose:** Scheduled script that finds all visible, non-duplicate jobs with duplicate (normalized_title, company) pairs and runs dedup on them.

```python
"""Full-table dedup sweep — catches cross-source and cross-batch duplicates."""

def sweep():
    db = SupabaseClient()

    # Find all (title, company) pairs with count > 1 among visible non-duplicate jobs
    result = db.client.rpc('find_duplicate_title_company_pairs').execute()
    # This RPC returns pairs with count > 1

    pairs = [(r['title'], r['company_name']) for r in result.data]
    if pairs:
        marked = db.mark_title_duplicates(pairs)
        print(f"Sweep complete: {marked} duplicates marked from {len(pairs)} groups")
    else:
        print("No duplicate groups found")
```

**Requires new RPC function (migration):**
```sql
CREATE OR REPLACE FUNCTION find_duplicate_title_company_pairs()
RETURNS TABLE(title text, company_name text, cnt bigint)
LANGUAGE sql STABLE AS $$
  SELECT lower(trim(title)), lower(trim(company_name)), count(*)
  FROM jobs
  WHERE is_hidden = false AND duplicate_of IS NULL
  GROUP BY lower(trim(title)), lower(trim(company_name))
  HAVING count(*) > 1;
$$;
```

## Implementation Order

1. **Fix A** (hide/route.ts) — cascade hide
2. **Fix B** (supabase_client.py) — propagate hidden on dedup flip
3. **Fix C** (supabase_client.py) — fuzzy title normalization
4. **Fix D** (url_normalizer.py) — URL host alias normalization
5. **Fix E** (new script + migration) — full-table sweep

## Testing Strategy

- **Fix A:** Unit test: hide a primary → verify all group members hidden. Integration: verify dashboard doesn't show any group member after hide.
- **Fix B:** Unit test: dedup group where one member hidden → verify new primary is also hidden.
- **Fix C:** Unit test: "Sr. Ops Manager" matches "Senior Operations Manager". Test abbreviation expansion.
- **Fix D:** Unit test: boards.greenhouse.io and job-boards.greenhouse.io normalize to same URL.
- **Fix E:** Integration test: create 2 visible jobs with same title/company, run sweep, verify one marked as duplicate.

Existing tests in `tests/unit/test_title_dedup.py` (50+ tests) must still pass.
