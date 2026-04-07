# Source Health Report

> Generated 2026-02-05. Read-only diagnostic — no code changes.

---

## Per-Source Breakdown

### 1. Google PSE

| Field | Value |
|---|---|
| **Status** | Working |
| **Method** | `requests.get()` → Google Custom Search JSON API |
| **Endpoint** | `googleapis.com/customsearch/v1` |
| **Blocking** | None — official paid API |
| **Protection** | None |
| **Expected volume** | ~30 jobs/run (3 pages × 10 results) |
| **Dependencies** | `requests` |
| **Failure mode** | Graceful skip (returns `[]`). 429 on quota exhaustion. |
| **Config gate** | Always on (no flag) |
| **Pipeline phase** | 1a |
| **Dedup authority** | 10 (lowest) |

**Notes:** Stable workhorse. Low volume but finds ATS-hosted jobs across Greenhouse/Lever/Ashby domains. Free tier limited to 100 queries/day; we use 3.

---

### 2. Greenhouse API

| Field | Value |
|---|---|
| **Status** | Working |
| **Method** | `requests.get()` → `boards-api.greenhouse.io/v1/boards/{token}/jobs` |
| **Blocking** | None — official public API |
| **Protection** | None |
| **Expected volume** | Depends on company count in DB. Typically dozens to hundreds. |
| **Dependencies** | `requests` |
| **Failure mode** | Graceful skip per-company. 404 = empty list. |
| **Config gate** | Always on (fetches all `ats_provider='greenhouse'` companies) |
| **Pipeline phase** | 1b |
| **Dedup authority** | 100 (highest) |

**Notes:** Rock-solid. Public API with full job descriptions. Our highest-value source.

---

### 3. Lever API

| Field | Value |
|---|---|
| **Status** | Working |
| **Method** | `requests.get()` → `api.lever.co/v0/postings/{token}` |
| **Blocking** | None — official public API |
| **Protection** | None |
| **Expected volume** | Depends on company count in DB. |
| **Dependencies** | `requests` |
| **Failure mode** | Graceful skip per-company. |
| **Config gate** | Always on |
| **Pipeline phase** | 1c |
| **Dedup authority** | 100 |

**Notes:** Same reliability story as Greenhouse. Clean JSON API.

---

### 4. Ashby

| Field | Value |
|---|---|
| **Status** | Working |
| **Method** | `requests.get()` → `jobs.ashbyhq.com/{token}`, parse `window.__appData` or `__NEXT_DATA__` |
| **Blocking** | None currently |
| **Protection** | None detected (no anti-bot service) |
| **Expected volume** | Depends on company count. |
| **Dependencies** | `requests`, `beautifulsoup4` |
| **Failure mode** | Graceful skip. Falls back through multiple JSON paths. |
| **Config gate** | Always on |
| **Pipeline phase** | 1d |
| **Dedup authority** | 100 |

**Notes:** Technically scraping (no public API), but Ashby boards have no bot protection today. Uses embedded JSON extraction, not HTML parsing — fragile to DOM changes but currently reliable.

---

### 5. Workday API

| Field | Value |
|---|---|
| **Status** | Working |
| **Method** | `requests.post()` → `{company}.wd{N}.myworkdayjobs.com/wday/cxs/{company}/{site}/jobs` |
| **Blocking** | None — semi-official internal API |
| **Protection** | None |
| **Expected volume** | Variable (0-200+ per company) |
| **Dependencies** | `requests` |
| **Failure mode** | Graceful skip. Returns partial results on mid-fetch timeout. |
| **Config gate** | `WORKDAY_ENABLED` (default: `true`) |
| **Pipeline phase** | 1d-2 |
| **Dedup authority** | 100 |

**Notes:** POST-based JSON API. Fast pagination (0.2s delay). Uses longer timeout (15s) due to Workday's slower responses.

---

### 6. BuiltIn Austin

| Field | Value |
|---|---|
| **Status** | Working |
| **Method** | `requests.get()` with Session → `builtinaustin.com/jobs`, parse JSON-LD (`schema.org/JobPosting`) |
| **Blocking** | None currently |
| **Protection** | None detected |
| **Expected volume** | ~20-50 jobs (5 pages) |
| **Dependencies** | `requests`, `beautifulsoup4`, `lxml` |
| **Failure mode** | Graceful skip. Dual parsing: JSON-LD primary, HTML fallback. |
| **Config gate** | `BUILTIN_ENABLED` (default: `true`) |
| **Pipeline phase** | 1e |
| **Dedup authority** | 50 |

**Notes:** High-quality local Austin tech source. JSON-LD structured data makes parsing reliable. Also discovers ATS URLs from apply redirects. Not exported from `__init__.py` but imported directly in `main.py`.

---

### 7. Indeed

| Field | Value |
|---|---|
| **Status** | Partially Working (fragile) |
| **Method** | **Playwright** (async, Firefox headless) → `indeed.com/jobs` |
| **Blocking** | Intermittent. Depends on IP reputation and run timing. |
| **Protection** | **Custom anti-bot** — CAPTCHA challenges, behavioral analysis |
| **Expected volume** | ~192 jobs max (8 queries × 2 pages × ~12/page). Often less due to blocks. |
| **Dependencies** | `playwright` (Firefox), `asyncio` |
| **Failure mode** | Graceful skip. Detects CAPTCHA ("unusual traffic") → stops. Returns whatever was scraped before block. |
| **Config gate** | `ENABLE_INDEED` (hardcoded `True` in main.py — not env var) |
| **Pipeline phase** | 1f |
| **Dedup authority** | **0** (missing from `SOURCE_AUTHORITY` dict — defaults to 0) |

**Anti-bot countermeasures in code:**
- Random User-Agent rotation (5 UAs)
- Random viewport sizes
- Geolocation: Austin, TX
- Human-like scrolling (random distance, random delays)
- Chromium stealth: removes `navigator.webdriver`, spoofs plugins/languages/canvas
- Firefox preferred (less fingerprinted than Chromium)
- 3-6 second random delays between pages

**Notes:** Most complex module in the codebase. The Playwright + stealth approach works sometimes but is inherently unreliable. Indeed is the most aggressive anti-bot site we scrape. The missing `SOURCE_AUTHORITY` entry (defaults to 0) means Indeed jobs always lose during dedup merges — **this is a bug** or at minimum unintentional.

---

### 8. Wellfound (formerly AngelList)

| Field | Value |
|---|---|
| **Status** | **Blocked** |
| **Method** | `requests.get()` with Session + browser-like headers → `wellfound.com/role/l/{role}/{location}`, parse `__NEXT_DATA__` Apollo state |
| **Blocking** | **403 on every request** |
| **Protection** | **DataDome** (advanced AI-based bot detection) |
| **Expected volume** | 0 jobs currently. 10-50 if unblocked. |
| **Dependencies** | `requests`, `beautifulsoup4` |
| **Failure mode** | Graceful. Catches 403, logs to `pipeline_errors`, stops remaining paths, returns `[]`. Pipeline continues. |
| **Config gate** | `WELLFOUND_ENABLED` (default: `true`) |
| **Pipeline phase** | Tier 2 (after all Phase 1 sources) |
| **Dedup authority** | 50 |

**Notes:** The parsing code is thorough (3-tier: Apollo state → direct listings → HTML/JSON-LD fallback) and well-tested (32 unit tests). The problem is purely access — DataDome blocks plain HTTP requests 100% of the time. Unique value: equity ranges and company stage data not available elsewhere. "Founding" roles at early-stage startups are Wellfound-only.

---

### 9. YC / Work at a Startup

| Field | Value |
|---|---|
| **Status** | Working |
| **Method** | `requests.post()` → Algolia API (`45BWZJ1SGC-dsn.algolia.net`), then `requests.head/get()` to discover careers pages |
| **Blocking** | None — public Algolia API |
| **Protection** | None |
| **Expected volume** | N/A — discovers **companies**, not jobs. ~1-5 new companies per run. |
| **Dependencies** | `requests`, `beautifulsoup4` |
| **Failure mode** | Graceful. Returns empty stats on API failure. Has weekly staleness check (only runs if >7 days stale). |
| **Config gate** | `YC_DISCOVERY_ENABLED` (default: `true`) |
| **Pipeline phase** | Tier 2 (1g) |
| **Dedup authority** | N/A (company source, not job source) |

**Notes:** Indirect value — discovers YC companies → adds them to companies table → their jobs get fetched via Greenhouse/Lever/Ashby on subsequent runs. Uses publicly exposed Algolia API key from YC's website. Staleness mechanism prevents unnecessary API calls.

---

## Cross-Source Analysis

### Sources grouped by blocking mechanism

| Anti-Bot System | Sources | Current Impact |
|---|---|---|
| **None (official API)** | Google PSE, Greenhouse, Lever, Workday, YC/Algolia | All working fine |
| **None (unprotected scrape)** | Ashby, BuiltIn Austin | Working today, could break anytime |
| **DataDome** | **Wellfound** | Fully blocked (403) |
| **Custom bot detection** | **Indeed** | Partially working (Playwright helps, still intermittent) |

### Sources grouped by infrastructure dependency

| Infrastructure | Sources |
|---|---|
| **`requests` only** | Google PSE, Greenhouse, Lever, Workday, YC, Wellfound (blocked) |
| **`requests` + `beautifulsoup4`** | Ashby, BuiltIn Austin, Wellfound (blocked), YC |
| **Playwright (browser automation)** | Indeed |

### What single investments would unblock

| Investment | Unblocks | Already covers |
|---|---|---|
| **Playwright + stealth plugin** | Wellfound, improves Indeed reliability | Indeed (already uses Playwright) |
| **Residential proxy** | Wellfound (maybe), Indeed (maybe) | Nothing currently |
| **ScrapFly / Bright Data** | Wellfound (high confidence), Indeed (high confidence) | Nothing currently |

### Sources to leave alone (working well)

- **Greenhouse, Lever, Workday** — official APIs, no reason to touch
- **Google PSE** — official API, stable
- **YC/Algolia** — public API, staleness-gated, efficient
- **BuiltIn Austin** — JSON-LD parsing is clean; low risk of breakage
- **Ashby** — working but keep an eye on it (scraping, no API)

---

## Cost/Complexity Matrix

| Approach | Cost | Sources Covered | Additional Sources Unlocked |
|---|---|---|---|
| **Plain `requests`** (current) | $0 | PSE, Greenhouse, Lever, Ashby, Workday, BuiltIn, YC | — |
| **Playwright (current for Indeed)** | $0 (already installed) | Indeed (intermittent) | — |
| **Playwright for Wellfound** | ~2 hours dev | — | **Wellfound** (likely, DataDome JS challenge solvable) |
| **`playwright-stealth` plugin** | ~1 hour dev | — | Improves Indeed + Wellfound reliability |
| **Proxy service (ScrapFly/Bright Data)** | ~$30-50/month | — | **Wellfound** (high confidence), **Indeed** (high confidence) |
| **Undetected-chromedriver** | ~2 hours dev | — | Maybe Wellfound, maybe Indeed |

---

## Recommendations (opinionated)

### Do now (high ROI, low effort)
1. **Add `'indeed': 25` to `SOURCE_AUTHORITY`** in `deduplication.py`. Currently defaults to 0, meaning Indeed jobs always lose in merges. Should be between aggregators (10) and niche boards (50).

### Do soon (medium effort, meaningful value)
2. **Add Playwright fallback to Wellfound.** The parsing code is already excellent — the only problem is getting the HTML. Indeed already proves Playwright works in this codebase. Reuse the same stealth patterns from `indeed.py` (viewport randomization, UA rotation, human-like delays). DataDome's JS challenge is solvable by a real browser engine.

3. **Add `playwright-stealth` or equivalent** to the Indeed module. The hand-rolled stealth in `indeed.py` is good but `playwright-stealth` (or `playwright-extra`) handles edge cases like `navigator.webdriver` more comprehensively.

### Deprioritize (low ROI or high cost)
4. **Proxy services.** At one run per day from one IP, a proxy is overkill. Playwright + stealth should be sufficient. Revisit only if Playwright gets blocked too.

5. **Ashby protection.** No evidence they're adding bot protection. Monitor but don't pre-invest.

---

## Bugs Found

1. **Indeed missing from `SOURCE_AUTHORITY`** (`src/processing/deduplication.py:16-27`). Indeed jobs get authority 0, always losing in dedup merges. Fix: add `'indeed': 25`.

2. **`ENABLE_INDEED` is hardcoded** (`src/main.py`), not an env var like other source flags. Minor inconsistency.

---

## Files referenced
- `src/main.py` — pipeline orchestration, all source wiring
- `src/config.py` — feature flags for each source
- `src/discovery/google_pse.py` — Google PSE
- `src/discovery/greenhouse.py` — Greenhouse API
- `src/discovery/lever.py` — Lever API
- `src/discovery/ashby.py` — Ashby scraper
- `src/discovery/workday.py` — Workday API
- `src/discovery/builtin.py` — BuiltIn Austin
- `src/discovery/indeed.py` — Indeed Playwright scraper
- `src/discovery/wellfound.py` — Wellfound (blocked)
- `src/discovery/yc_companies.py` — YC company discovery
- `src/processing/deduplication.py` — source authority rankings
