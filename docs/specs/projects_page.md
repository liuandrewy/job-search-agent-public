# Projects Dashboard Page

**Status:** In progress
**Priority:** P2
**Created:** 2026-02-06

## Goal

A read-only Kanban board at `/projects` that renders STATUS.md as structured cards, giving a visual overview of active workstreams, backlog, and recent completions.

## Design Decisions

| Decision | Choice |
|----------|--------|
| Data source | Parse STATUS.md via API route at load time |
| Layout | 3-column Kanban: Active, Backlog, Completed |
| Editability | Read-only (edit STATUS.md directly) |
| Card detail | Title + status line + key files links |
| Backlog layout | Single column, grouped by priority (P0/P1/P2/P3 headers) |
| Completed | Show last 5 items only |

## Spec

### Page: `/projects`

Three-column Kanban board:

**Column 1: Active**
- Cards for each workstream under "Active Workstreams" in STATUS.md
- Each card shows: workstream name (bold), status line, key files as links, notes (if present)
- Card color/accent: blue left border

**Column 2: Backlog**
- Grouped by priority with section headers: P0 Critical, P1 High, P2 Medium, P3 Low
- Each card shows: issue number, title (bold), detail text
- Items with a spec link show it as a clickable badge
- Section header colors: P0 red, P1 orange, P2 yellow, P3 gray

**Column 3: Completed**
- Last 5 completed items only
- Each card shows: name, date, one-line summary
- Muted styling (gray text, lighter background)
- Small count badge at top: "15 total completed" (or whatever the real count is)

### API Route: `/api/projects`

Fetches and parses STATUS.md from the repo root. Returns structured JSON:

```json
{
  "active": [
    {
      "name": "Analytics v1",
      "goal": "Pipeline health dashboard...",
      "status": "Spec complete, implementation not started",
      "keyFiles": ["docs/specs/analytics_v1.md", ...],
      "notes": "Requires source_stats..."
    }
  ],
  "backlog": {
    "p0": [{ "number": 1, "title": "Fix zombie pipeline runs", "detail": "3 runs stuck..." }],
    "p1": [...],
    "p2": [...],
    "p3": [...]
  },
  "completed": {
    "recent": [
      { "name": "Table header sort & filter", "date": "Feb 6", "summary": "Clickable sort..." }
    ],
    "totalCount": 15
  }
}
```

### Navigation

Add "Projects" to the sidebar nav between existing items.

## Files to Create/Modify

| File | Action |
|------|--------|
| `dashboard/src/app/projects/page.tsx` | New — Kanban board page |
| `dashboard/src/app/api/projects/route.ts` | New — STATUS.md parser API |
| `dashboard/src/components/nav.tsx` | Modify — add Projects nav link |

## Parsing Rules for STATUS.md

- `### Workstream Name` under "Active Workstreams" → active card
- `- **Key:**` lines → extract Goal, Status, Key files, Notes
- Backlog tables: parse markdown tables under P0/P1/P2/P3 headers
- Completed: parse bullet points under "Completed" → `### YYYY-MM` sections
- Key files in backticks → extract as file paths
