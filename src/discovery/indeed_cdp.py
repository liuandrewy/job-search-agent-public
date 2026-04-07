"""Indeed scraping via Chrome DevTools Protocol.

Provides IndeedCDPSession — a context manager that connects to the shared
JobSearchBot Chrome instance via CDP and runs JS-based searches on the
Indeed domain.  Bypasses Cloudflare because the JS runs inside a real Chrome.

The Chrome instance is managed by src.utils.chrome_cdp (detached process,
survives Python exit).

Anti-detection strategy:
- Open one tab per city up front, so all city navigations happen during setup
- All searches run as in-page JS fetch() — no further page navigations
- CF only evaluates on page navigations, so post-setup fetches are invisible
- Random delays with jitter between fetches (human-like timing)
- Breaks after every N fetches
- Detailed CF/Indeed telemetry for tuning

Shared by:
    scripts/indeed_cdp_scrape.py   (standalone job scraper)
    scripts/discover_companies_multi.py  (company discovery)

Usage:
    with IndeedCDPSession() as session:
        # Single city
        jobs = session.search_all(["strategy operations"], "Austin, TX")

        # Multi-city (opens tabs up front, no mid-session navigations)
        results = session.search_all_cities(
            queries=["strategy operations", "chief of staff"],
            cities=[("Austin, TX", "austin"), ("San Francisco, CA", "sf")],
        )
"""

import json
import os
import random
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from ..utils.chrome_cdp import ensure_chrome_cdp, is_cdp_ready, CDP_PORT
from ..utils.logging_config import get_logger

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Rate limiting config
# ---------------------------------------------------------------------------

DELAY_MIN = 6.0
DELAY_MAX = 14.0

BREAK_EVERY_N = 8
BREAK_MIN = 25.0
BREAK_MAX = 50.0

# Delay between opening city tabs during setup.
# Must be long enough to avoid CF challenges on rapid navigations.
# CF triggered at nav #4 with 8-15s delays (2 navs/tab × 4 tabs = 8 navs).
# With 1 nav/tab and 30-45s delays, we stay under CF's threshold.
TAB_SETUP_MIN = 30.0
TAB_SETUP_MAX = 45.0

# ---------------------------------------------------------------------------
# CF/Indeed telemetry
# ---------------------------------------------------------------------------


@dataclass
class CFTelemetry:
    """Tracks Cloudflare and Indeed anti-bot events."""
    session_start: float = 0.0
    total_fetches: int = 0
    total_navigations: int = 0
    challenges: List[Dict] = field(default_factory=list)
    blocks: List[Dict] = field(default_factory=list)

    def log_challenge(self, trigger: str, context: str = ""):
        elapsed = time.time() - self.session_start
        entry = {
            'trigger': trigger,
            'elapsed_s': round(elapsed, 1),
            'fetches_so_far': self.total_fetches,
            'navigations_so_far': self.total_navigations,
            'context': context,
            'time': time.strftime('%H:%M:%S'),
        }
        self.challenges.append(entry)
        logger.warning("CF CHALLENGE [nav=%d, fetch=%d, %.0fs in]: %s %s",
                        self.total_navigations, self.total_fetches, elapsed,
                        trigger, context)

    def log_block(self, trigger: str, context: str = "", debug: str = ""):
        elapsed = time.time() - self.session_start
        entry = {
            'trigger': trigger,
            'elapsed_s': round(elapsed, 1),
            'fetches_so_far': self.total_fetches,
            'navigations_so_far': self.total_navigations,
            'context': context,
            'debug_snippet': debug[:300],
            'time': time.strftime('%H:%M:%S'),
        }
        self.blocks.append(entry)
        logger.warning("BLOCK [nav=%d, fetch=%d, %.0fs in]: %s %s",
                        self.total_navigations, self.total_fetches, elapsed,
                        trigger, context)

    def report(self) -> str:
        elapsed = time.time() - self.session_start
        lines = [
            f"Telemetry: {self.total_navigations} navigations, "
            f"{self.total_fetches} fetches in {elapsed:.0f}s",
            f"  Challenges: {len(self.challenges)}",
            f"  Blocks: {len(self.blocks)}",
        ]
        for c in self.challenges:
            lines.append(f"  CHALLENGE at nav={c['navigations_so_far']}, "
                         f"fetch={c['fetches_so_far']}, {c['elapsed_s']}s: "
                         f"{c['trigger']} {c['context']}")
        for b in self.blocks:
            lines.append(f"  BLOCK at nav={b['navigations_so_far']}, "
                         f"fetch={b['fetches_so_far']}, {b['elapsed_s']}s: "
                         f"{b['trigger']} {b['context']}")
            if b['debug_snippet']:
                lines.append(f"    debug: {b['debug_snippet'][:200]}")
        return '\n'.join(lines)


# ---------------------------------------------------------------------------
# JS search function injected into the Indeed page
# ---------------------------------------------------------------------------

SEARCH_FN_JS = """
// Use XMLHttpRequest instead of fetch — Indeed's JS bundle overrides
// window.fetch in some contexts, causing "Failed to fetch" errors.
window.__searchIndeed = function(query, location, pageNum) {
    return new Promise(function(resolve) {
        const url = '/jobs?q=' + encodeURIComponent(query)
                  + '&l=' + encodeURIComponent(location)
                  + '&start=' + (pageNum * 10)
                  + '&fromage=' + arguments[3];
        const xhr = new XMLHttpRequest();
        xhr.open('GET', url, true);
        xhr.onload = function() {
            if (xhr.status !== 200) {
                resolve({ jobs: [], hasMore: false, status: xhr.status });
                return;
            }
            const html = xhr.responseText;
            const lower = html.toLowerCase();
            if (lower.includes('unusual traffic') || lower.includes('verify you are human')
                || lower.includes('please verify you') || lower.includes('challenge-platform')) {
                resolve({ jobs: [], hasMore: false, blocked: true, debug: html.substring(0, 800) });
                return;
            }
            const doc = new DOMParser().parseFromString(html, 'text/html');
            const cards = doc.querySelectorAll('div.job_seen_beacon, [data-jk]');
            const jobs = [];
            cards.forEach(function(c) {
                const jk = (c.querySelector('[data-jk]') || c).getAttribute('data-jk');
                if (!jk) return;
                const te = c.querySelector('h2.jobTitle span[title]') || c.querySelector('h2.jobTitle a');
                const title = te ? (te.getAttribute('title') || te.textContent.trim()) : '';
                const company = (c.querySelector('[data-testid="company-name"]') || c.querySelector('span.companyName'));
                const loc = (c.querySelector('[data-testid="text-location"]') || c.querySelector('div.companyLocation'));
                const salary = c.querySelector('.salary-snippet-container, [data-testid="attribute_snippet_testid"]');
                const snippet = c.querySelector('.job-snippet, .underShelfFooter ul');
                if (title) jobs.push({
                    jk: jk,
                    title: title,
                    company: company ? company.textContent.trim() : '',
                    location: loc ? loc.textContent.trim() : '',
                    salary: salary ? salary.textContent.trim() : null,
                    snippet: snippet ? snippet.textContent.trim() : ''
                });
            });
            resolve({ jobs: jobs, hasMore: cards.length > 0 });
        };
        xhr.onerror = function() {
            resolve({ jobs: [], hasMore: false, status: 0 });
        };
        xhr.send();
    });
};
"""

# Keep for backward compatibility
is_port_open = is_cdp_ready


def _human_delay(min_s: float = DELAY_MIN, max_s: float = DELAY_MAX) -> float:
    """Sleep for a random duration, return actual sleep time."""
    delay = random.uniform(min_s, max_s)
    time.sleep(delay)
    return delay


# ---------------------------------------------------------------------------
# CDP session
# ---------------------------------------------------------------------------


class IndeedCDPSession:
    """Context manager for Indeed CDP scraping.

    Connects to the shared JobSearchBot Chrome instance.  Supports both
    single-city and multi-city modes.

    Multi-city mode opens one tab per city during setup (all navigations
    happen up front), then runs JS fetches within each tab — no further
    page navigations, so CF never gets another checkpoint.
    """

    def __init__(self, port: int = CDP_PORT):
        self.port = port
        self._pw = None
        self._browser = None
        self._ctx = None
        self._page = None          # single-city mode
        self._city_tabs = {}       # multi-city mode: city_key -> page
        self.telemetry = CFTelemetry()

    def __enter__(self):
        from playwright.sync_api import sync_playwright

        ensure_chrome_cdp(self.port)

        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.connect_over_cdp(f"http://127.0.0.1:{self.port}")
        self._ctx = self._browser.contexts[0] if self._browser.contexts else self._browser.new_context()

        self.telemetry.session_start = time.time()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        print(f"\n{self.telemetry.report()}")

        # Close all tabs we opened
        for page in self._city_tabs.values():
            try:
                page.close()
            except Exception:
                pass
        if self._page:
            try:
                self._page.close()
            except Exception:
                pass
        if self._browser:
            try:
                self._browser.close()
            except Exception:
                pass
        if self._pw:
            try:
                self._pw.stop()
            except Exception:
                pass
        return False

    # ------------------------------------------------------------------
    # Tab setup
    # ------------------------------------------------------------------

    def _navigate_tab(self, page, location: str, label: str) -> bool:
        """Navigate a tab to Indeed for a given location.  Handles CF challenge.

        Returns True on success, False on block.
        """
        # Navigate directly to search page (skip homepage warm-up —
        # it doubles navigation count and CF triggers on nav volume).
        url = (
            "https://www.indeed.com/jobs?q=strategy+operations"
            f"&l={location.replace(' ', '+')}"
        )
        logger.info("[%s] navigating to %s", label, url)
        self.telemetry.total_navigations += 1
        page.goto(url, wait_until="domcontentloaded", timeout=30000)

        try:
            page.wait_for_load_state("networkidle", timeout=15000)
        except Exception:
            pass

        # CF challenge check
        html_lower = page.content().lower()
        if "challenge" in html_lower and ("cloudflare" in html_lower or "cf-" in html_lower):
            self.telemetry.log_challenge("cf_on_setup", label)
            print(f"\n  [{label}] CF challenge — solve in Chrome. Waiting 90s...")
            for i in range(90):
                time.sleep(1)
                c = page.content().lower()
                if "job_seen_beacon" in c or "data-jk" in c:
                    print(f"  [{label}] Challenge passed!")
                    cooldown = random.uniform(60.0, 90.0)
                    print(f"  [{label}] Cooling down {cooldown:.0f}s...")
                    time.sleep(cooldown)
                    break
                if i % 10 == 9:
                    print(f"    [{label}] still waiting ({i + 1}s)...")
            else:
                self.telemetry.log_block("challenge_timeout", label)
                return False

        # Hard block check
        try:
            body = page.inner_text("body").lower()
        except Exception:
            body = ""
        if "unusual traffic" in body or "verify you are human" in body:
            self.telemetry.log_block("indeed_block_on_setup", label)
            return False

        # Inject search function
        page.evaluate(SEARCH_FN_JS)
        logger.info("[%s] ready", label)
        return True

    def setup_city_tabs(
        self, cities: List[Tuple[str, str]]
    ) -> Dict[str, bool]:
        """Open one tab per city and navigate to Indeed.

        Args:
            cities: List of (location_string, city_key) tuples.
                    e.g. [("Austin, TX", "austin"), ("San Francisco, CA", "sf")]

        Returns:
            Dict of {city_key: success_bool}
        """
        results = {}
        print(f"Opening {len(cities)} city tabs...")

        for i, (location, city_key) in enumerate(cities):
            if i > 0:
                delay = _human_delay(TAB_SETUP_MIN, TAB_SETUP_MAX)
                print(f"  (tab setup delay: {delay:.0f}s)")

            page = self._ctx.new_page()
            ok = self._navigate_tab(page, location, city_key)
            results[city_key] = ok

            if ok:
                self._city_tabs[city_key] = page
                print(f"  [{city_key}] tab ready")
            else:
                print(f"  [{city_key}] FAILED — tab blocked")
                try:
                    page.close()
                except Exception:
                    pass

        ready = sum(1 for v in results.values() if v)
        print(f"\nSetup complete: {ready}/{len(cities)} tabs ready")
        return results

    # ------------------------------------------------------------------
    # Single-city compat (original API)
    # ------------------------------------------------------------------

    def navigate_to_indeed(self, location: str = "Austin, TX") -> bool:
        """Single-city mode: navigate to Indeed. For backward compat."""
        self._page = self._ctx.new_page()
        return self._navigate_tab(self._page, location, "single")

    # ------------------------------------------------------------------
    # Search
    # ------------------------------------------------------------------

    def _search_on_page(
        self, page, query: str, location: str, page_num: int, fromage: int
    ) -> Dict:
        """Run a single search on a specific tab."""
        self.telemetry.total_fetches += 1
        return page.evaluate(
            "([q, l, p, f]) => window.__searchIndeed(q, l, p, f)",
            [query, location, page_num, fromage],
        )

    def search(
        self, query: str, location: str, page_num: int = 0, fromage: int = 14
    ) -> Dict:
        """Single-city mode search. For backward compat."""
        return self._search_on_page(self._page, query, location, page_num, fromage)

    def _search_queries_on_tab(
        self,
        page,
        queries: List[str],
        location: str,
        city_key: str,
        pages_per_query: int = 2,
        fromage: int = 14,
        verbose: bool = True,
        global_seen: Optional[set] = None,
    ) -> List[Dict]:
        """Run all queries on a single tab. Returns list of unique job dicts."""
        all_jobs: List[Dict] = []
        seen = global_seen if global_seen is not None else set()
        pages_fetched = 0
        blocked = False
        total = len(queries)

        for qi, query in enumerate(queries):
            if blocked:
                break

            for pg in range(pages_per_query):
                if verbose:
                    label = f"[{city_key}] [{qi + 1}/{total}] \"{query}\" p{pg + 1}"
                    print(f"    {label} ...", end=" ", flush=True)

                if pages_fetched > 0:
                    if pages_fetched % BREAK_EVERY_N == 0:
                        brk = random.uniform(BREAK_MIN, BREAK_MAX)
                        if verbose:
                            print(f"\n    [{city_key}] break {brk:.0f}s after "
                                  f"{pages_fetched} fetches", end=" ... ", flush=True)
                        time.sleep(brk)
                    else:
                        _human_delay()

                try:
                    result = self._search_on_page(page, query, location, pg, fromage)
                except Exception as e:
                    if verbose:
                        print(f"ERROR: {e}")
                    break

                if result.get("blocked"):
                    debug = result.get("debug", "")
                    self.telemetry.log_block(
                        "indeed_fetch_block",
                        f"{city_key} q=\"{query}\" p{pg + 1}",
                        debug,
                    )
                    if verbose:
                        print(f"BLOCKED (fetch #{self.telemetry.total_fetches})")
                    blocked = True
                    break

                status = result.get("status")
                if status and status != 200:
                    if verbose:
                        print(f"HTTP {status}")
                    if status == 403:
                        self.telemetry.log_block(
                            "http_403",
                            f"{city_key} q=\"{query}\" p{pg + 1}",
                        )
                        blocked = True
                    break

                new_on_page = 0
                for job in result.get("jobs", []):
                    jk = job.get("jk")
                    if jk and jk not in seen:
                        seen.add(jk)
                        job['_city'] = city_key
                        all_jobs.append(job)
                        new_on_page += 1

                pages_fetched += 1
                if verbose:
                    print(f"+{new_on_page} new  ({len(all_jobs)} total)")

                if not result.get("hasMore") or new_on_page == 0:
                    break

        return all_jobs

    def search_all(
        self,
        queries: List[str],
        location: str,
        pages_per_query: int = 2,
        delay: float = 5.0,
        fromage: int = 14,
        verbose: bool = True,
    ) -> List[Dict]:
        """Single-city search. Backward compat wrapper."""
        return self._search_queries_on_tab(
            self._page, queries, location, "single",
            pages_per_query=pages_per_query,
            fromage=fromage,
            verbose=verbose,
        )

    # Indeed 429 rate limit: ~25 requests per ~5 min sliding window.
    # 90s pause = partial reset (~3 more). 180s pause = full reset.
    INTER_CITY_PAUSE = 180  # seconds between cities (full budget reset)

    def search_all_cities(
        self,
        queries: List[str],
        cities: List[Tuple[str, str]],
        pages_per_query: int = 2,
        fromage: int = 14,
        verbose: bool = True,
        inter_city_pause: float = INTER_CITY_PAUSE,
    ) -> Dict[str, List[Dict]]:
        """Multi-city search using pre-opened tabs.

        Opens all city tabs first (with delays), then runs queries on each
        tab sequentially with a 180s pause between cities to reset Indeed's
        rate limit.  No page navigations after setup — only JS fetches.

        Args:
            queries: Search query strings.
            cities: List of (location_string, city_key) tuples.
            pages_per_query: Pages to fetch per query.
            fromage: Indeed date filter (days).
            inter_city_pause: Seconds to wait between cities (default 180).

        Returns:
            Dict of {city_key: [job_dicts]}
        """
        # Phase 1: Open all tabs
        tab_status = self.setup_city_tabs(cities)

        # Phase 2: Run queries on each ready tab with inter-city pauses
        results = {}
        global_seen = set()
        cities_searched = 0

        for location, city_key in cities:
            if not tab_status.get(city_key):
                print(f"\n  [{city_key}] skipped (tab setup failed)")
                results[city_key] = []
                continue

            # Pause between cities to reset 429 budget
            if cities_searched > 0:
                print(f"\n--- 429 cooldown: {inter_city_pause:.0f}s "
                      f"(resets rate limit budget) ---")
                time.sleep(inter_city_pause)

            page = self._city_tabs[city_key]
            print(f"\n=== Searching {city_key} ({location}) ===")

            jobs = self._search_queries_on_tab(
                page, queries, location, city_key,
                pages_per_query=pages_per_query,
                fromage=fromage,
                verbose=verbose,
                global_seen=global_seen,
            )
            results[city_key] = jobs
            cities_searched += 1
            print(f"  [{city_key}] done: {len(jobs)} unique jobs")

        # Persist results so no scraping effort is wasted
        self._save_results(results)

        return results

    @staticmethod
    def _save_results(results: Dict[str, List[Dict]]):
        """Append results to _indeed_cdp_results.json (cumulative across runs)."""
        out_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
            "_indeed_cdp_results.json",
        )
        # Load existing
        existing = []
        if os.path.exists(out_path):
            try:
                with open(out_path) as f:
                    existing = json.load(f)
            except (json.JSONDecodeError, IOError):
                existing = []

        # Merge new jobs (dedup by jk)
        seen_jks = {j.get("jk") for j in existing if j.get("jk")}
        added = 0
        for jobs in results.values():
            for job in jobs:
                jk = job.get("jk")
                if jk and jk not in seen_jks:
                    seen_jks.add(jk)
                    existing.append(job)
                    added += 1

        with open(out_path, "w") as f:
            json.dump(existing, f, indent=2)

        logger.info("Saved %d new jobs to %s (%d total)", added, out_path, len(existing))
