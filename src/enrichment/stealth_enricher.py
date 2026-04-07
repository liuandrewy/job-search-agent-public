"""Anti-bot job enrichment using Playwright with stealth mode.

Fetches job descriptions from protected careers sites (DoorDash, ServiceNow, etc.)
that block standard HTTP requests. Uses human-like browser behavior to extract content.

Usage:
    # Enrich anti-bot jobs
    results = await enrich_antibot_batch(['job-id-1', 'job-id-2'], headless=True)

    # Or use the runner script
    python scripts/enrich_antibot.py --auto --limit 20
"""

import asyncio
import random
import re
from datetime import datetime, timezone
from typing import List, Dict, Optional, Tuple
from urllib.parse import urlparse

from src.utils.logging_config import get_logger
from .extractors import extract_description

logger = get_logger(__name__)

# Browser fingerprint variations
USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:122.0) Gecko/20100101 Firefox/122.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.2 Safari/605.1.15",
]

# Viewport variations (common screen sizes)
VIEWPORTS = [
    {'width': 1920, 'height': 1080},
    {'width': 1536, 'height': 864},
    {'width': 1440, 'height': 900},
    {'width': 1366, 'height': 768},
    {'width': 1280, 'height': 720},
]

# Rate limits per domain (delay in seconds, max jobs per session)
RATE_LIMITS = {
    'doordash.com': {'delay': (8.0, 12.0), 'max_per_session': 5},
    'servicenow.com': {'delay': (10.0, 15.0), 'max_per_session': 3},
    'icims.com': {'delay': (6.0, 10.0), 'max_per_session': 5},
    'smartrecruiters.com': {'delay': (6.0, 10.0), 'max_per_session': 5},
    'default': {'delay': (5.0, 8.0), 'max_per_session': 10},
}


async def human_delay(min_sec: float = 2.0, max_sec: float = 5.0):
    """Wait a random human-like amount of time."""
    delay = random.uniform(min_sec, max_sec)
    await asyncio.sleep(delay)


async def human_scroll(page, direction: str = 'down', amount: int = None):
    """Scroll like a human - variable speed, occasional pauses."""
    if amount is None:
        amount = random.randint(200, 500)

    if direction == 'up':
        amount = -amount

    # Scroll in chunks with variable timing
    chunks = random.randint(2, 4)
    chunk_size = amount // chunks

    for _ in range(chunks):
        await page.evaluate(f'window.scrollBy(0, {chunk_size})')
        await asyncio.sleep(random.uniform(0.1, 0.3))

    # Sometimes pause to "read"
    if random.random() < 0.3:
        await asyncio.sleep(random.uniform(0.5, 1.5))


async def create_stealth_context(playwright, headless: bool = True):
    """Create a browser context with anti-detection measures."""
    # Use Firefox - less fingerprinted
    browser = await playwright.firefox.launch(
        headless=headless,
        args=['--single-process', '--disable-dev-shm-usage']
    )

    viewport = random.choice(VIEWPORTS)
    user_agent = random.choice(USER_AGENTS)

    context = await browser.new_context(
        user_agent=user_agent,
        viewport=viewport,
        locale='en-US',
        timezone_id='America/Chicago',
        geolocation={'latitude': 30.2672, 'longitude': -97.7431},
        permissions=['geolocation'],
        color_scheme=random.choice(['light', 'dark']),
        java_script_enabled=True,
    )

    return browser, context


async def detect_captcha(page) -> bool:
    """Detect CAPTCHA or anti-bot challenges.

    Returns:
        True if CAPTCHA/blocking detected
    """
    try:
        body_text = await page.evaluate('document.body.innerText')
        if body_text:
            text_lower = body_text.lower()
            if any(phrase in text_lower for phrase in [
                'unusual traffic',
                'verify you are human',
                'captcha',
                'bot detected',
                'access denied',
                'too many requests',
            ]):
                return True
    except Exception as e:
        logger.warning(f"Error detecting CAPTCHA: {e}")

    return False


def get_rate_limit(url: str) -> Dict:
    """Get rate limit config for a URL domain."""
    parsed = urlparse(url)
    domain = parsed.netloc.lower()

    for key in RATE_LIMITS:
        if key != 'default' and key in domain:
            return RATE_LIMITS[key]

    return RATE_LIMITS['default']


async def enrich_single_job(page, job: Dict) -> Tuple[bool, Optional[Dict]]:
    """
    Enrich a single job by visiting its URL.

    Args:
        page: Playwright page object
        job: Job dict with canonical_url

    Returns:
        Tuple of (success, enriched_data)
    """
    url = job.get('canonical_url')
    if not url:
        return False, None

    # Normalize URL - ensure it has protocol
    if not url.startswith('http://') and not url.startswith('https://'):
        url = 'https://' + url

    try:
        # Get rate limit for this domain
        rate_limit = get_rate_limit(url)
        min_delay, max_delay = rate_limit['delay']

        # Human-like pre-navigation delay
        await human_delay(min_delay / 2, max_delay / 2)

        logger.info(f"Enriching: {job.get('title')} at {job.get('company_name')}")
        await page.goto(url, wait_until='domcontentloaded', timeout=30000)

        # Wait for page to settle
        await human_delay(2.0, 4.0)

        # Check for CAPTCHA
        if await detect_captcha(page):
            logger.warning(f"CAPTCHA detected on {url}")
            return False, None

        # Scroll to trigger lazy loading
        await human_scroll(page, 'down')
        await human_delay(1.0, 3.0)

        # Extract description
        description_html = await extract_description(page, url)

        if description_html and len(description_html) > 100:
            return True, {'description_full': description_html}

        return False, None

    except asyncio.TimeoutError:
        logger.warning(f"Timeout enriching {url}")
        return False, None
    except Exception as e:
        logger.error(f"Error enriching {url}: {e}")
        return False, None


async def enrich_antibot_batch(
    db,
    job_ids: List[str],
    batch_size: int = 10,
    headless: bool = True,
) -> Dict:
    """
    Enrich anti-bot jobs using browser automation.

    Args:
        db: SupabaseClient instance
        job_ids: List of job UUIDs to enrich
        batch_size: Max jobs per session (default 10)
        headless: Run browser in headless mode

    Returns:
        Dict with keys: enriched (count), failed (count), blocked (count)
    """
    if not job_ids:
        return {'enriched': 0, 'failed': 0, 'blocked': 0}

    try:
        from playwright.async_api import async_playwright
    except ImportError:
        logger.error("Playwright not installed")
        return {'enriched': 0, 'failed': 0, 'blocked': 0}

    # Fetch job data from DB
    try:
        jobs_result = db.client.table('jobs').select(
            'id, canonical_url, company_name, title'
        ).in_('id', job_ids).execute()
        jobs = jobs_result.data or []
    except Exception as e:
        logger.error(f"Error fetching jobs from DB: {e}")
        return {'enriched': 0, 'failed': 0, 'blocked': 0}

    if not jobs:
        logger.warning(f"No jobs found for IDs: {job_ids}")
        return {'enriched': 0, 'failed': 0, 'blocked': 0}

    # Limit batch size
    jobs_to_process = jobs[:batch_size]
    stats = {'enriched': 0, 'failed': 0, 'blocked': 0}

    async with async_playwright() as p:
        browser, context = await create_stealth_context(p, headless)
        page = await context.new_page()

        try:
            # Warm up session
            logger.info("Warming up session...")
            await page.goto('https://www.google.com', wait_until='domcontentloaded', timeout=30000)
            await human_delay(2.0, 4.0)

            # Process jobs
            for i, job in enumerate(jobs_to_process):
                success, data = await enrich_single_job(page, job)

                if data is None and i > 0:
                    # Check if CAPTCHA detected
                    if await detect_captcha(page):
                        logger.warning("CAPTCHA detected - stopping batch")
                        stats['blocked'] += 1
                        break

                if success and data:
                    # Write to DB
                    try:
                        db.client.table('jobs').update({
                            'description_full': data.get('description_full')[:50000],
                            'enriched_at': datetime.now(timezone.utc).isoformat()
                        }).eq('id', job['id']).execute()

                        stats['enriched'] += 1
                        logger.info(f"Enriched {i+1}/{len(jobs_to_process)}")
                    except Exception as e:
                        logger.error(f"Error saving enriched job {job['id']}: {e}")
                        stats['failed'] += 1
                else:
                    stats['failed'] += 1

                # Longer delay between jobs
                if i < len(jobs_to_process) - 1:
                    rate_limit = get_rate_limit(job.get('canonical_url', ''))
                    min_delay, max_delay = rate_limit['delay']
                    await human_delay(min_delay, max_delay)

        except Exception as e:
            logger.error(f"Error during enrichment session: {e}")
        finally:
            await browser.close()

    logger.info(f"Batch complete: {stats['enriched']} enriched, {stats['failed']} failed, {stats['blocked']} blocked")
    return stats
