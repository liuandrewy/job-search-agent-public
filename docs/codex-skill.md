# Codex Delegation Skill

## Overview

The Codex skill enables Claude Code to delegate well-defined, self-contained coding tasks to OpenAI's Codex CLI. As of v2, the skill includes autonomous error recovery — Claude Code manages all recoverable failures silently and only escalates to the user when human action is genuinely required. Retries, task decomposition on timeout, output truncation, and write-conflict detection all happen automatically.

## Prerequisites

- **Codex CLI** installed and on PATH: `npm i -g @openai/codex` or `brew install --cask codex`
- **Authenticated**: Run `codex login` (ChatGPT SSO) or set `CODEX_API_KEY` environment variable
- **Git repo**: Working directory must be a git repository (Codex uses git for sandboxing)

## Verifying the Skill

The skill is active when `.claude/skills/codex/SKILL.md` exists in the project. Trigger it with:
- Natural language: "use codex", "delegate to codex", "hand off to codex"
- Slash command: `/codex`

## When You Will Be Asked to Act

The skill handles most failures autonomously. You will only be asked to intervene in three scenarios:

1. **Install Codex** — Codex CLI is not found on PATH. Install it and try again.
2. **Re-authenticate** — Codex auth check failed after an automatic retry. Run `codex login`.
3. **Resolve uncommitted changes** — A write operation targets files with uncommitted git changes. Commit or stash your work, or approve running in read-only mode instead.

Everything else (timeouts, output truncation, task failures with actionable errors, session mismatches) is handled automatically with up to 2 retries before escalation.

## Usage Examples

**Test writing while you work on another file:**
> "Delegate writing tests for the token extractor to codex while I work on the scraper."

Claude Code runs a write-conflict pre-check, delegates the test writing to Codex in write sandbox mode, and shows you a `git diff --stat` of what was created.

**Security review of recent changes:**
> "Have codex review my latest commit for security issues."

Claude Code delegates a read-only analysis of `git diff HEAD~1` to Codex and summarizes findings with severity ratings.

**Dead code analysis:**
> "Use codex to find unused functions across the codebase."

Claude Code runs Codex in read-only mode to scan Python and TypeScript files for unreferenced definitions, then presents a categorized summary.

## Architecture

This is a multi-agent coordination pattern with graceful degradation:

- **Claude Code (orchestrator):** Holds conversation context, makes routing decisions about what to delegate vs. handle directly, manages pre-flight checks, classifies errors, executes recovery strategies, and summarizes results.
- **Codex CLI (executor):** Receives isolated, self-contained prompts. Operates within a git-sandboxed environment. Has no awareness of the broader conversation.
- **Routing decision:** The core design choice. Tasks that are context-free, parallelizable, and well-scoped get delegated. Tasks that depend on conversation history, require multi-step reasoning across the session, or touch files currently being edited stay with Claude Code.
- **Failure handling:** On failure, Claude Code either recovers silently (retry, decompose, truncate) or degrades gracefully with a clear, actionable ask to the user. The user never sees raw error output.

## Limitations

- **Cost:** Codex invocations consume ChatGPT/API quota. There is no cost tracking or budget enforcement built into this skill.
- **Timeout:** 120-second soft timeout. Tasks exceeding this are killed and decomposed into subtasks automatically, but very large tasks may need manual scoping.
- **Write safety:** Write operations require clean git state on target files. This is enforced by a pre-check — there is no override.
- **Retry cap:** Maximum 2 automatic retries per invocation. After 2 failures, the user is consulted with full diagnostic context.
- **No streaming:** Output is captured after completion, not streamed. Long-running tasks appear to hang until they finish or timeout.
