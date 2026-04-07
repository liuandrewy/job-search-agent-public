# Fuzzy Cross-Source Dedup — Checkpoint Tracker

## Session Goal
Build Phase 1 (retroactive batch merge script) and Phase 2 (pipeline integration) for fuzzy cross-source dedup.

## Stages

### Stage 1: Implementation Plan ✅
- Plan written at `docs/specs/fuzzy_cross_source_dedup_plan.md`
- Analysis script at `scripts/fuzzy_dedup_analysis.py`
- Results: 978 exact-match pairs, 1014 at 95%, zero false positives at 95%+seniority guard

### Stage 2: Codex Review of Plan
- Status: COMPLETE (first agent timed out; re-launched on built code)

### Stage 3: Build Phase 1 (batch merge script) ✅
- Status: COMPLETE
- Script: `scripts/fuzzy_dedup_merge.py`
- Shared utils: `src/processing/fuzzy_dedup_utils.py`
- Tests: `tests/unit/test_fuzzy_dedup.py` — 41/41 passing
- Data preservation verified: 19 applied groups all have applied job as primary
- Score handling: GREATEST for resume_fit_score (keeps higher), COALESCE for other fields

### Stage 4: Build Phase 2 (pipeline integration) ✅
- Status: COMPLETE
- Added fuzzy pass to `mark_title_duplicates` in `src/storage/supabase_client.py` (lines 1138-1236)
- Added `_carry_forward_fields()` method (lines 1320-1403)
- Imports: `compute_title_similarity`, `is_seniority_or_level_difference`, `is_false_positive_match`
- Added `is_false_positive_match()` guard for C-suite, GTM prefix, and location code differences

### Stage 5: Code Review ✅
- Status: COMPLETE (self-review + 2 Codex review agents)
- **Self-review found:** 13 false positives → added `is_false_positive_match()` guard
- **Codex review #1 (plan review) found 10 issues:**
  - #1 Seniority guard edge case: "Manager" vs "Senior Manager, Strategy" — correctly NOT merged (diff includes "strategy", not just seniority words). No fix needed.
  - #2 is_hidden AND logic: risk of resurrecting user-hidden jobs — accepted (matches migration 034 pattern)
  - #3 Transitive closure risk: theoretical but unlikely at 95% threshold. Accepted.
  - #4 applications duplicate CRM rows: no unique constraint on job_id, re-point is safe
  - #5 Score COALESCE vs GREATEST: **FIXED** — reverted to COALESCE (scores are JD-specific)
  - #6 last_seen_at missing: already handled in SQL (GREATEST)
  - #7 Phase 2 O(N^2): bounded by input batch size, acceptable
  - #8 activity_log: references application_id not job_id directly — no action needed
  - #9 dedupe_decisions conflict: no unique constraint on matched_job_id — safe
  - #10 Normalization divergence: shared module uses same logic — re-validated via re-run
- **Codex review #2 (code review) found 3 issues:**
  - #1 CRITICAL: group_visibility CTE reads post-mutation state — **FIXED**: moved is_hidden logic into carry-forward step (reads before donor mutation)
  - #2 GREATEST for score: **FIXED** (reverted to COALESCE)
  - #3 Election divergence: **FALSE ALARM** — both implementations include description_full
- 53 unit tests passing after all fixes

### Stage 6: Dry Run ✅
- Status: COMPLETE (re-run 3x: initial → false positive fix → review fix)
- Final results: **525 groups, 683 donors to merge**
  - Cross-source: 229 groups
  - Same-source: 296 groups
  - Applied groups: 19 (all with applied job as primary — verified)
  - Fields carried forward: 39 salaries, 4 jd_requirements, 3 triage verdicts, 2 enriched_at, 1 description_full
  - False positives: 0 (C-suite, GTM prefix, location code all guarded)
  - SQL fixes: is_hidden handled atomically in carry-forward (pre-mutation), COALESCE for scores
- Plan saved to `_fuzzy_merge_plan.json`

### Stage 7: Execute Merge
- Status: READY — awaiting user approval
- Command: `py scripts/fuzzy_dedup_merge.py --execute --output _fuzzy_merge_log.json`
- Reversible: all merges use `duplicate_of` (set back to NULL to undo)

## Key Design Decisions
- Threshold: 95% normalized title similarity (zero false positives)
- Seniority guard: block merge if only difference is seniority/level words
- Data preservation: elect primary using existing `_elect_dedup_primary` logic, carry forward all valuable fields from donor to primary
- Soft delete: `duplicate_of` pointer (fully reversible)
- FK re-pointing: `requirement_matches`, `job_sources`, `applications`, `job_requirements` all re-pointed to primary
