# Fuzzy Cross-Source Dedup Plan

## Problem Statement

The pipeline ingests jobs from 7+ sources (greenhouse_api, lever_api, ashby_api, workday_api, builtin, wellfound, indeed, discovery_sprint, manual). When the same role appears on multiple sources with different URLs, each becomes a separate canonical row in `jobs`. This inflates job counts and fragments scores across duplicate rows.

## Current State Analysis

### Existing Dedup Mechanisms

| Layer | What it does | Where | Catches cross-source? |
|-------|-------------|-------|----------------------|
| **URL upsert** | `ON CONFLICT canonical_url` | `supabase_client.py:402` | No — different sources = different URLs |
| **URL normalization** | Strips params, normalizes hosts | `url_normalizer.py` | Partially — only if URLs share a root |
| **Greenhouse alias merge** | `job-boards.*` → `boards.greenhouse.io` | migration 034 | Only Greenhouse host variants |
| **Lever/Ashby casefold** | Lowercase + de-www | migration 035 | Only Lever/Ashby case variants |
| **In-memory dedup** | Merges same-URL jobs within a run | `deduplication.py` | No — sources run in separate phases |
| **Title dedup** (`mark_title_duplicates`) | Exact normalized title + company → elect primary | `supabase_client.py:1031` | **Yes** — but only exact match after normalization |
| **Identity Phase A** (instrumentation) | Builds identity signals, logs match decisions | `identity_phase_a.py` | **Read-only** — detects but doesn't merge |

### Key Gap

`mark_title_duplicates` uses exact normalized match, which catches `"Sr. Ops Manager"` = `"Senior Operations Manager"` but **misses** cases where titles differ slightly across sources (trailing spaces, different punctuation, slight wording differences). Identity Phase A has the fuzzy matching logic (SequenceMatcher ≥ 0.92) but is read-only instrumentation.

### Analysis Results (from `scripts/fuzzy_dedup_analysis.py`)

```
Total visible, non-duplicate jobs: 5,261
Companies with >1 job: 885

Threshold | Total pairs | Cross-source | Same-source | True dupes | False positives
----------|-------------|-------------|-------------|------------|----------------
100%      | 978         | 155         | 823         | 978        | 0
95%       | 1,014       | 178         | 836         | 1,014      | 0
92%       | 1,038       | 188         | 850         | 1,026      | 12 (seniority)
90%       | 1,147       | 200         | 947         | 1,091      | 56 (seniority/level)
85%       | 1,397       | 224         | 1,173       | 1,316      | 81
80%       | 1,786       | 294         | 1,492       | 1,316      | 112 + 358 borderline
```

**Two surprises:**
1. **823 same-source exact-title dupes** — `mark_title_duplicates` should catch these but hasn't. Likely because it only runs on recently-upserted jobs, not retroactively.
2. **155-178 cross-source dupes at ≥95%** — these are the new target.

### Common cross-source dupe patterns

- `builtin` + `greenhouse_api` (e.g. Apollo.io, Samsara — BuiltIn scrapes Greenhouse)
- `discovery_sprint` + `greenhouse_api` (manual discovery finds what ATS already has)
- `wellfound` + `greenhouse_api` (Wellfound lists Greenhouse jobs)
- `indeed` + `discovery_sprint` (Indeed aggregates, sprint finds same role)
- `manual` + `greenhouse_api` (manually added, then ATS ingested same)

## Proposed Solution

### Phase 1: Retroactive Batch Merge (one-time cleanup)

Write a script that:
1. Queries all visible, non-duplicate jobs
2. Groups by normalized company name
3. Within each company group, finds pairs with ≥ 95% normalized title similarity
4. Filters out seniority/level false positives (Senior vs non-Senior, II vs III)
5. Elects primary using existing `_elect_dedup_primary` logic
6. Sets `duplicate_of` on losers (same as `mark_title_duplicates` does today)

**Threshold: 95% (normalized)** — zero false positives in analysis. Safe for automated merge.

Pairs in the 85-94% range get logged for manual review but not auto-merged.

### Phase 2: Integrate Fuzzy Match into Pipeline

Upgrade `mark_title_duplicates` to also run fuzzy matching (not just exact):

```python
# In mark_title_duplicates, after exact-match dedup:
# Run fuzzy match for remaining same-company jobs
for pair in same_company_jobs:
    sim = SequenceMatcher(None, norm_a, norm_b).ratio()
    if sim >= 0.95 and not is_seniority_difference(norm_a, norm_b):
        # Auto-merge
    elif sim >= 0.85:
        # Log for review (optional)
```

This runs after every pipeline execution, catching new cross-source dupes as they appear.

### Phase 3: Seniority-Aware Filtering

Add explicit guards so fuzzy matching never merges genuinely different seniority levels:

```python
SENIORITY_WORDS = {"senior", "junior", "lead", "principal", "staff", "associate", "intern", "head"}
LEVEL_TOKENS = {"i", "ii", "iii", "iv", "v", "1", "2", "3", "4", "5"}

def is_seniority_or_level_difference(title_a: str, title_b: str) -> bool:
    words_a = set(title_a.split())
    words_b = set(title_b.split())
    diff = words_a.symmetric_difference(words_b)
    if diff and diff.issubset(SENIORITY_WORDS | LEVEL_TOKENS):
        return True
    return False
```

### Phase 4: Company Name Fuzzy Match (stretch)

Currently company matching is exact (after normalization). Consider also fuzzy-matching company names for edge cases like:
- "DoorDash" vs "DoorDash USA" (already handled by suffix stripping)
- "GoMotive" vs "Motive" (already handled by alias map)

Low priority — the existing normalization + alias map covers known cases.

## Files to Change

| File | Change |
|------|--------|
| `scripts/fuzzy_dedup_merge.py` | **NEW** — Phase 1 batch merge script |
| `src/storage/supabase_client.py` | Upgrade `mark_title_duplicates` with fuzzy matching (Phase 2) |
| `src/processing/identity_phase_a.py` | Add `is_seniority_or_level_difference` helper (Phase 3) |
| `tests/unit/test_fuzzy_dedup.py` | **NEW** — tests for fuzzy merge logic |

## Execution Order

1. **Now:** Review this plan, agree on threshold (95% recommended)
2. **Phase 1:** Run batch merge script in dry-run, review output, then execute
3. **Phase 2:** Integrate into pipeline, deploy
4. **Phase 3:** Already baked into Phases 1-2 (seniority guard)

## Risk Assessment

- **95% threshold + seniority guard = zero false positives** in analysis of 5,261 jobs
- The `_elect_dedup_primary` logic (applied/scored/preferred-location/not-hidden/earliest) is battle-tested
- `duplicate_of` is a soft-delete — reversible by setting back to NULL
- No data is destroyed — loser rows keep all their data, just get `duplicate_of` set

## Expected Impact

- **~978 pairs merged** (at 95% threshold) — reducing visible job count by ~500-700 unique jobs
- Cross-source: ~178 pairs where same role appeared on multiple sources
- Same-source: ~823 pairs that `mark_title_duplicates` missed retroactively
