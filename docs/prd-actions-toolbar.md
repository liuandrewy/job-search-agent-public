# PRD: Global Actions Toolbar (FAB)

## Problem
The jobs page has 7+ action buttons crammed into a single row. They lack descriptions, use inconsistent feedback (alert() popups), and are only accessible from one page.

## Solution
A **floating action button (FAB)** in the bottom-right corner, accessible from every page. Clicking it expands a speed-dial menu of grouped actions with hover tooltips. Remove all existing action buttons from the jobs page header.

---

## Actions Inventory

### Group 1: "Add Jobs" (icon: Plus or Download)
Actions that discover or ingest new jobs into the system.

| Action | Type | Behavior | Tooltip |
|---|---|---|---|
| Discovery Sprint | Clipboard | Copies Claude command to run `prompts/discovery_sprint.md` | "Find new companies and roles via Claude-powered web research" |
| Wellfound | Modal | Opens Wellfound scraper modal (cookie auth flow) | "Scrape Strategy & Ops roles from Wellfound" |
| Indeed | Modal | Opens Indeed chooser modal (scrape or enrich) | "Scrape or enrich jobs from Indeed" |
| Run Pipeline | API call | Triggers full pipeline on Railway | "Run the full scraping pipeline on Railway (all ATS sources)" |

### Group 2: "Improve Data" (icon: Sparkles or Wrench)
Actions that clean up, normalize, or enrich existing job data.

| Action | Type | Behavior | Tooltip |
|---|---|---|---|
| Salary Cleanup | Clipboard | Copies Claude command to run `prompts/salary_cleanup.md` | "Standardize salary fields across all jobs via Claude" |
| Normalize Locations | Clipboard | Copies Claude command to run `prompts/normalize_locations.md` | "Normalize location strings to City, ST format via Claude" |
| Enrich | API call | Fetches full job descriptions from ATS APIs | "Pull full descriptions from Greenhouse/Lever/Ashby APIs" |

---

## UI Spec

### FAB Button
- Fixed position: `bottom-6 right-6`, always visible, all pages
- Circular button, 56px, brand color (blue-600)
- Icon: lightning bolt or rocket (represents "actions")
- Rotates 45deg on open (visual cue that it's toggleable)
- z-index high enough to float above all page content

### Speed-Dial Menu (expanded state)
- Opens upward from the FAB
- Two labeled groups with a subtle divider and group label
- Each action is a row: `[icon] [label]` with consistent width
- Hover state shows a tooltip to the left with the description
- Click-outside or ESC closes the menu
- Subtle scale+fade animation on open/close

### Action Feedback
- **Clipboard actions:** Show a toast: "Copied! Paste into terminal to run."
- **API actions:** Button shows loading spinner + "Running..." while in progress; toast on success/failure
- **Modal actions:** Open their existing modal, close the FAB menu

### Toast Component
- Position: bottom-center, above the FAB
- Auto-dismiss after 3 seconds
- Minimal style: dark bg, white text, rounded
- No manual dismiss needed (but clicking dismisses early)

---

## Component Structure

```
dashboard/src/components/
  action-fab.tsx          # FAB + speed-dial menu (global)
  toast.tsx               # Toast notification component
  toast-context.tsx       # React context for triggering toasts from anywhere
```

### Integration
- `action-fab.tsx` is rendered in `layout.tsx` (outside page routes) so it appears on every page
- Modals (Wellfound, Indeed) remain as separate components, triggered from FAB
- Toast context wraps the app in `layout.tsx`

---

## Migration

### Remove from `page.tsx`
- Delete the entire button row: Discovery Sprint, Salary Cleanup, Normalize Locations, Wellfound, Indeed, Run Pipeline, Enrich
- Keep the filter controls and search bar untouched
- Move `runPipeline()` and `enrichJobs()` logic into `action-fab.tsx` (or a shared hook)

### Keep unchanged
- Token Health "Fix All" button stays in its card (contextual, not a global action)
- Discovery page "Terminal Cmd" / "Raw Prompt" buttons stay (page-specific)
- Resume Match page buttons stay (page-specific)

---

## Out of Scope
- Keyboard shortcuts (Cmd+K) for actions — future enhancement
- Drag-to-reorder actions
- Action history / audit log
- Mobile-specific layout (FAB already works well on mobile)
