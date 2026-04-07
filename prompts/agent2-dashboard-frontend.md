# Agent 2: Dashboard Frontend — Source Management Page

You are one of 3 agents building concurrently on `master`. Read `docs/specs/agent-coordination-wellfound-source-mgmt.md` for the full coordination plan and shared contracts.

You own the dashboard: build a `/sources` page that displays and allows editing of all pipeline source parameters (Phase 4).

---

## Your File Ownership (STRICT)

You may ONLY create or modify these files. Do not touch anything else.

**Create:**
- `dashboard/src/app/sources/page.tsx`
- `dashboard/src/app/api/sources/route.ts`
- `dashboard/src/app/api/sources/stats/route.ts`
- `dashboard/src/app/api/sources/errors/route.ts`
- `dashboard/src/components/source-card.tsx`
- `dashboard/src/components/array-editor-modal.tsx`

**Modify:**
- `dashboard/src/components/nav.tsx`

**DO NOT touch** any Python file under `src/`, any `scripts/` file, or any other dashboard file not listed above.

---

## Context: Read These Files First

Before writing any code, read these files to understand the project's existing patterns:

1. `dashboard/src/app/settings/page.tsx` — Most similar CRUD page. Study its patterns for state, forms, API calls, styling.
2. `dashboard/src/app/errors/page.tsx` — Read-only data display pattern.
3. `dashboard/src/components/nav.tsx` — Navigation structure (you'll add one entry).
4. `dashboard/src/app/api/` — Browse existing API routes for Supabase client initialization pattern.
5. `dashboard/package.json` — Existing deps. Do NOT install new packages. Use only what exists:
   - `next` 16.1.6 (App Router), `react` 19.2.3, `@supabase/supabase-js` 2.94.1
   - `@tanstack/react-table` 8.21.3, `lucide-react` 0.563.0, `date-fns` 4.1.0, `tailwindcss` 4

---

## Database Schema (Contract — Do Not Change)

Another agent is creating this table. Code against this exact schema:

```sql
CREATE TABLE source_parameters (
    id UUID PRIMARY KEY,
    source TEXT NOT NULL,
    parameter_key TEXT NOT NULL,
    parameter_value JSONB NOT NULL,
    description TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_by TEXT NOT NULL DEFAULT 'migration',
    CONSTRAINT unique_source_param UNIQUE (source, parameter_key)
);
```

You also read from existing tables (no changes needed):
- `pipeline_runs` — has `source_stats` JSONB column, `status`, `started_at`
- `pipeline_errors` — has `source`, `message`, `error_type`, `identifier`, `created_at`

---

## Task 4.1 + 4.2: API Route `/api/sources`

Create `dashboard/src/app/api/sources/route.ts`.

**GET handler:**
- Query `source_parameters` table: select all rows
- Group by `source` field
- If table doesn't exist or query fails, return `{ sources: {} }` with 200 (graceful empty state)
- Response: `{ sources: { [source: string]: Array<{ id, source, parameter_key, parameter_value, description, updated_at, updated_by }> } }`

**PUT handler:**
- Request body: `{ id: string, parameter_value: any }`
- Validate `id` is present
- Update the row: `parameter_value = body.parameter_value`, `updated_at = new Date().toISOString()`, `updated_by = 'dashboard'`
- Response: `{ success: true }` or `{ error: string }` with 400/500

Use the Supabase client initialization pattern from other API routes in the project. Check `dashboard/src/app/api/` for examples.

## Task 4.3: API Route `/api/sources/stats`

Create `dashboard/src/app/api/sources/stats/route.ts`.

**GET handler:**
- Query `pipeline_runs` where `status = 'completed'`, order by `started_at desc`, limit 1
- Return its `source_stats` JSONB column
- Response: `{ stats: object | null, run_id: string | null, started_at: string | null }`

Note: `source_stats` keys use `_api` suffix for ATS sources (`greenhouse_api`, `lever_api`, etc.) but source_parameters uses no suffix. The dashboard handles this mapping.

## Task 4.4: API Route `/api/sources/errors`

Create `dashboard/src/app/api/sources/errors/route.ts`.

**GET handler:**
- Query `pipeline_errors`, order by `created_at desc`, limit 100
- Group by `source` in the response
- Response: `{ errors: { [source: string]: Array<{ message, error_type, identifier, created_at }> } }`

## Task 4.5: SourceCard Component

Create `dashboard/src/components/source-card.tsx`.

This is the core UI component — one card per source.

```typescript
interface SourceParameter {
  id: string
  source: string
  parameter_key: string
  parameter_value: any
  description: string | null
  updated_at: string
  updated_by: string
}

interface SourceCardProps {
  source: string
  displayName: string
  parameters: SourceParameter[]
  stats?: Record<string, any> | null
  errors?: Array<{ message: string; error_type: string; created_at: string }>
  onSave: (id: string, value: any) => Promise<void>
}
```

**Layout:**
- Container: `bg-white rounded-lg border p-6 space-y-4`
- Header row: display name (bold, text-lg) + enable/disable toggle (if `enabled` param exists)
- Error banner (if errors exist): `bg-red-50 border-l-4 border-red-400 p-3 text-sm text-red-700` with first error message
- Parameter list: each param shown as a row with:
  - Key name (formatted: replace underscores with spaces, title case)
  - Current value display
  - Edit button (Pencil icon from lucide-react)
- For array values: show count + first 3 items comma-separated, then "..." if more. "Edit" opens ArrayEditorModal.
- For boolean values: show a toggle switch
- For string/number values: show inline with edit button that reveals an input
- Footer: last run stats in `text-xs text-gray-500` (e.g., "Last run: 1,234 jobs found, 2 errors")

**Edit flow:**
1. Click Pencil icon -> input appears inline (or modal for arrays)
2. Save button (Check icon) + Cancel button (X icon)
3. Save calls `onSave(param.id, newValue)` -> shows Loader2 spinner -> reverts to display

**Toggle for `enabled`:**
- Styled button: green bg when enabled, gray when disabled
- On click: calls `onSave(enabledParam.id, !currentValue)` immediately

## Task 4.6: ArrayEditorModal Component

Create `dashboard/src/components/array-editor-modal.tsx`.

```typescript
interface ArrayEditorModalProps {
  isOpen: boolean
  title: string
  items: string[]
  onSave: (items: string[]) => void
  onClose: () => void
}
```

**Layout:**
- Backdrop: `fixed inset-0 bg-black/50 z-50 flex items-center justify-center`
- Panel: `bg-white rounded-lg shadow-xl w-full max-w-lg max-h-[80vh] flex flex-col`
- Header: title + item count + close (X) button
- Body (scrollable): list of items, each with delete (X) button
- Footer: text input + "Add" button, then "Cancel" and "Save" buttons

Do not add drag-to-reorder. Keep it simple.

## Task 4.7: Sources Page

Create `dashboard/src/app/sources/page.tsx`.

```typescript
'use client'
```

**Page structure:**
1. Title: `<h1>` "Source Configuration" (match styling of other page titles)
2. Source filter tabs — horizontal button row:
   - Items: `All`, `Greenhouse`, `Lever`, `Ashby`, `Workday`, `BuiltIn`, `Indeed`, `Wellfound`, `YC Discovery`, `Global Filters`, `Scoring`
   - Active style: `bg-blue-100 text-blue-700`
   - Inactive style: `bg-gray-100 text-gray-600 hover:bg-gray-200`
   - Each: `px-3 py-1 rounded-full text-sm cursor-pointer`
3. Grid of SourceCard components (filtered by active tab)
4. Loading skeleton while fetching
5. Empty state if no parameters found: "No source parameters configured. Run the seed script."

**Data fetching:**
- On mount (`useEffect`): fetch from `/api/sources`, `/api/sources/stats`, `/api/sources/errors` in parallel
- Store in state: `parameters`, `stats`, `errors`, `loading`
- `onSave` handler: PUT to `/api/sources`, then re-fetch all data to refresh display

**Source ordering:**
```typescript
const SOURCE_ORDER = ['greenhouse', 'lever', 'ashby', 'workday', 'builtin', 'indeed', 'wellfound', 'yc', 'global_filters', 'scoring']
```

**Display names:**
```typescript
const SOURCE_NAMES: Record<string, string> = {
  greenhouse: 'Greenhouse', lever: 'Lever', ashby: 'Ashby', workday: 'Workday',
  builtin: 'BuiltIn', indeed: 'Indeed', wellfound: 'Wellfound', yc: 'YC Discovery',
  global_filters: 'Global Filters', scoring: 'Scoring',
}
```

**Stats key mapping** (pipeline uses different keys than source_parameters):
```typescript
const STATS_KEY_MAP: Record<string, string> = {
  greenhouse: 'greenhouse_api', lever: 'lever_api', ashby: 'ashby_api',
  workday: 'workday_api', builtin: 'builtin', indeed: 'indeed',
  wellfound: 'wellfound', yc: 'yc_discovered',
}
```

## Task 4.8: Navigation Update

Modify `dashboard/src/components/nav.tsx`:

1. Add `Sliders` to the lucide-react import
2. Add to `navItems` array (between Analytics and Projects):
   ```typescript
   { href: '/sources', label: 'Sources', icon: Sliders },
   ```

## Task 4.9: Build Verification

After all code is written:

```bash
cd dashboard && npm run build
```

Fix ANY TypeScript or build errors. The build must pass with zero errors. Iterate until clean.

---

## Commit

Stage only your files:
```bash
git add dashboard/src/app/sources/page.tsx dashboard/src/app/api/sources/route.ts dashboard/src/app/api/sources/stats/route.ts dashboard/src/app/api/sources/errors/route.ts dashboard/src/components/source-card.tsx dashboard/src/components/array-editor-modal.tsx dashboard/src/components/nav.tsx
```

Commit:
```
feat: Add source parameter management dashboard page at /sources
```

Do NOT push.
