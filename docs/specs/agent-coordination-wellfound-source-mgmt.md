# 3-Agent Concurrent Build: Wellfound Scraper + Source Parameter Management

**PRD:** `docs/specs/prd-wellfound-scraper-and-source-management.md`
**Implementation Plan:** `docs/specs/implementation-plan-wellfound-source-mgmt.md`
**Date:** 2026-02-06

---

## Execution Model

- All 3 agents work on `master` simultaneously
- Each agent commits only its own files — strict file ownership prevents conflicts
- No branches. No merges. No manual coordination steps.
- Agents do NOT push — Andrew pushes after reviewing all commits
- Each agent runs its own tests/verification before committing

---

## Agent Assignments

| Agent | Scope | Language | Phases |
|-------|-------|----------|--------|
| **Agent 1: Pipeline Backend** | `source_parameters` table + seed + reader + pipeline refactor | Python + SQL | Phase 1 + Phase 5 |
| **Agent 2: Dashboard Frontend** | `/sources` management page, API routes, components | TypeScript / React | Phase 4 |
| **Agent 3: Wellfound Scraper** | Authenticated cookie-based scraper, CLI, pipeline integration | Python | Phase 2 + Phase 3 |

---

## File Ownership (Strict — No Exceptions)

### Agent 1 owns:
```
scripts/migration_source_parameters.sql          (create)
scripts/seed_source_parameters.py                (create)
src/utils/source_parameters.py                   (create)
tests/unit/test_source_parameters.py             (create)
.gitignore                                       (append only)
src/discovery/builtin.py                         (modify)
src/main.py                                      (modify)
src/discovery/yc_companies.py                    (modify)
src/config.py                                    (modify)
src/discovery/workday.py                         (modify)
src/processing/filters.py                        (modify)
src/processing/scoring.py                        (modify)
src/llm/client.py                                (modify)
```

### Agent 2 owns:
```
dashboard/src/app/sources/page.tsx               (create)
dashboard/src/app/api/sources/route.ts           (create)
dashboard/src/app/api/sources/stats/route.ts     (create)
dashboard/src/app/api/sources/errors/route.ts    (create)
dashboard/src/components/source-card.tsx          (create)
dashboard/src/components/array-editor-modal.tsx   (create)
dashboard/src/components/nav.tsx                  (modify)
```

### Agent 3 owns:
```
src/discovery/wellfound_cookies.py               (create)
src/discovery/wellfound_graphql.py               (create)
scripts/wellfound_scraper.py                     (create)
tests/unit/test_wellfound_graphql.py             (create)
```

**Zero file overlap between agents.**

---

## Shared Interface Contracts

### Contract 1: `source_parameters` Table Schema

```sql
CREATE TABLE IF NOT EXISTS source_parameters (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    source TEXT NOT NULL,
    parameter_key TEXT NOT NULL,
    parameter_value JSONB NOT NULL,
    description TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_by TEXT NOT NULL DEFAULT 'migration',
    CONSTRAINT unique_source_param UNIQUE (source, parameter_key)
);
```

### Contract 2: `get_param()` Function

```python
# src/utils/source_parameters.py — Agent 1 implements, Agent 3 imports
def get_param(source: str, key: str, default=None):
    """Read from source_parameters. Returns default on any failure."""

def clear_cache():
    """Reset in-memory cache."""
```

### Contract 3: Source Keys

`greenhouse`, `lever`, `ashby`, `workday`, `builtin`, `indeed`, `wellfound`, `yc`, `global_filters`, `scoring`

### Contract 4: Pipeline Stats Keys (existing)

The pipeline writes `source_stats` JSONB with keys: `greenhouse_api`, `lever_api`, `ashby_api`, `workday_api`, `builtin`, `indeed`, `wellfound`, `yc_discovered`, `scoring`, `filters`.

Agent 2 maps between these and the source_parameters keys in the dashboard.

---

## Cross-Agent Dependencies

| Dependency | Producer | Consumer | Handling |
|-----------|----------|----------|----------|
| `source_parameters` table exists | Agent 1 | Agent 2, Agent 3 | Agent 1 creates & seeds it. Agent 2 API routes handle missing table gracefully. Agent 3 uses `get_param()` which returns defaults if table missing. |
| `src/utils/source_parameters.py` exists | Agent 1 | Agent 3 | Agent 3 imports it. Works once Agent 1's commit is on disk. If import fails at runtime (Agent 1 hasn't committed yet), `get_param` is called from CLI which runs after all agents finish. |
| `dashboard/src/components/nav.tsx` | Agent 2 | — | Only Agent 2 touches this. No conflict. |

**Key design:** Every cross-agent dependency has a graceful fallback. No agent's code crashes if another agent's code doesn't exist yet. `get_param()` returns defaults. Dashboard API routes return empty state. The scraper CLI uses hardcoded defaults until the DB is populated.

---

## Commit Protocol

Each agent:
1. Stages ONLY its own files (use `git add <specific files>`, never `git add .`)
2. Commits with a descriptive conventional commit message
3. Does NOT push
4. Runs its own verification before committing

Andrew reviews all commits and pushes once.

---

## Verification Matrix

| Agent | Verification Command | Must Pass |
|-------|---------------------|-----------|
| Agent 1 | `py -m pytest tests/unit/ -v` | All existing + new tests pass |
| Agent 2 | `cd dashboard && npm run build` | Zero TypeScript/build errors |
| Agent 3 | `py -m pytest tests/unit/test_wellfound_graphql.py -v` | All new tests pass |
