"""Indeed job scraper with human-like behavior.

Uses Playwright to simulate a real browser with realistic timing
to avoid detection. Extracts job listings from Indeed search results.

Usage:
    jobs = await scrape_indeed_jobs(
        query="strategy operations",
        location="Austin, TX",
        max_pages=3
    )
"""

import asyncio
import random
import re
from datetime import datetime, timezone
from typing import List, Dict, Optional
from urllib.parse import urlencode, quote_plus

from ..utils.logging_config import get_logger

logger = get_logger(__name__)

# User agents to rotate through (modern browsers)
USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.2 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36 Edg/120.0.0.0",
]

# Search queries relevant to the user's profile
DEFAULT_QUERIES = [
    "strategy operations",
    "business operations manager",
    "chief of staff",
    "strategic initiatives",
    "operations strategy",
    "bizops",
    "corporate strategy",
    "business strategy manager",
]


async def human_delay(min_seconds: float = 1.5, max_seconds: float = 4.0):
    """Wait a random human-like amount of time."""
    delay = random.uniform(min_seconds, max_seconds)
    await asyncio.sleep(delay)


async def human_scroll(page, scroll_count: int = 3):
    """Scroll the page like a human would - gradually, with pauses."""
    for _ in range(scroll_count):
        # Random scroll distance
        scroll_amount = random.randint(300, 700)
        await page.evaluate(f"window.scrollBy(0, {scroll_amount})")
        await asyncio.sleep(random.uniform(0.5, 1.5))


def get_random_user_agent() -> str:
    """Get a random user agent string."""
    return random.choice(USER_AGENTS)


def build_indeed_url(query: str, location: str, start: int = 0) -> str:
    """Build Indeed search URL with parameters."""
    params = {
        'q': query,
        'l': location,
        'start': start,
        'fromage': 14,  # Jobs from last 14 days
    }
    return f"https://www.indeed.com/jobs?{urlencode(params)}"


async def scrape_indeed_jobs(
    query: str = "strategy operations",
    location: str = "Austin, TX",
    max_pages: int = 3,
    headless: bool = True,
    context=None,  # Reuse existing browser context if provided
) -> List[Dict]:
    """
    Scrape Indeed job listings with human-like behavior.

    Args:
        query: Search query string
        location: Location to search
        max_pages: Maximum number of result pages to scrape
        headless: Run browser in headless mode
        context: Optional existing browser context to reuse

    Returns:
        List of job dicts with standardized schema
    """
    jobs = []
    owns_context = context is None

    try:
        if owns_context:
            # Create new context if not provided (standalone usage)
            from playwright.async_api import async_playwright
            p = await async_playwright().start()
            browser = await _launch_browser(p, headless)
            context = await _create_stealth_context(browser)
    except ImportError:
        logger.error("Playwright not installed. Run: pip install playwright && playwright install chromium")
        return []
    except Exception as e:
        logger.error(f"Failed to launch browser: {e}")
        return []

    # Create a new page for this query
    page = await context.new_page()

    try:
        for page_num in range(max_pages):
            start = page_num * 10  # Indeed shows 10-15 jobs per page
            url = build_indeed_url(query, location, start)

            logger.info(f"Scraping Indeed page {page_num + 1}: {query} in {location}")

            # Human-like timing (skip delay on first page)
            if page_num > 0:
                await human_delay(3.0, 6.0)

            try:
                await page.goto(url, wait_until='domcontentloaded', timeout=30000)
                # Wait a bit for dynamic content
                await asyncio.sleep(2)
            except Exception as e:
                logger.warning(f"Page load error: {e}")
                continue

            # Wait for content and scroll like a human
            await human_delay(2.0, 4.0)
            await human_scroll(page)

            # Check for CAPTCHA or blocking
            body_text = await page.evaluate('document.body.innerText')
            body_lower = body_text.lower()
            if 'unusual traffic' in body_lower or 'verify you are human' in body_lower or 'please verify' in body_lower:
                logger.warning("Detected CAPTCHA or blocking - stopping scrape")
                break

            # Extract job listings
            page_jobs = await extract_jobs_from_page(page, query)
            jobs.extend(page_jobs)

            logger.info(f"Found {len(page_jobs)} jobs on page {page_num + 1}")

            # Check if there's a next page
            has_next = await page.query_selector('a[data-testid="pagination-page-next"]')
            if not has_next and page_num < max_pages - 1:
                logger.info("No more pages available")
                break

            # Human-like delay between pages
            await human_delay(3.0, 6.0)

    except Exception as e:
        logger.error(f"Error during Indeed scrape: {e}")
    finally:
        # Always close the page to free memory
        await page.close()
        # Only close browser if we own it
        if owns_context:
            await context.browser.close()

    logger.info(f"Total jobs scraped from Indeed: {len(jobs)}")
    return jobs


async def _launch_browser(playwright, headless: bool = True):
    """Launch Chromium with memory-optimized settings."""
    return await playwright.chromium.launch(
        headless=headless,
        args=[
            '--disable-blink-features=AutomationControlled',
            '--disable-dev-shm-usage',
            '--no-sandbox',
            '--disable-gpu',
            '--disable-software-rasterizer',
            '--disable-extensions',
            '--disable-background-networking',
            '--disable-sync',
            '--disable-translate',
            '--no-first-run',
            '--single-process',  # Reduces memory by running in single process
            '--memory-pressure-off',
            '--max_old_space_size=256',  # Limit V8 heap
        ]
    )


async def _create_stealth_context(browser):
    """Create browser context with stealth settings."""
    context = await browser.new_context(
        user_agent=get_random_user_agent(),
        viewport={'width': 1280, 'height': 720},  # Fixed size, less memory
        locale='en-US',
        timezone_id='America/Chicago',
        geolocation={'latitude': 30.2672, 'longitude': -97.7431},
        permissions=['geolocation'],
        color_scheme='light',
        java_script_enabled=True,
    )

    # Stealth scripts to avoid detection
    await context.add_init_script("""
        // Remove webdriver property
        delete Object.getPrototypeOf(navigator).webdriver;

        // Override plugins to look real
        Object.defineProperty(navigator, 'plugins', {
            get: () => {
                const plugins = [
                    { name: 'Chrome PDF Plugin', filename: 'internal-pdf-viewer' },
                    { name: 'Chrome PDF Viewer', filename: 'mhjfbmdgcfjbbpaeojofohoefgiehjai' },
                    { name: 'Native Client', filename: 'internal-nacl-plugin' },
                ];
                plugins.length = 3;
                return plugins;
            }
        });

        // Override languages
        Object.defineProperty(navigator, 'languages', {
            get: () => ['en-US', 'en']
        });

        // Override platform
        Object.defineProperty(navigator, 'platform', {
            get: () => 'Win32'
        });

        // Override hardware concurrency
        Object.defineProperty(navigator, 'hardwareConcurrency', {
            get: () => 8
        });

        // Override device memory
        Object.defineProperty(navigator, 'deviceMemory', {
            get: () => 8
        });

        // Override permissions query
        const originalQuery = window.navigator.permissions.query;
        window.navigator.permissions.query = (parameters) => (
            parameters.name === 'notifications' ?
                Promise.resolve({ state: Notification.permission }) :
                originalQuery(parameters)
        );

        // Override chrome runtime
        window.chrome = {
            runtime: {},
        };

        // Canvas fingerprint randomization
        const originalGetContext = HTMLCanvasElement.prototype.getContext;
        HTMLCanvasElement.prototype.getContext = function(type, attributes) {
            const context = originalGetContext.call(this, type, attributes);
            if (type === '2d') {
                const originalFillText = context.fillText;
                context.fillText = function(...args) {
                    args[1] += Math.random() * 0.001;
                    return originalFillText.apply(this, args);
                };
            }
            return context;
        };
    """)

    return context


async def extract_jobs_from_page(page, query: str) -> List[Dict]:
    """Extract job listings from the current Indeed page."""
    jobs = []

    # Indeed uses various selectors - try multiple approaches
    job_cards = await page.query_selector_all('div.job_seen_beacon, div.jobsearch-ResultsList > div, li.css-5lfssm')

    if not job_cards:
        # Fallback: try to find job cards by structure
        job_cards = await page.query_selector_all('[data-jk]')

    for card in job_cards:
        try:
            job = await extract_job_from_card(card, query)
            if job and job.get('title') and job.get('apply_url'):
                jobs.append(job)
        except Exception as e:
            logger.debug(f"Error extracting job card: {e}")
            continue

    return jobs


async def extract_job_from_card(card, query: str) -> Optional[Dict]:
    """Extract job data from a single job card element."""

    # Get job key (ID) - always check child elements first
    jk_elem = await card.query_selector('[data-jk]')
    job_key = await jk_elem.get_attribute('data-jk') if jk_elem else None

    if not job_key:
        job_key = await card.get_attribute('data-jk')

    # Title - try span with title attribute first (most reliable)
    title = None
    title_elem = await card.query_selector('h2.jobTitle span[title]')
    if title_elem:
        title = await title_elem.get_attribute('title')

    if not title:
        title_elem = await card.query_selector('h2.jobTitle a, a.jcs-JobTitle, [data-testid="jobTitle"]')
        title = await title_elem.inner_text() if title_elem else None

    if not title:
        title_elem = await card.query_selector('h2 a span, h2 span')
        title = await title_elem.inner_text() if title_elem else None

    # Company name
    company_elem = await card.query_selector('[data-testid="company-name"], span.companyName')
    company = await company_elem.inner_text() if company_elem else None

    if not company:
        company_elem = await card.query_selector('.companyName, .company_location span:first-child')
        company = await company_elem.inner_text() if company_elem else 'Unknown'

    # Location
    location_elem = await card.query_selector('[data-testid="text-location"], div.companyLocation')
    location = await location_elem.inner_text() if location_elem else None

    # Salary (if displayed) - Indeed shows salary in various places
    salary_elem = await card.query_selector('.salary-snippet-container, .salaryOnly, [data-testid="attribute_snippet_testid"], .metadata.salary-snippet-container')
    salary_text = await salary_elem.inner_text() if salary_elem else None

    # Snippet/description
    snippet_elem = await card.query_selector('.job-snippet, .underShelfFooter ul')
    snippet = await snippet_elem.inner_text() if snippet_elem else None

    # Posted date
    date_elem = await card.query_selector('.date, span.date')
    posted_text = await date_elem.inner_text() if date_elem else None

    # Build apply URL
    apply_url = f"https://www.indeed.com/viewjob?jk={job_key}" if job_key else None

    # Skip if missing critical data
    if not title or not apply_url:
        return None

    # Parse salary if present
    salary_data = parse_indeed_salary(salary_text) if salary_text else {}

    # Detect remote
    location_lower = (location or '').lower()
    is_remote = 'remote' in location_lower or 'work from home' in location_lower

    return {
        'source': 'indeed',
        'source_identifier': job_key,
        'title': title.strip() if title else '',
        'company_name': company.strip() if company else 'Unknown',
        'location': location.strip() if location else '',
        'apply_url': apply_url,
        'description_snippet': snippet.strip()[:500] if snippet else '',
        'posted_text': posted_text,
        'is_remote': is_remote,
        'salary_min': salary_data.get('salary_min'),
        'salary_max': salary_data.get('salary_max'),
        'salary_currency': salary_data.get('salary_currency', 'USD'),
        'salary_text': salary_text.strip() if salary_text else None,
        'search_query': query,
        'raw_payload': {
            'job_key': job_key,
            'posted_text': posted_text,
        }
    }


def parse_indeed_salary(text: str) -> Dict:
    """Parse salary from Indeed's displayed format."""
    if not text:
        return {}

    from .salary_parser import parse_salary_text
    return parse_salary_text(text)


async def scrape_indeed_all_queries(
    queries: Optional[List[str]] = None,
    location: str = "Austin, TX",
    max_pages_per_query: int = 2,
    headless: bool = True,
) -> List[Dict]:
    """
    Scrape Indeed for multiple search queries using a SINGLE browser instance.

    Memory-optimized: launches one Chromium browser, reuses it for all queries,
    closes pages between queries to free memory.

    Args:
        queries: List of search queries (uses defaults if None)
        location: Location to search
        max_pages_per_query: Max pages to scrape per query
        headless: Run browser in headless mode

    Returns:
        Combined list of jobs (deduplicated by job key)
    """
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        logger.error("Playwright not installed. Run: pip install playwright && playwright install chromium")
        return []

    if queries is None:
        # Use fewer queries to reduce memory/time
        queries = DEFAULT_QUERIES[:4]  # First 4 most relevant queries

    all_jobs = []
    seen_keys = set()

    # Launch ONE browser for all queries
    async with async_playwright() as p:
        try:
            browser = await _launch_browser(p, headless)
            context = await _create_stealth_context(browser)
            logger.info(f"Launched Chromium browser for {len(queries)} Indeed queries")
        except Exception as e:
            logger.error(f"Failed to launch browser: {e}")
            return []

        try:
            for i, query in enumerate(queries):
                logger.info(f"Searching Indeed for: {query} ({i+1}/{len(queries)})")

                # Reuse browser context for this query
                jobs = await scrape_indeed_jobs(
                    query=query,
                    location=location,
                    max_pages=max_pages_per_query,
                    headless=headless,
                    context=context,  # Reuse context!
                )

                # Deduplicate by job key
                for job in jobs:
                    key = job.get('source_identifier')
                    if key and key not in seen_keys:
                        seen_keys.add(key)
                        all_jobs.append(job)

                # Shorter delay between queries (same browser, less suspicious)
                if i < len(queries) - 1:
                    await human_delay(3.0, 6.0)

        except Exception as e:
            logger.error(f"Error during Indeed multi-query scrape: {e}")
        finally:
            await browser.close()
            logger.info("Closed Chromium browser")

    logger.info(f"Total unique jobs from Indeed: {len(all_jobs)}")
    return all_jobs


# Synchronous wrapper for non-async code
def fetch_indeed_jobs(
    query: str = "strategy operations",
    location: str = "Austin, TX",
    max_pages: int = 3,
) -> List[Dict]:
    """Synchronous wrapper for scrape_indeed_jobs."""
    return asyncio.run(scrape_indeed_jobs(query, location, max_pages))


def fetch_indeed_all_queries(
    queries: Optional[List[str]] = None,
    location: str = "Austin, TX",
    max_pages_per_query: int = 2,
) -> List[Dict]:
    """Synchronous wrapper for scrape_indeed_all_queries."""
    return asyncio.run(scrape_indeed_all_queries(queries, location, max_pages_per_query))
