# Match Feed Unification + Pagination Plan

## Summary
- Introduce one canonical server-side match feed for Resume Match and JD Match.
- Eliminate silent truncation from default PostgREST row limits by using keyset pagination.
- Apply mandatory quality filters server-side (visible, deduped, scored, location bucket assigned).
- Keep page behavior consistent across UI surfaces by reusing the same feed contract.

## Core Decisions
1. Canonical eligibility source: DB view `jobs_match_eligible_v1`.
2. Deterministic ranking: `resume_fit_score DESC, updated_at DESC, id DESC`.
3. Pagination strategy: keyset cursor (opaque base64 payload).
4. Mandatory server-side filters: `is_hidden = false`, `duplicate_of IS NULL`, `location_bucket IS NOT NULL`, `resume_fit_score IS NOT NULL`.
5. Thresholds by page: Resume Match `min_score=6`; JD Match `min_score=7`.
6. Consistency watermark: keep `snapshot_updated_at` in cursor for stable page windows.

## API Contract
- Route: `GET /api/jobs/match-feed`
- Query params:
  - `min_score` (required)
  - `page_size` (optional, default 200, max 300)
  - `cursor` (optional)
  - `include_total` (optional, default false)
  - `location_bucket` (optional: `austin_remote` or `sf_ny`)
  - `track` (optional: `all`, `strategy_ops`, `pm_agent_builder`, `other`)
  - `company_q` (optional, case-insensitive substring)
- Response:
  - `items` (rows)
  - `next_cursor` (string or null)
  - `has_more` (boolean)
  - `total_count` (optional, only when requested)

## UI Integration
- JD Match:
  - Replace direct jobs query with match-feed pagination loop.
  - Keep requirement matches/JD requirements hydration in chunked secondary queries.
  - Remove misleading hidden toggle because hidden rows are always excluded upstream.
- Resume Match:
  - Replace scored/filtered-out list queries with match-feed calls.
  - Keep current tab and sorting UX while sourcing from canonical feed.

## Validation
1. Regression check with known job (`Hello Heart / Chief of Staff`) appears consistently.
2. Cursor paging has no duplicates or skips under score ties.
3. Server-side filters block hidden/duplicate/null-location rows from both pages.
4. Dashboard build passes (`npm run build`).
5. Existing Python unit tests remain green for unaffected pipeline code.
