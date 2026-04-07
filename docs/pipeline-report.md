# Job Ingest Pipeline Report

_Generated: 2026-02-05_

## Pipeline Architecture

The pipeline runs in **6 sequential phases** with a 20-minute global timeout, orchestrated by `src/main.py`:

**Discovery → Token Extraction → Deduplication → Title Filtering → Storage → LLM Scoring**

---

## Sources (4 active, 3 dormant)

### Active Sources

| Source | Method | How it works |
|--------|--------|-------------|
| **Google PSE** | REST API | Searches ATS domains (Greenhouse/Lever/Ashby) for "Strategy", "BizOps", "Chief of Staff" etc. Free tier = 100 queries/day, 30 results max. Authority: 10 (lowest) |
| **Greenhouse** | REST API | Hits `boards-api.greenhouse.io/v1/boards/{token}/jobs` per tracked company. Returns full HTML descriptions, salary, department. 0.5s rate limit. Authority: 100 |
| **Lever** | REST API | Hits `api.lever.co/v0/postings/{token}` per company. Returns salary, team, remote flag. 0.5s rate limit. Authority: 100 |
| **Ashby** | HTML scraping | Scrapes `jobs.ashbyhq.com/{token}`, extracts embedded `__appData` JSON. Multiple fallback paths for different page structures. 0.5s rate limit. Authority: 100 |

### Dormant / Not Wired into main.py

| Source | Status |
|--------|--------|
| **Indeed** | Full Playwright scraper with anti-detection (Firefox, randomized UA, stealth scripts, CAPTCHA detection). Not called in `main.py`. |
| **Workday** | POST-based pagination API. Implemented but not wired in. |
| **BuiltIn Austin** | HTML + JSON-LD scraper. Company discovery tool exists but not integrated. |

---

## Filtering Funnel

After discovery, jobs go through an aggressive **two-pass title filter** (`src/processing/filters.py`):

1. **Location filter** — Austin/Texas/Remote only (rejects non-US remote)
2. **Title exclusion** — Removes 60+ bad titles (engineer, sales, recruiter, nurse, etc.)
3. **Title inclusion** — Requires good keywords (strategy, operations, bizops, chief of staff, etc.)

This produces a ~97% reduction (e.g., 1,317 → 43 jobs in a test run).

---

## Quantitative Performance (Live Data)

### Per-Source Volume (all time)

| Source | Raw Jobs | Share |
|--------|----------|-------|
| Greenhouse | 43,395 | 72.8% |
| Ashby | 11,292 | 18.9% |
| Lever | 4,937 | 8.3% |
| **Total** | **59,624** | |

Greenhouse dominates — nearly 3 out of 4 raw jobs come from it. Google PSE isn't stored as raw_jobs (it feeds into the same ATS URLs that get attributed to the direct APIs).

### Recent Runs

| When (UTC) | Duration | Discovered | New | Scored |
|------------|----------|------------|-----|--------|
| Feb 5, 07:14 | 1m 17s | 8,521 | 0 | 49 |
| Feb 5, 07:10 | 1m 7s | 8,613 | 0 | 0 |
| Feb 5, 07:07 | 1m 1s | 8,613 | 0 | 0 |
| Feb 5, 06:58 | 54s | 7,142 | 0 | 0 |
| Feb 5, 01:59 | 9m 54s | 3,558 | 0 | 50 |
| Feb 5, 00:57 | 8m 14s | 3,558 | 0 | 50 |
| Feb 4, 22:44 | 1h 27m | 2,002 | 0 | 100 |

Discovery volume is growing (1,908 → 8,521 as more companies get tracked — now 226 total). But **jobs_new = 0** across all runs — the pipeline is re-fetching the same jobs and deduplication correctly catches them.

### Scoring Funnel (830 canonical jobs)

| Fit Category | Count | % of Scored |
|-------------|-------|-------------|
| Exclude | 582 | 92.1% |
| Low | 22 | 3.5% |
| Medium | 20 | 3.2% |
| **High** | **8** | **1.3%** |
| Unscored | 198 | — |

Only **4.4%** of scored jobs pass the "medium or better" bar (28 of 632).

---

## Key Observations

1. **No new jobs being found** — `jobs_new` is consistently 0. The 226 tracked companies' job boards are fully indexed. Growth requires either adding new companies or activating the dormant sources (Indeed, Workday, BuiltIn).
2. **Stale "running" entries** — 7 runs stuck as "running" (likely crashed without calling `fail_pipeline_run()`). Could use a cleanup job or startup check.
3. **High dedup ratio** — 59,624 raw → 830 canonical (72:1). Expected since the same companies are re-scraped each run.
4. **198 unscored jobs remain** — scoring is progressing at ~50/run but hasn't caught up yet.
5. **Discovery is fast** — recent runs complete in ~1 minute when scoring is minimal. The 1h27m outlier was likely a long scoring batch.
