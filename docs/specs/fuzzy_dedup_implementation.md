# Fuzzy Cross-Source Dedup — Implementation Plan

## Phase 1: Retroactive Batch Merge Script

### File: `scripts/fuzzy_dedup_merge.py`

A standalone Python script that finds and merges fuzzy duplicate jobs across the entire visible job set.

### Algorithm

```
1. Fetch all visible, non-duplicate jobs from Supabase (paginated)
2. Group by normalized company name
3. For each company group with >1 job:
   a. Compute pairwise normalized title similarity (SequenceMatcher)
   b. Filter: similarity >= 0.95 AND NOT is_seniority_or_level_difference()
   c. Build connected components (transitive closure) from matching pairs
      - If A matches B and B matches C, they form one group {A, B, C}
   d. For each group, elect primary via _elect_dedup_primary() logic
4. For each (primary, donors[]) group:
   a. Carry forward valuable fields from donors to primary (COALESCE pattern)
   b. Re-point all FK references from donor_id → primary_id
   c. Set duplicate_of = primary_id on donors
   d. Handle is_hidden: primary is hidden only if ALL members were hidden
   e. Handle is_applied: primary is applied if ANY member was applied
```

### Data Preservation Rules (Critical)

When merging donor into primary, carry forward using COALESCE (keep primary's value if non-null, else take donor's):

**Scoring fields:**
- `resume_fit_score`, `resume_fit_reasoning`, `resume_skills_gap`
- `resume_scored_at`, `resume_scored_by`
- `resume_role_fit`, `resume_seniority_fit`, `resume_industry_fit`, `resume_skills_fit`
- `resume_description_quality`, `resume_seniority_match`, `resume_salary_available`
- `resume_likelihood_score`, `resume_energy_fit`, `resume_autonomy_fit`, `resume_sustainability_fit`

**Triage fields:**
- `triage_verdict`, `triage_fail_reason`, `triage_run_at`

**Content fields:**
- `description_full`, `description_snippet`, `description_html`
- `enriched_at`

**Application/tracking fields (OR logic — preserve if ANY member has it):**
- `is_applied`: `primary.is_applied OR donor.is_applied`
- `application_id`: `COALESCE(primary.application_id, donor.application_id)`
- `flagged_for_rescore`: `primary.flagged OR donor.flagged`

**Hidden logic (AND — only hide if ALL were hidden):**
- `is_hidden`: `primary.is_hidden AND donor.is_hidden`

**Other fields (COALESCE):**
- `salary_min`, `salary_max`, `salary_text`, `salary_currency`
- `location`, `location_normalized`, `location_bucket`, `locations_list`
- `department`, `team`, `employment_type`
- `jd_requirements`, `search_track`, `role_tier`
- `posted_at`, `first_seen_at` (take EARLIEST)

### FK Tables to Re-Point

For each donor → primary, update these FK references:

| Table | FK Column | Conflict Key | Action on Conflict |
|-------|-----------|-------------|-------------------|
| `requirement_matches` | `job_id` | `(job_id, model)` | Delete donor row if primary has same model |
| `job_requirements` | `job_id` | `(job_id, requirement_id)` | Delete donor row if conflict |
| `job_sources` | `job_id` | `(raw_job_id, job_id)` | Delete donor row if conflict |
| `applications` | `job_id` | none | Always re-point |
| `apply_queue` | `job_id` | none | Always re-point |
| `dedupe_decisions` | `matched_job_id` | none | Always re-point |
| `job_feedback` | `job_id` | none | Always re-point |
| `job_variants` | `job_id` | none | Always re-point |
| `judge_reviews` | `job_id` | `(job_id, model)` | Delete donor row if conflict |
| `jobs.duplicate_of` | `duplicate_of` | none | Re-point existing duplicates of donor → primary |

### CLI Interface

```bash
# Dry run — show what would be merged, don't touch DB
py scripts/fuzzy_dedup_merge.py --dry-run

# Dry run with specific threshold
py scripts/fuzzy_dedup_merge.py --dry-run --threshold 0.95

# Execute merge
py scripts/fuzzy_dedup_merge.py --execute

# Execute with JSON output for logging
py scripts/fuzzy_dedup_merge.py --execute --output _fuzzy_merge_results.json
```

### Dry Run Output Format

```
FUZZY DEDUP MERGE — DRY RUN
=============================
Threshold: 95%
Seniority guard: ON

Found 487 merge groups (978 pairs → N unique jobs to merge)

Group 1: Samsara — "Sr. Program Manager I - Customer Success Programs"
  PRIMARY: id=abc123 src=greenhouse_api score=4 loc=austin_remote
  DONOR:   id=def456 src=builtin score=4 loc=austin_remote (sim=100%)
  DONOR:   id=ghi789 src=discovery_sprint score=6 loc=austin_remote (sim=100%)
  → Primary would gain: resume_fit_score=6 (from ghi789)

Group 2: ...

Summary:
  Groups: 487
  Donors to merge: 734
  Cross-source merges: 178
  Same-source merges: 556
  Fields carried forward: 89 scores, 12 descriptions, 3 applications
```

### Seniority/Level Guard

```python
SENIORITY_WORDS = frozenset({
    "senior", "junior", "lead", "principal", "staff",
    "associate", "intern", "head", "chief", "executive",
    "entry", "mid", "founding",
})
LEVEL_TOKENS = frozenset({
    "i", "ii", "iii", "iv", "v", "vi",
    "1", "2", "3", "4", "5", "6",
})

def is_seniority_or_level_difference(norm_a: str, norm_b: str) -> bool:
    """Return True if the ONLY difference between titles is seniority/level words."""
    words_a = set(norm_a.split())
    words_b = set(norm_b.split())
    diff = words_a.symmetric_difference(words_b)
    if not diff:
        return False  # identical — not a seniority difference
    return diff.issubset(SENIORITY_WORDS | LEVEL_TOKENS)
```

### Implementation via SQL

The merge itself runs as a single SQL transaction (like migration 034/035) for atomicity. The Python script:
1. Identifies merge groups in Python (fuzzy matching logic)
2. Builds a temp table of `(primary_id, donor_id)` pairs
3. Executes a SQL merge script that follows the exact pattern of migration 034

This ensures atomicity — either all merges succeed or none do.

---

## Phase 2: Pipeline Integration

### Changes to `src/storage/supabase_client.py`

Upgrade `mark_title_duplicates()` to include fuzzy matching after the existing exact-match pass.

#### Current flow (exact only):
```
for (title, company) in recently_upserted:
    normalize → query DB → exact match filter → elect primary → set duplicate_of
```

#### New flow (exact + fuzzy):
```
for (title, company) in recently_upserted:
    normalize → query DB → exact match filter → elect primary → set duplicate_of

# NEW: Fuzzy pass for remaining unmatched
for (title, company) in recently_upserted:
    if already_merged: continue
    query same-company jobs → fuzzy match (>= 0.95) → seniority guard → elect primary
    carry_forward_fields(donors → primary)
    set duplicate_of on donors
```

#### New helper methods to add:

```python
@staticmethod
def _is_seniority_or_level_difference(title_a: str, title_b: str) -> bool:
    """Guard against merging different seniority levels."""
    ...

def _fuzzy_title_dedup(self, title: str, company: str, exclude_ids: set) -> Optional[str]:
    """Find fuzzy title match among same-company jobs.
    Returns matched job_id or None."""
    ...

def _carry_forward_fields(self, primary_id: str, donor_id: str) -> None:
    """COALESCE valuable fields from donor into primary."""
    ...
```

### Shared Utilities

Extract the seniority guard and title normalization into a shared module so both the batch script and pipeline use the same logic:

**File: `src/processing/fuzzy_dedup_utils.py`** (NEW)

```python
# Contains:
# - normalize_title_for_dedup() — moved from supabase_client._normalize_title_for_dedup
# - normalize_company_for_dedup() — from identity_phase_a.normalize_company_name
# - is_seniority_or_level_difference()
# - compute_title_similarity()
# - SENIORITY_WORDS, LEVEL_TOKENS constants
```

This avoids duplicating logic between the batch script and the pipeline.

---

## Test Plan

### File: `tests/unit/test_fuzzy_dedup.py` (NEW)

**Title normalization tests:**
- `"Sr. Ops Manager"` → `"senior operations manager"` (abbreviation expansion)
- `"VP, Strategy & Ops"` → `"vice president strategy and operations"` (punctuation + expansion)
- Idempotency: normalizing twice gives same result

**Seniority guard tests:**
- `"Senior Manager"` vs `"Manager"` → True (different seniority)
- `"Strategy Manager II"` vs `"Strategy Manager III"` → True (different level)
- `"Strategy Manager"` vs `"Strategy and Operations Manager"` → False (not seniority diff)
- `"Principal PM"` vs `"Senior PM"` → True
- Identical titles → False (not a seniority difference)

**Similarity computation tests:**
- Exact match → 1.0
- Minor trailing space → 1.0 (after normalization)
- `"GTM Strategy & Ops Manager"` vs `"GTM Strategy and Operations Manager"` → >= 0.95

**Merge group building tests:**
- Transitive closure: A-B and B-C produce {A, B, C}
- No false transitivity across companies

**Data preservation tests:**
- Applied donor → primary becomes applied
- Hidden primary + visible donor → primary becomes visible
- Scored donor + unscored primary → primary gets score
- Earlier first_seen_at preserved

**Election tests (re-use existing logic):**
- Applied job always wins
- Higher score wins over lower
- Preferred location wins tie

---

## Files Summary

| File | Action | Phase |
|------|--------|-------|
| `src/processing/fuzzy_dedup_utils.py` | NEW — shared fuzzy dedup utilities | 1+2 |
| `scripts/fuzzy_dedup_merge.py` | NEW — retroactive batch merge script | 1 |
| `src/storage/supabase_client.py` | MODIFY — add fuzzy pass to `mark_title_duplicates` | 2 |
| `tests/unit/test_fuzzy_dedup.py` | NEW — unit tests | 1+2 |
| `scripts/fuzzy_dedup_analysis.py` | EXISTS — analysis script (already built) | - |
