# CRM Pipeline — Design & Architecture

## Overview

The CRM pipeline (`/pipeline`) tracks job applications through a multi-stage funnel. It uses a **mini-kanban + focus view** layout: a compact stage overview strip at top, an expanded card grid for the selected stage, and a detail drawer with stage stepper, tabs, and timeline.

## Layout (3 zones + overlays)

```
+------------------------------------------------------------------+
|  SummaryStrip — stats, screen rate, rejection buckets (app/int)  |
+------------------------------------------------------------------+
|  MiniKanbanStrip — 5 active stage columns + closed toggle        |
|  [Saved 3] [Applied 8] [Screen 2] [Interview 1] [Offer 1] |Closed|
|                    ▼ connector arrow                              |
+------------------------------------------------------------------+
|  ExpandedStageDetail — 3-column grid of StageCards               |
|  ┌──────────┐ ┌──────────┐ ┌──────────┐                         |
|  │ Stripe   │ │ Figma    │ │ Anthropic│  ← click card = drawer   |
|  │ verdict  │ │ coverage │ │ one-liner│  ← pill = stage dropdown |
|  └──────────┘ └──────────┘ └──────────┘                         |
+------------------------------------------------------------------+
|  FloatingActionBar — "+ Add Application" / "Sync Gmail"          |
+------------------------------------------------------------------+

Overlays:
  ApplicationDrawer (right, 420px) — chevron stepper, tabs, timeline
  StageDropdown — per-card stage change menu
  AddApplicationModal — create new application
```

## Application Stages (state machine)

**Active:** `saved` → `applied` → `screening` → `interview` → `offer`

**Terminal:**
- `accepted` — offer accepted
- `declined` — offer declined
- `rejected_app` — rejected at application stage (never interviewed)
- `rejected_interview` — rejected after screening/interview
- `withdrawn` — user withdrew

**Transition rules** are in `STAGE_TRANSITIONS` (`dashboard/src/lib/constants.ts`). Key constraints:
- `saved`/`applied` can only reject to `rejected_app`
- `screening`/`interview` can only reject to `rejected_interview`
- Terminal stages allow reactivation back to active stages

## Component Tree

```
PipelinePage (app/pipeline/page.tsx)
├── SummaryStrip (crm/summary-strip.tsx)
│   └── ProgressRing (crm/progress-ring.tsx)
├── MiniKanbanStrip (crm/mini-kanban-strip.tsx)
│   ├── MiniKanbanColumn × N (crm/mini-kanban-column.tsx) [memo'd]
│   └── ConnectorArrow (positioned via useLayoutEffect + transform)
├── ExpandedStageDetail (crm/expanded-stage-detail.tsx)
│   └── StageCard × N (crm/stage-card.tsx)
│       └── StageDropdown (crm/stage-dropdown.tsx)
├── ApplicationDrawer (components/application-drawer.tsx)
│   ├── ChevronStepper (crm/chevron-stepper.tsx)
│   ├── Tab: Overview — contacts (collapsible), details (collapsible),
│   │                    stage duration bars, judge review
│   ├── Tab: Timeline — dot timeline, editable dates, delete/convert actions,
│   │                    interview logging form
│   └── Tab: Notes — note list + add note form
├── FloatingActionBar (crm/floating-action-bar.tsx)
└── AddApplicationModal (components/add-application-modal.tsx)
```

## Key Files

| File | Purpose |
|------|---------|
| `app/pipeline/page.tsx` | Page container — state management, handlers, layout |
| `app/pipeline/layout.tsx` | Negative margin wrapper for full-width strips |
| `components/crm/*.tsx` | 9 CRM-specific components (see tree above) |
| `components/application-drawer.tsx` | Detail drawer with stepper, tabs, timeline |
| `components/stage-badge.tsx` | Reusable stage label badge |
| `components/add-application-modal.tsx` | Create application form |
| `lib/crm-types.ts` | Stage types, Application, ApplicationWithMeta, ActivityLogEntry |
| `lib/constants.ts` | STAGE_COLORS, STAGE_LABELS, STAGE_TRANSITIONS, MINI_KANBAN_COLORS, CHEVRON_COLORS, STAGE_DOT_COLORS |
| `lib/crm-constants.ts` | STAGE_ORDER, STAGE_ICONS |
| `lib/crm-supabase.ts` | Supabase CRUD + batch judge_review fetch |
| `lib/drawer-utils.ts` | timeAgo, formatDuration, formatActivityContent, getActivityIcon |

## API Routes

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/api/applications?status=all` | List with meta (days, activity, judge scores) |
| POST | `/api/applications` | Create application |
| GET | `/api/applications/[id]` | Detail + activities + stage_durations + judge_review |
| PATCH | `/api/applications/[id]` | Update fields, stage, applied_at |
| DELETE | `/api/applications/[id]` | Delete application |
| POST | `/api/applications/[id]/notes` | Add note |
| POST | `/api/applications/[id]/interviews` | Log interview (round, date, interviewer, notes) |
| PATCH | `/api/applications/[id]/activities/[activityId]` | Update activity date |
| DELETE | `/api/applications/[id]/activities/[activityId]` | Delete activity |

## Data Flow

1. **Page load**: GET `/api/applications?status=all` → populates `applications[]` state
2. **Stage select**: `selectedStage` state filters `stageApplications` (useMemo)
3. **Card click**: toggles `selectedApplicationId` → drawer opens/closes
4. **Stage change (card dropdown)**: fade animation → optimistic update → PATCH → toast
5. **Stage change (drawer stepper)**: PATCH → stealth refresh (drawer stays open)
6. **Drawer mutations**: stealth `refreshAll()` — immediate drawer refetch, 10s debounced parent refresh. Timer resets on rapid edits. Flushes on drawer close.

## Card Data

Cards show (from `ApplicationWithMeta`):
- Company name + role title
- Days in stage (color-coded: green <4d, amber 4-6d, red >=7d)
- Source badge (Agent if `job_id` exists, Manual otherwise)
- **Judge verdict badge** (strong_fit/good_fit/marginal/poor_fit) — batch-fetched
- **Coverage %** badge
- **One-liner summary** from judge review (fallback: latest_activity)
- Stage dropdown pill for quick stage changes

## Summary Strip Analytics

| Metric | Calculation |
|--------|-------------|
| Active | Count of apps in ACTIVE_STAGES |
| Avg days | Mean `days_in_stage` of active apps |
| Offer | Count in `offer` stage |
| Screen rate | (screening+interview+offer+accepted) / total-ever-applied |
| Rej@App | Count in `rejected_app` / total-ever-applied |
| Rej@Int | Count in `rejected_interview` / total-ever-applied |
| In Progress | applied+screening+interview+offer |

## Performance Notes

- `MiniKanbanColumn` is `React.memo`'d with custom comparator
- Connector arrow uses `transform: translateX()` (GPU-composited) not `left`
- Single consolidated `useLayoutEffect` for connector positioning + resize
- Card entrance animation (`fadeInUp`) only on first mount via `hasAnimated` ref
- All CSS transitions use specific properties, never `transition: all`
- Drawer refresh is debounced (10s) to avoid API hammering during rapid edits

## Drawer Behavior

- **Open**: click card body
- **Toggle**: click same card = close, different card = switch (no close/reopen flash)
- **Close**: click outside, Escape key, X button
- **Stealth refresh**: mutations refresh drawer immediately but debounce parent refresh 10s
- **Tabs**: Overview (contacts collapsed, details collapsed, stage durations, judge review), Timeline (editable dates, delete, convert-to-interview), Notes (list + add form)
- **ChevronStepper**: muted arrow buttons at drawer top, click to change stage in-place
