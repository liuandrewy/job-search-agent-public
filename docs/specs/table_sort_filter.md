# Table Header Sort & Filter

**Status:** Ready for implementation
**Priority:** P2
**Created:** 2026-02-06

## Goal

Add sort and filter controls directly on the jobs table column headers. Replace the existing top-bar Fit dropdown with an in-header filter. Persist state via URL query params.

## Current State

- **Top bar filters:** Search, Fit dropdown, Location toggles, Time, Show/Hidden, Applied, Sort (Found/Posted)
- **Table columns:** Title, Company, Location, Department, Fit, Source, Posted, Actions
- All filtering is client-side on pre-fetched data
- Sort currently only toggles between `first_seen_at` and `posted_at` via a top-bar dropdown

## Design Decisions

| Decision | Choice |
|----------|--------|
| Sort behavior | Click to cycle: unsorted → descending → ascending → unsorted |
| Filter type | Dropdown multi-select with checkboxes |
| Filterable columns | Fit and Source only |
| Existing Fit dropdown | Remove from top bar (replaced by header filter) |
| Existing Sort dropdown | Remove from top bar (replaced by header sort) |
| State persistence | URL query params (`?sort=title&dir=desc&fit=high,medium&source=greenhouse,lever`) |
| Visual style | Sort arrows on all sortable headers + funnel icon on filterable headers |

## Spec

### Sortable Columns

Every column header (except Actions) becomes clickable to sort:

| Column | Sort key | Type |
|--------|----------|------|
| Title | `title` | Alphabetical |
| Company | `company_name` | Alphabetical |
| Location | `location` | Alphabetical |
| Department | `department` | Alphabetical |
| Fit | `fit_category` | Ordered: high → medium → low → exclude |
| Source | `source` | Alphabetical |
| Posted | `posted_at` (fallback `first_seen_at`) | Date, newest first |

**Sort cycle:** Click once → descending (▼). Click again → ascending (▲). Click again → clear sort (returns to default `first_seen_at` desc).

**Visual:** Small `▲▼` icon next to header text. Active sort highlights the relevant arrow. Inactive shows both arrows in gray.

### Filterable Columns

Only **Fit** and **Source** get a filter icon (small funnel) next to the sort arrows.

**Fit filter:**
- Checkboxes: High, Medium, Low, Exclude
- Default: High + Medium checked (matches current behavior)
- Funnel icon is filled/highlighted when filter is active (not "all")

**Source filter:**
- Checkboxes: dynamically populated from distinct `source` values in the loaded data (e.g. greenhouse, lever, ashby, workday, builtin, indeed)
- Default: all checked
- Funnel icon is filled/highlighted when filter is active (not "all")

**Dropdown behavior:**
- Click funnel icon → dropdown appears below the header
- Dropdown has a "Select All / Clear" toggle at the top
- Click outside or press Escape → dropdown closes
- Selecting/deselecting a checkbox immediately filters the table

### Top Bar Changes

**Remove:**
- Fit category dropdown (replaced by Fit column header filter)
- Sort By dropdown (replaced by clickable column headers)

**Keep as-is:**
- Search input
- Location toggle buttons (Austin / Remote / TX Other / All)
- Time filter (24h / 7d / 30d / All)
- Show (Visible / + Hidden)
- Applied (All / No / Yes)
- Job count
- Action buttons (Run Pipeline, Enrich)

### URL Query Params

State synced to URL for persistence and shareability:

| Param | Example | Notes |
|-------|---------|-------|
| `sort` | `sort=title` | Column key being sorted |
| `dir` | `dir=asc` | `asc` or `desc` |
| `fit` | `fit=high,medium` | Comma-separated. Omit param = all. |
| `source` | `source=greenhouse,lever` | Comma-separated. Omit param = all. |

Existing top-bar filters (location, time, show, applied, search) do NOT need to move to URL params in this iteration — they can remain in component state.

On page load: read URL params → initialize sort/filter state. On change: update URL params via `router.replace` (no navigation, just URL update).

## Files to Modify

| File | Changes |
|------|---------|
| `dashboard/src/components/jobs-table.tsx` | Add sort arrows + filter icons to headers. Add filter dropdown component. Accept sort/filter props or manage internally. |
| `dashboard/src/app/page.tsx` | Remove Fit dropdown and Sort dropdown from top bar. Read/write URL params for sort/filter state. Pass sort/filter state to JobsTable or let JobsTable own it. |

## Out of Scope

- Server-side sorting/filtering (current client-side approach is fine for the data volume)
- Persisting location/time/search/applied filters to URL params (future iteration)
- Resizable or reorderable columns
- Saved filter presets
