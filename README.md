# Job Search Agent

Automated job search pipeline that discovers Strategy & Ops roles from ATS platforms, scores them for fit using an LLM, and presents results in a dashboard.

## Architecture

- **Discovery**: Finds jobs via Google PSE and direct ATS APIs (Greenhouse, Lever, Ashby)
- **Processing**: Deduplicates, filters, and scores jobs using Kimi 2.5
- **Storage**: Supabase (Postgres) for persistence
- **Runtime**: Local (manual or scheduled)
- **Dashboard**: Next.js on Vercel

## Setup

1. Copy `.env.example` to `.env` and fill in credentials
2. Run the SQL schema in Supabase SQL Editor: `scripts/schema.sql`
3. Seed the database: `python scripts/seed_database.py`
4. Install dependencies: `pip install -r requirements.txt`

## Usage

Run the pipeline:
```bash
python -m src.main
```

Run tests:
```bash
pytest tests/unit/ -v
```

## Project Structure

```
src/
├── config.py           # Environment variables
├── discovery/          # Job discovery modules
├── processing/         # Dedup, scoring, filters
├── storage/            # Supabase client
├── llm/                # LLM client (Kimi)
└── utils/              # Token extraction, URL normalization, logging
dashboard/              # Next.js app
scripts/                # Schema and seed scripts
tests/                  # Unit and integration tests
```

## Environment Variables

| Variable | Description |
|----------|-------------|
| SUPABASE_URL | Supabase project URL |
| SUPABASE_SERVICE_KEY | Supabase service role key |
| LLM_API_KEY | Kimi API key |
| LLM_BASE_URL | Kimi API base URL |
| LLM_MODEL | Model name (default: moonshot-v1-8k) |
| GOOGLE_PSE_API_KEY | Google Custom Search API key |
| GOOGLE_PSE_CX | Custom Search Engine ID |
| LOG_LEVEL | Logging level (default: INFO) |
| DRY_RUN | Skip writes if true (default: false) |

## Claude Code Skills

### Codex Delegation (`/codex`)

Delegates well-defined, self-contained coding tasks to OpenAI's Codex CLI while Claude Code retains control of planning, conversation context, and orchestration. This enables parallel work: Claude can continue on one task while Codex handles an isolated subtask like writing tests, reviewing code, or analyzing the codebase.

**Prerequisites:**
- [Codex CLI](https://github.com/openai/codex) installed (`codex --version`)
- Authenticated via `codex login` or `CODEX_API_KEY` environment variable

**Verify the skill is active:** The skill loads automatically when `.claude/skills/codex/SKILL.md` exists. You can trigger it by saying "use codex", "delegate to codex", or "hand off to codex" in any Claude Code conversation. It also responds to the `/codex` slash command.

**Usage examples:**

1. **"Use codex to write tests for the URL normalizer."** — Codex generates a test file in write sandbox mode while you continue working on other files.
2. **"Delegate a security review of src/main.py to codex."** — Codex performs a read-only analysis looking for injection vulnerabilities, missing auth checks, and unsafe patterns.
3. **"Hand off the dead code analysis to codex."** — Codex scans the entire repo in read-only mode and reports unused functions, orphaned components, and stale imports.

**Architecture note:** This is a multi-agent coordination pattern. Claude Code acts as the orchestrator — it holds the conversation context, makes routing decisions about what to delegate vs. handle directly, and summarizes results. Codex CLI acts as a secondary execution agent — it receives isolated, self-contained prompts and operates within a git-sandboxed environment. The key design choice is the routing decision: tasks that are context-free, parallelizable, and well-scoped get delegated to Codex; tasks that depend on conversation history, require multi-step reasoning across the session, or touch files currently being edited stay with Claude.
