# Dedupe Identity + Hallucination Validation (v1)

## Summary
- Replace URL-only dedupe with a multi-signal identity model.
- Split "canonical role" from "observed posting variants" so cross-domain and multi-location cases are handled cleanly.
- Add deterministic validation states for discovery-sprint jobs to contain hallucinations and stale URLs.
- Keep rollout incremental: dual-write first, then cut over once precision metrics are healthy.

## Problems This Solves
1. Same role appears under URL variants:
- `boards.greenhouse.io` vs `job-boards.greenhouse.io`
- custom careers domain vs ATS domain
- trailing slash and tracking parameter drift

2. Same company appears under aliases:
- `Motive` vs `GoMotive`
- `DoorDash` vs `DoorDashUSA` token/domain variants

3. Title-based dedupe misses real dupes and over-merges location variants:
- exact `(title, company)` is too narrow for formatting differences
- same title across different requisitions can be falsely merged

4. Discovery sprint can insert malformed, stale, or hallucinated jobs:
- non-ATS URLs with weak verification
- anti-bot domains return ambiguous HTTP status

## Core Design

### 1) Identity Hierarchy (highest confidence first)
1. `ats_identity_key`: `provider + provider_company_token + external_id`
2. `canonical_url_key`: normalized URL after domain alias canonicalization
3. `semantic_fingerprint`: normalized company + normalized title + seniority + department + role-family

Rule:
- If tier 1 matches, merge automatically.
- If tier 2 matches, merge automatically.
- If tier 3 matches, merge only when similarity threshold passes and conflict guards pass.

### 2) Canonical Role + Posting Variant Model
Use two layers:
- `jobs` becomes canonical role record (one logical role).
- new `job_variants` stores every observed URL/source/location posting variant.

This preserves full provenance while preventing duplicate visible jobs.

### 3) Company Alias Canonicalization
Add `company_aliases` table and enforce canonical company resolution before dedupe.
- alias examples: `gomotive`, `go motive`, `motive`
- alias resolution runs in ingestion path and backfill jobs

### 4) Validation State Machine (for hallucinations)
Add `validation_state` on canonical job plus per-variant validation fields.

States:
- `verified_live`
- `likely_live`
- `unverified`
- `stale_redirect`
- `dead_404`
- `malformed_url`
- `blocked_antibot`

Visibility rule:
- default visible: `verified_live`, `likely_live`, `blocked_antibot`
- default hidden: `dead_404`, `malformed_url`
- review queue: `unverified`, `stale_redirect`

## Proposed Schema Changes

### New tables
1. `company_aliases`
- `id`, `company_id`, `alias_normalized`, `created_at`
- unique index on `alias_normalized`

2. `job_variants`
- `id`, `job_id`, `source`, `observed_url`, `canonical_url`, `provider`, `provider_company_token`, `external_id`
- `location_raw`, `location_normalized`, `first_seen_at`, `last_seen_at`
- `validation_state`, `validation_checked_at`, `validation_reason`
- unique index on `(source, observed_url)`
- index on `(provider, provider_company_token, external_id)`

3. `dedupe_decisions`
- `id`, `incoming_variant_id`, `matched_job_id`, `decision`
- `match_signal` (`ats_key|url_key|semantic`)
- `confidence`, `reason_json`, `created_at`

### `jobs` table additions
- `identity_key` text nullable unique after backfill
- `validation_state` text default `unverified`
- `dedupe_confidence` numeric
- `dedupe_reason` jsonb

## Ingestion Flow
1. Parse job payload and extract identity signals.
2. Resolve canonical company via `company_id` or `company_aliases`.
3. Canonicalize URL using domain/path alias mapping.
4. Find candidate canonical jobs by:
- ATS key exact
- canonical URL key exact
- semantic fingerprint candidate set
5. Compute match decision:
- `MERGE_STRONG`, `MERGE_MEDIUM`, `NO_MATCH`, `REVIEW_REQUIRED`
6. Upsert canonical `jobs` row.
7. Always upsert `job_variants` row and append provenance.
8. Log decision to `dedupe_decisions`.

## Matching Rules

### Automatic merge (safe)
1. Same `(provider, provider_company_token, external_id)`.
2. Same canonical URL key.
3. Same company + same extracted requisition ID from URL path.

### Conditional merge (scored)
Require all:
1. Same canonical company.
2. Title similarity >= 0.92 after normalization.
3. Description similarity >= 0.90 or shared requisition token.
4. Posted date distance <= 45 days (when available).

Conflict guards:
1. Different external IDs on same provider blocks auto-merge unless URL proves shared req id.
2. Distinct role family/seniority blocks merge.

## URL Canonicalization Improvements
1. Domain alias map:
- `job-boards.greenhouse.io` -> `boards.greenhouse.io`
- known custom domains -> canonical ATS URL when req id is extractable

2. Path normalizers by provider:
- Greenhouse: normalize to `/company/jobs/{job_id}`
- Lever: normalize to `/company/{posting_id}`
- Ashby: normalize to `/{company_token}/{job_uuid}`
- Workday: enforce `/site/job/...` shape

3. Preserve original URL in `job_variants.observed_url`.

## Hallucination Controls
1. Route all discovery sprint inserts through one server-side ingestion function.
2. Add validator worker for `unverified` variants.
3. Validation policy:
- 404/410 twice across 24h -> `dead_404`
- redirect to generic careers page twice -> `stale_redirect`
- parse failure or missing required path token -> `malformed_url`
- repeated 403 on known anti-bot domain -> `blocked_antibot`
4. Never delete automatically. Update state + hide according to rules.

## Why This Fixes Current Gaps
1. Current dedupe key is only `canonical_url`. New design uses ATS identity first.
2. Current title dedupe is exact and run-scoped. New design evaluates every insert against global identity indexes.
3. Current company normalization is inconsistent by insertion path. New design centralizes alias resolution in ingestion.
4. Current discovery verification is prompt-dependent. New design enforces validation states in code and DB.

## Rollout Plan
1. Phase A: add schema and read-only instrumentation (`dedupe_decisions` only).
2. Phase B: dual-write `job_variants` while keeping existing `jobs` behavior.
3. Phase C: enable ATS-key merge path, then URL alias merge path.
4. Phase D: backfill existing jobs into canonical+variants model.
5. Phase E: switch UI queries to canonical jobs where `duplicate_of IS NULL` becomes unnecessary.
6. Phase F: remove legacy title-only dedupe phase from pipeline.

## Success Metrics
1. Duplicate rate in weekly audit < 1.0%.
2. False merge rate < 0.25% (manual sample).
3. Discovery-sprint malformed/dead insertions reduced by >= 80%.
4. Percent of jobs with deterministic identity (`ats_identity_key` or canonical URL key) >= 95%.
5. Time-to-resolution for `unverified` jobs < 24h median.

## Implementation Notes Against Current Code
- Replace URL-only logic in `src/processing/deduplication.py` with identity scorer.
- Replace `mark_title_duplicates` in `src/storage/supabase_client.py` with decision-engine call.
- Move manual/discovery insertion paths to one shared ingestion API (do not write directly to `jobs` table).
- Keep `job_sources` linking, but link from raw source rows to `job_variants` first, then canonical `jobs`.

