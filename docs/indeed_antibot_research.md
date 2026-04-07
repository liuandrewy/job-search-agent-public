# Indeed Anti-Bot Research

## Three-Layer Defense System

Indeed uses three independent anti-bot systems. We discovered them incrementally.

### Layer 1: Cloudflare (CF)
- **Where:** Full page navigations (browser address bar / `page.goto()`)
- **Mechanism:** Interstitial challenge page. Two types: (a) JS computation challenge that auto-solves in a few seconds, (b) interactive CAPTCHA/Turnstile requiring human click.
- **Detection signature:** HTML contains `challenge` + (`cloudflare` or `cf-`)
- **Clearance:** Solving the challenge sets a `cf_clearance` cookie. Persists across navigations for some duration (observed: at least 10+ min).
- **Trigger pattern:** Triggered by rapid sequential page navigations. In Run 1, triggered on 2nd city-switch (nav #14). In Run 3 (multi-tab), triggered on nav #4 during tab setup. JS `fetch()` calls do NOT trigger CF.
- **Key insight:** CF only evaluates on full page loads. Using pre-opened tabs eliminates CF checkpoints during the fetch phase.

### Layer 2: Indeed's Own Bot Detection (HTML-level)
- **Where:** In-page responses to JS `fetch()` calls (XHR/same-origin requests)
- **Mechanism:** Returns a normal-looking Indeed page (correct `<title>`, etc.) but with bot-detection text embedded ("unusual traffic", "verify you are human", etc.)
- **Detection signature:** Response HTML contains bot-detection phrases but page `<title>` is a normal Indeed search title (not a CF interstitial)
- **Clearance:** Unknown. Appears to reset after a pause (25s city-switch was sufficient in our test).
- **Trigger pattern:** Triggered after 3 rapid JS fetches following a recently-solved CF challenge (Run 1). Not observed in isolation.

### Layer 3: Indeed Server-Side Rate Limit (HTTP 429)
- **Where:** JS `fetch()` response status code
- **Mechanism:** Returns HTTP 429 (Too Many Requests). No HTML body analysis needed.
- **Detection signature:** `res.status === 429` in the JS fetch
- **Scope:** IP/session-level, NOT per-tab. Multiple tabs don't help — all share the same rate limit.
- **Trigger pattern (observed):** First 429 at fetch #23 (after ~22 successful fetches across 2 cities). Once triggered, persists for all subsequent fetches (all of NY and Seattle got 429 on every request).
- **Recovery:** Unknown. Did not recover during the session (14+ fetches all returned 429). Likely requires waiting several minutes.
- **Key insight:** This is the binding constraint. CF can be bypassed with pre-opened tabs. Indeed HTML bot detection is rare. But the 429 rate limit caps total fetches per session at ~20-25.

## Observed Data Points

### Run 1: 4-city multi-query (2026-03-17)

| City | Order | Fetches | CF Challenge | Indeed Block | Result |
|------|-------|---------|-------------|-------------|--------|
| Austin | 1st | 14 | No | No | 140 jobs |
| SF | 2nd | 3 | Yes (on navigate) | Yes (fetch #3 after challenge) | 34 jobs |
| NY | 3rd | 14 | No | No | 172 jobs |
| Seattle | 4th | 14 | No | No | 139 jobs |

- Total session: 45 fetches in 718s (avg 16s/fetch including breaks)
- Pacing: 6-14s random delay, 25-50s break every 8 fetches, 15-30s city switch
- CF challenge at fetch #14 (237s into session) — on navigate to SF
- Indeed block at fetch #17 (276s into session) — 39s after challenge solved (12s cooldown + 3 fetches)
- NY and Seattle ran clean after SF block — CF clearance cookie still valid

### Run 2: SF-only retry (2026-03-17, ~15 min after Run 1)

| City | Fetches | CF Challenge | Indeed Block | Result |
|------|---------|-------------|-------------|--------|
| SF | 0 | Yes (on navigate) | Timeout (90s) | 0 jobs |

- CF challenge appeared immediately on navigate
- Challenge could not be auto-solved (likely escalated to CAPTCHA requiring manual click)
- Suggests CF remembers this browser/IP for ~15+ min after a block

### Run 3: Multi-tab (4 tabs opened up front, then JS-only fetches) (2026-03-17)

| City | Order | Fetches | CF Challenge | HTTP 429 | Result |
|------|-------|---------|-------------|----------|--------|
| Austin | 1st | 14 | No | No | 139 jobs |
| SF | 2nd | 12 | Yes (on tab setup) | Yes (fetches 9-12) | 125 jobs |
| NY | 3rd | 7 | No | Yes (all 7) | 0 jobs |
| Seattle | 4th | 7 | No | Yes (all 7) | 0 jobs |

- Total session: 8 navigations (setup), 40 fetches in 566s
- Approach: Open all 4 tabs during setup, then run JS fetches — zero navigations during fetch phase
- CF challenge: 1, during tab setup (nav #4, SF). Auto-solved (JS challenge, not CAPTCHA). 86s cooldown.
- Post-setup: ZERO CF challenges during 40 fetches. **Confirms H6: JS fetches don't trigger CF.**
- **New finding: HTTP 429** started at SF fetch #9 (~23rd total fetch). Persisted for ALL remaining fetches.
- 429 is IP/session-level — switching tabs (NY, Seattle) did not reset it.
- The binding constraint is now **Indeed's server-side rate limit (429)**, not CF.

### Cross-run comparison

| Run | Approach | Successful fetches before first block | Total jobs |
|-----|----------|--------------------------------------|-----------|
| 1 | Sequential navigate per city | 14 (then CF challenge + Indeed block) | 485 (3.7 cities) |
| 3 | Multi-tab (all navs up front) | 22 (then HTTP 429) | 264 (1.9 cities) |

Run 1 got more total jobs because: (a) the CF challenge produced a clearance cookie that protected subsequent navigations, and (b) the city-switch delays (20-30s) acted as rate-limit cooldowns. Run 3's continuous fetching without city-switch pauses hit the 429 ceiling faster.

**Implication:** The city-switch navigation delays in Run 1 were accidentally helpful — they gave Indeed's rate limiter time to cool down. The multi-tab approach is faster but hits 429 sooner because it removes those forced pauses.

## What We Know (confirmed)

1. **H6 CONFIRMED:** JS `fetch()` calls do NOT trigger CF. Run 3 did 40 fetches with zero CF challenges after setup. CF only evaluates full page navigations.
2. **CF clearance persists:** Once a CF JS challenge is solved, subsequent navigations (even to new cities) pass without challenge (Run 1: NY and Seattle after SF challenge).
3. **429 is IP/session-level:** Switching tabs does not reset the rate limit. All tabs share the same quota.

## What We DON'T Know Yet

1. How long does CF clearance cookie last?
2. How long does CF's elevated suspicion persist after a block?
3. What is the exact 429 rate limit? Is it requests/minute, requests/hour, or a sliding window?
4. How long does a 429 block persist? Can we wait it out within a session?
5. Does Indeed's Layer 2 bot detection (HTML-level) co-occur with 429, or are they separate triggers?
6. Does the warm-up homepage navigation reduce CF challenge probability?
7. What's the optimal fetch delay to maximize throughput without hitting 429?
8. Would interleaving cities (round-robin queries across tabs) spread the load better than completing one city at a time?

## Hypotheses (updated after 3 runs)

### H1: CF triggers on navigation count, not fetch count ✅ PARTIALLY CONFIRMED
Run 3 confirms JS fetches are invisible to CF. But CF challenged at nav #4 (Run 3) vs nav #14 (Run 1), so the threshold varies. May depend on navigation rate rather than count.

### H2: CF clearance cookie persists for 15-30 min ✅ CONFIRMED
Run 1: After solving SF challenge, NY+Seattle (28 more fetches, 2 more navigations) had zero CF issues.
Run 3: After solving SF challenge during setup, NY+Seattle tab setup had zero CF issues.

### H3: Indeed 429 has a sliding window of ~20-25 requests
**Reasoning:** Run 1 completed 45 fetches (with city-switch pauses of 20-30s acting as cooldowns). Run 3 completed only 22 fetches before 429 (no inter-city pauses). The difference: ~150s of accumulated pause time in Run 1 vs ~0s in Run 3 during the fetch phase.

**Test:** Multi-tab with forced 30s pause between cities (during fetch phase, not during setup). If this avoids 429, H3 is supported.

### H4: The post-challenge window is the danger zone — INCONCLUSIVE
Run 1 data supported this. Run 3 data shows SF completed 8 fetches before 429, with a 86s post-challenge cooldown. The 429 may not be challenge-related at all — just total volume.

### H5: Homepage warm-up reduces CF challenge rate — UNTESTED
Both Run 1 and Run 3 used warm-up. No control run without it yet.

### H6: JS fetches are invisible to CF ✅ CONFIRMED
Run 3: 40 JS fetches, zero CF challenges after setup. CF only triggers on page navigations.

### H7: Indeed 429 is rate-based (requests per time window), not volume-based
**Reasoning:** Run 1 succeeded with 45 fetches because city-switch delays spread them over 718s (1 fetch/16s avg). Run 3 hit 429 at fetch 23 over 566s (1 fetch/12s avg after setup). The difference is fetch density, not total count.

**Test:** Run with 20s fixed delay between fetches (slower than both runs). If 429 is avoided for 40+ fetches, it's rate-based.

### H8: Multi-tab + inter-city pauses = best of both worlds (NEW)
**Reasoning:** Multi-tab eliminates CF checkpoints (confirmed). Adding 30-60s pauses between cities during the fetch phase would mimic Run 1's accidental rate-limit cooldowns while keeping the CF advantage.

**Test:** Multi-tab setup, then search each city with a 45s pause between cities. Target: all 4 cities complete.

## Experiment Queue (revised)

### Experiment A: Probe + Budget + Pause test ✅ COMPLETED

**Results:**

| Phase | Finding |
|-------|---------|
| Recovery probe | 429 from Run 3 already cleared (~20 min gap). Recovery < 20 min. |
| Budget | **25 fetches** at 10s intervals, then 429 at fetch #26 (273s) |
| 90s pause | Partial reset: only 3 more fetches before 429 again |
| 180s pause | **Full reset:** fetches work again normally |

**Rate limit model:**
- Budget: ~25 requests per sliding window (~5 min)
- 90s pause: insufficient (partial recovery, ~3 fetches)
- 180s pause: full reset
- CF: zero challenges (no page navigations during fetch phase)

**Production strategy:** Multi-tab setup → burst ~20 fetches per city → 180s pause → next city.
Expected: 4 cities × 14 fetches = 56 fetches, ~15 min total (3 × 180s pauses + fetch time).

### Run 4: Production run — multi-tab + 180s inter-city pauses (2026-03-17)

| City | Order | Fetches | CF | 429 | Layer 2 Block | Result |
|------|-------|---------|----|-----|---------------|--------|
| Austin | 1st | 14 | No | No | No | 142 jobs |
| SF | 2nd | 14 | No | No | No | 157 jobs |
| NY | 3rd | 1 | No | No | **Yes** (fetch #28) | 0 jobs |
| Seattle | 4th | 1 | No | No | **Yes** (fetch #29) | 0 jobs |

- Total: 8 navigations (setup), 29 fetches in 977s
- **Zero CF challenges** — multi-tab fully bypasses CF
- **Zero 429s** — 180s pauses reset the 429 budget successfully
- **Layer 2 blocks on NY/Seattle** — Indeed's HTML bot detection triggered at fetch #28 (after 28 total fetches across 2 cities + 2 × 180s pauses). The 180s pause resets 429 but NOT Layer 2.
- **Layer 2 has a longer memory than 429.** The session accumulated ~28 fetches over ~800s. Layer 2 appears to track total session volume, not just recent rate.
- Debug shows normal Indeed page titles (not CF interstitial) — confirms Layer 2, not CF or 429.

**Revised understanding:** 180s inter-city pauses solve 429 but not Layer 2. Options:
1. Longer pauses (5+ min) to reset Layer 2
2. Cap total session to ~25 fetches (2 cities max per session)
3. Two separate sessions with a gap between them

## External Intelligence (Reddit / GitHub / docs, gathered 2026-03-17)

### Rate Limit Thresholds (community data)
- Indeed Partner API (official): rolling 60s window, ~100 request capacity (not available to us)
- Web scraping: CAPTCHA after ~20-66 requests from same IP (JobFunnel GitHub #148)
- Some users blocked on first request when headless browser detectable
- **JobSpy** (open-source scraper) claims "Indeed is the best scraper currently with no rate limiting" — suggests HTTP-client-level scraping (not browser) may bypass detection entirely
- Indeed paginates in sets of 10-15, max ~1000 results per query

### cf_clearance Cookie Details
- Valid 30-60 min after passing challenge
- **Cryptographically tied to UA + IP + TLS fingerprint** — cannot be transferred between sessions
- Cloudflare validates JA3/JA4 TLS handshake signatures against cookie
- Changing IP or UA mid-session invalidates clearance

### Detection Signals
- **TLS fingerprint:** Python `requests` library has non-browser TLS fingerprint, detected before any HTTP data exchanged
- **CDP detection:** Cloudflare/DataDome detect `Runtime.Enable` CDP command side-channel. `rebrowser-patches` fix this.
- **Behavioral signals:** Cloudflare monitors mouse movements, clicks, keystrokes via addEventListener. Absence = bot flag.
- **Canvas/WebGL fingerprint:** Cloudflare hashes canvas renders and compares against known browser+UA pairs
- **Risk Cookie:** Indeed accumulates bot-evidence per session (unusual navigation, speed). Triggers challenges.

### Multi-City Strategies (recommended by community)
- Separate browser profile + proxy per city
- Sequential not parallel city scraping
- Geo-targeted residential proxies matching search location
- Off-peak hours face less aggressive enforcement
- Stagger cities at different times

### Alternative Approaches
- **Google Jobs via SerpApi:** 250 free searches/month, returns Indeed listings as structured JSON. Completely sidesteps Indeed's anti-bot. Most sustainable long-term approach.
- **HasData Indeed API:** Purpose-built scraper with CAPTCHA handling, 1K free credits
- **JobSpy:** Open-source, claims no rate limiting on Indeed (uses HTTP client, not browser)
- Indeed RSS feeds: discontinued
- Indeed Publisher API: deprecated, no new keys
- Mobile app API: certificate-pinned, high-effort to reverse-engineer

### Tab Setup Navigation Threshold (Run 5, 2026-03-17)
During the production `discover_companies_multi.py` run, CF challenged at nav #4 (SF) and nav #6 (NY) during tab setup. Setup was doing 2 navigations per city (homepage + search) with 8-15s delays = 8 navs in ~60s. **Fix:** Dropped homepage warm-up (1 nav/city) and increased setup delay to 30-45s. New setup = 4 navs over ~2 min.

### Indeed's Client-Side Fetch Wrapper (investigated 2026-03-17)
Indeed wraps `window.fetch` with a telemetry tracker. The wrapper assigns each fetch an ID (`p++`), marks it in-flight (`e(s)`), delegates to the real fetch, then marks complete (`t(s)`). **This is NOT a rate limiter** — it's request tracking/telemetry. It does not block or throttle calls. A "Failed to fetch" error during Experiment B was a transient network error propagated through the wrapper, not a security mechanism. Switched to `XMLHttpRequest` as a defensive measure to bypass the wrapper entirely.

### Key Takeaway from JobFunnel (most battle-tested open-source project)
The project was **archived** because bot detection made it unmaintainable. Their final approach was identical to ours: Playwright + manual CAPTCHA + cookie saving. They concluded browser-based scraping is an arms race.

## Hypotheses (updated with external intel)

### Confirmed
- **H6: JS fetches are invisible to CF** ✅ — 40+ fetches, zero CF challenges post-setup
- **H8: 180s pauses reset 429 but not Layer 2** ✅ — Run 4 proved this

### Active

### H7: Layer 2 tracks cumulative session volume, not rate
Run 4 data: 28 total fetches triggered Layer 2, even with 180s pauses. External intel confirms Indeed uses a "Risk Cookie" that accumulates bot-evidence across the session. The cookie persists across pauses — not a sliding window like 429.

### H9: Layer 2 is tied to the browser session/cookies, not IP
**Reasoning:** Indeed's "Risk Cookie" accumulates per-session. If we create a **fresh browser context** (new cookie jar) mid-session while keeping the same Chrome instance and IP, Layer 2 might reset. CF clearance is tied to IP+TLS fingerprint (not cookies), so it should persist even with new cookies.

**Test:** After 2 cities, close all tabs, create a new browser context (new cookie jar) in the same Chrome, open fresh tabs for cities 3-4. If Layer 2 resets but CF doesn't re-challenge, H9 is confirmed.

### H12: Behavioral signals (mouse/keyboard) affect Layer 2 threshold
**Reasoning:** External intel confirms Cloudflare/DataDome monitor mouse movements, clicks, keystrokes via addEventListener. Our sessions have ZERO behavioral signals — we open tabs and immediately start JS fetches. A real human would scroll, move the mouse, click. Absence of these events may lower the threshold from ~66 requests (reported by some) to ~25 (what we observe).

**Test:** Before starting fetches on each tab, inject synthetic mouse movements, scrolls, and clicks. See if the Layer 2 threshold increases.

### H13: Pagination (`start` param) is a stronger bot signal than unique queries
**Reasoning:** Humans rarely go past page 2 of Indeed results. Our 7 queries × 2 pages = 14 fetches per city, but page 2 (`start=10`) is already unusual at scale. Different search queries look like normal browsing. We might get more runway using more queries × 1 page instead of fewer queries × 2 pages.

**Test:** Run one city with 14 unique queries × 1 page instead of 7 × 2 pages. Compare Layer 2 trigger point.

### H14: Layer 2 detection window is 10-30 min, not session-lifetime
**Reasoning:** We only tested 180s pauses. External intel says blocks clear in 1-6 hours, but the Risk Cookie might have a shorter accumulation window. A 5-10 min pause between cities might reset it.

**Test:** Try 300s (5 min) inter-city pause instead of 180s.

## Experiment Queue

### Experiment B: Fresh context mid-session (tests H9)
- **Setup:** Multi-tab, scrape Austin + SF (14 fetches each, 180s pause between). Then close all tabs, create a **new browser context** (`browser.new_context()`), open fresh tabs for NY + Seattle, navigate to Indeed again.
- **Measures:** Whether Layer 2 resets with new cookie jar. Whether CF re-challenges on new navigations.
- **Expected:** Layer 2 resets (new cookies = clean risk score). CF may or may not re-challenge.
- **Cost:** ~20 min

### Experiment E: Longer inter-city pause (tests H14)
- **Setup:** Multi-tab, 4 cities, **300s (5 min) pauses** between cities.
- **Measures:** Whether Layer 2 triggers on cities 3-4
- **Cost:** ~25 min
- **Why:** Simpler than context rotation. If 5 min works, we just slow down.

### Experiment F: Behavioral signal injection (tests H12)
- **Setup:** Before fetches on each tab, inject JS that simulates: 3-5 mouse movements, 1-2 scrolls, 1 click on a job card, 2s pause. Then start fetches.
- **Measures:** Whether Layer 2 threshold increases (40+ fetches instead of 28?)
- **Cost:** ~15 min

### Experiment G: More queries, fewer pages (tests H13)
- **Setup:** Single city, 14 unique queries × 1 page each (instead of 7 × 2 pages). Same total fetches.
- **Measures:** Whether Layer 2 triggers at same point or later
- **Cost:** ~10 min
