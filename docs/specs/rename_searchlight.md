# Rename to Searchlight

**Status:** Backlog
**Priority:** P3
**Created:** 2026-02-06

## Goal

Rename the project from "Job Search Bot" / "Job Search Agent" to **Searchlight** across all code, config, infrastructure, and documentation.

## Scope

### In-Code Changes (~25 files)

#### UI-Visible (highest priority)
- `dashboard/src/app/layout.tsx:9` — page title (`Job Search Agent` → `Searchlight`)
- `dashboard/src/components/nav.tsx:23` — sidebar heading

#### Python Docstrings
- `src/__init__.py:1`
- `src/config.py:1`
- `src/main.py:3,64`
- `src/storage/supabase_client.py:1`
- `src/utils/__init__.py:1`
- `src/utils/logging_config.py:1`
- `tests/__init__.py:1`
- `tests/unit/__init__.py:1`
- `tests/integration/__init__.py:1`
- `tests/conftest.py:1`

#### TypeScript Comments
- `dashboard/src/lib/constants.ts:2`
- `dashboard/src/lib/crm-constants.ts:2`
- `dashboard/src/lib/crm-types.ts:2`

#### Documentation
- `README.md:1`
- `CLAUDE.md:1`
- `scripts/schema.sql:1`
- `analytics_spec.md:4`
- `dashboard/scripts/crm_migration.sql:1`

#### Hardcoded Paths
- `test_endpoints.py:4` — `os.chdir()` with old folder name

### Infrastructure Changes

| System | Current Name | Action | Risk |
|--------|-------------|--------|------|
| **GitHub repo** | `youruser/job-search-agent` | Rename in GitHub Settings | GitHub sets up redirect, but Railway/Vercel links may break |
| **Railway** | Linked to GitHub repo | Reconnect after repo rename | Cron job stops if link breaks |
| **Vercel** | Project URL may contain old name | Check and re-link if needed | Dashboard goes down if link breaks |
| **Local folder** | `C:\...\Job Search Bot` | Rename folder | Breaks terminal CWD, IDE workspace refs |
| **Claude Code memory** | Keyed to folder path | Copy memory files to new path-based directory | Lose session memory if not copied |

### Things That Will NOT Break
- Python imports (`src.*` — not named after the project)
- `dashboard/package.json` (name is just `"dashboard"`)
- `railway.toml` (no project name)
- Database tables and columns (no naming dependency)
- Supabase project
- Environment variables

## Recommended Execution Order

1. Rename GitHub repo → `searchlight` (or `searchlight-jobs`)
2. Update git remote locally: `git remote set-url origin <new-url>`
3. Reconnect Railway to renamed repo, verify cron still triggers
4. Verify Vercel still deploys (re-link if needed)
5. Rename local folder
6. Copy Claude Code memory: `~/.claude/projects/your-project-path/` → new path
7. Find-and-replace all in-code references (list above)
8. Run tests: `py -m pytest tests/unit/ -v`
9. Commit and push

## Risks

- **Railway downtime** — If repo rename breaks the link, cron jobs stop until re-linked
- **Vercel downtime** — Dashboard may go down briefly during re-link
- **Lost memory** — Claude Code memory directory is path-dependent; must manually migrate
- **Stale bookmarks/links** — Any shared links to the GitHub repo will redirect (GitHub handles this) but could eventually stop working
