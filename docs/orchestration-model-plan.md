# Claude Code + Codex Orchestration Model

## Overview

This document describes the multi-agent orchestration framework for coordinating Claude Code and OpenAI Codex CLI. Claude Code operates as the primary agent (Conductor mode), escalating to Orchestrator-Worker mode when the SCOPE test passes.

**Changes implemented:**
- `CLAUDE.md` — `## Codex Delegation` section contains the SCOPE test (decision logic), proactive suggestion rules, decomposition triggers, and project-specific patterns. Always loaded so Claude Code can proactively evaluate delegation opportunities.
- `SKILL.md` — `## Execution Protocol` section contains coordination protocol, swarm mode decomposition, model heuristic, and cost/safety notes. Loaded on-demand when Codex skill is invoked.

**Design principle:** CLAUDE.md = WHEN to delegate (always loaded). SKILL.md = HOW to delegate (loaded on-demand).

## Operating Models

| Model | How It Works | Risk Profile | When to Use |
|-------|-------------|--------------|-------------|
| **Conductor** | Human drives one agent interactively, tight feedback loop | Low risk, low parallelism | Default mode. Debugging, iterative work, anything needing judgment. |
| **Sequential Pipeline** | Agent A → Agent B → Agent C in fixed order | Low risk, no parallelism, early failures propagate | Dependent workflows (like Railway pipeline segments). |
| **Parallel Workers** | Multiple agents work independently on same input | Medium risk — merge conflicts, resource contention | Independent tests, parallel code reviews. |
| **Orchestrator-Worker** | One agent decomposes, delegates, synthesizes | Medium risk — requires good decomposition | Large features with clean seams (SCOPE test passes). |
| **Adaptive/Swarm** | Dynamic task ledger, agents self-organize | High risk — hard to control, unpredictable | Not recommended for this project's scale. |

**Active configuration: Conductor + Orchestrator-Worker hybrid.**

## The SCOPE Test

Fast gate: trivial tasks (<1 min) or conversation-coupled tasks → inline immediately, skip SCOPE.

| Criterion | Question |
|-----------|----------|
| **S**elf-contained | Can the task be fully described without conversation context? |
| **C**lear acceptance | Is success verifiable (tests pass, lint clean, diff matches spec)? |
| **O**rthogonal | Different files AND different contracts/interfaces than current work? |
| **P**arallel-worthy | Read-only ≥3 min or write ≥5 min inline? Can Claude Code work on something else? |

All 4 pass → suggest delegation. Any fail → inline.

## Risk Analysis

| Risk | Severity | Mitigation |
|------|----------|------------|
| Merge conflicts (both agents edit same file) | High | SCOPE "Orthogonal" criterion + write-conflict pre-check |
| Semantic coupling (shared interfaces changed in parallel) | High | Broadened "Orthogonal" to include contract coupling |
| Context loss (Codex can't see conversation) | Medium | SCOPE "Self-contained" criterion + detailed prompts |
| Silent failures (exit 0 but wrong output) | Medium | Post-invocation checklist + test validation + rollback step |
| Secret leakage in prompts | Medium | Security note: never include secrets in Codex prompts |
| Cost overrun | Low | Time thresholds (3/5 min) + cost awareness |
| Timeout on large tasks | Medium | Decomposition + 500-line split guidance |
| Stale results (old file state) | Low | Pre-check ensures clean git state |

## Scenario Validation

### Single-task scenarios

| Task | Expected | Why |
|------|----------|-----|
| "Write 80 unit tests for token_extractor.py" | **Delegate** | S: yes, C: tests pass, O: tests/ vs src/, P: >5 min |
| "Fix the null pointer we've been debugging" | **Inline** | S: fails (needs conversation context) |
| "Review last commit for SQL injection" | **Delegate (read-only)** | S: yes, C: report, O: read-only, P: >3 min |
| "Add a console.log to debug this" | **Inline** | Fast gate: trivial (<1 min) |
| "Refactor filters.py while I also edit filters.py" | **Inline** | O: fails (same file) |
| "Generate Supabase migration for new column" | **Inline (draft OK as read-only)** | Applying requires sequencing |
| "Write dashboard component tests" | **Delegate** | S: yes, C: tests pass, O: dashboard/ isolated, P: >5 min |
| "Update shared Supabase types used by both Python and TS" | **Inline** | O: fails (shared contract) |

### Decomposition scenarios

| Task | Pattern | Assignment | Notes |
|------|---------|-----------|-------|
| New ATS provider + tests | By layer (sequential) | Claude: interface + sample payloads. Codex A: implement. Then Codex B: tests. | Tests depend on implementation — sequential. |
| Refactor modules to base class | By module (reference-first) | Claude: base class + migrate ONE module. Codex A+B: migrate remaining by analogy. | Interface alone insufficient — provide migrated example. |
| Analytics page + API | By layer (contract-first) | Claude: shared types. Codex A: API route. Codex B: React page. Claude: wiring. | Both agents code against shared contract. |
| Tests for 4 untested modules | Parallel tests (2 agents) | Codex A: 2 test files. Codex B: 2 test files. Claude: review + run suite. | Must not modify shared conftest.py. |
| Security review of src/ | By module (read-only) | Codex A+B: review module groups. Claude: cross-cutting data-flow analysis. | Siloed reviews miss cross-boundary chains. |
| Error handling for all API routes | By feature slice | Claude: define pattern + allowed overrides. Codex A+B: apply to route groups. | Allow justified deviations from pattern. |

## Codex Review Improvements Incorporated

1. **Rollback step** — Added step 6 to Coordination Protocol for reverting Codex-touched files
2. **Semantic coupling** — Broadened "Orthogonal" criterion beyond file-level to include shared contracts/interfaces/types
3. **Security risk** — Added explicit rule: never include secrets in Codex prompts
4. **Softer migration rule** — Contract-first decomposition now includes "migrate one reference module as example" pattern
5. **Scenario-based verification** — Added swarm decomposition scenarios with agent assignments and notes
