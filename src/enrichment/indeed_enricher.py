"""Indeed job enrichment with human-like behavior.

Fetches full job descriptions by visiting individual job pages.
Designed to run in short bursts with breaks to avoid detection.

Usage:
    # Enrich a batch of jobs
    enriched = await enrich_indeed_jobs(jobs_to_enrich, batch_size=5)

    # Or use the runner script for scheduled enrichment
    python scripts/enrich_indeed.py
"""

import asyncio
import random
import re
from datetime import datetime, timezone
from typing import List, Dict, Optional, Tuple
from urllib.parse import urlparse, parse_qs

from src.utils.logging_config import get_logger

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


async def human_delay(min_sec: float = 2.0, max_sec: float = 5.0):
    """Wait a random human-like amount of time."""
    delay = random.uniform(min_sec, max_sec)
    await asyncio.sleep(delay)


async def human_mouse_move(page, target_x: int, target_y: int, steps: int = 10):
    """Move mouse to target with human-like curved motion."""
    # Get current position (or start from random edge)
    current_x = random.randint(0, 100)
    current_y = random.randint(0, 100)

    for i in range(steps):
        # Add slight randomness to path
        progress = (i + 1) / steps
        noise_x = random.randint(-5, 5)
        noise_y = random.randint(-5, 5)

        next_x = int(current_x + (target_x - current_x) * progress) + noise_x
        next_y = int(current_y + (target_y - current_y) * progress) + noise_y

        await page.mouse.move(next_x, next_y)
        await asyncio.sleep(random.uniform(0.01, 0.03))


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
    browser = await playwright.firefox.launch(headless=headless)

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


async def extract_job_details(page) -> Dict:
    """Extract full job details from an Indeed job page."""
    details = {
        'description_full': None,
        'employment_type': None,
        'benefits': None,
        'salary_text': None,
    }

    try:
        # Wait for job description to load
        await page.wait_for_selector('#jobDescriptionText, .jobsearch-JobComponent-description', timeout=10000)

        # Extract full description
        desc_elem = await page.query_selector('#jobDescriptionText, .jobsearch-JobComponent-description')
        if desc_elem:
            details['description_full'] = await desc_elem.inner_text()

        # Extract job details/metadata
        # Indeed shows these in various places
        meta_selectors = [
            '[data-testid="jobsearch-JobInfoHeader-companyInfo"]',
            '.jobsearch-JobMetadataHeader-item',
            '.jobsearch-JobDescriptionSection-sectionItem',
        ]

        for selector in meta_selectors:
            elements = await page.query_selector_all(selector)
            for elem in elements:
                text = await elem.inner_text()
                text_lower = text.lower()

                # Detect employment type
                if any(t in text_lower for t in ['full-time', 'part-time', 'contract', 'temporary', 'internship']):
                    details['employment_type'] = text.strip()

                # Detect salary
                if '$' in text or 'salary' in text_lower:
                    if not details['salary_text']:
                        details['salary_text'] = text.strip()

        # Extract benefits if shown
        benefits_elem = await page.query_selector('[data-testid="benefits-section"], .jobsearch-JobDescriptionSection-benefits')
        if benefits_elem:
            details['benefits'] = await benefits_elem.inner_text()

    except Exception as e:
        logger.warning(f"Error extracting job details: {e}")

    return details


async def enrich_single_job(
    page,
    job: Dict,
    skip_probability: float = 0.1
) -> Tuple[bool, Dict]:
    """
    Enrich a single job by visiting its Indeed page.

    Args:
        page: Playwright page object
        job: Job dict with apply_url
        skip_probability: Chance to skip (appear more human)

    Returns:
        Tuple of (success, enriched_data)
    """
    # Occasionally skip a job (humans don't click everything)
    if random.random() < skip_probability:
        logger.debug(f"Randomly skipping job to appear human")
        return False, {}

    apply_url = job.get('apply_url') or job.get('canonical_url')
    if not apply_url or 'indeed.com' not in apply_url:
        return False, {}

    try:
        # Human-like pre-navigation delay
        await human_delay(1.0, 3.0)

        # Navigate to job page
        logger.info(f"Enriching: {job.get('title', 'Unknown')} at {job.get('company_name', 'Unknown')}")
        await page.goto(apply_url, wait_until='domcontentloaded', timeout=30000)

        # Wait for page to settle
        await human_delay(2.0, 4.0)

        # Check for CAPTCHA or blocking
        body_text = await page.evaluate('document.body.innerText')
        if 'unusual traffic' in body_text.lower() or 'verify you are human' in body_text.lower():
            logger.warning("Detected CAPTCHA/blocking - stopping enrichment")
            return False, {'blocked': True}

        # Scroll down to "read" the job description
        await human_scroll(page, 'down')
        await human_delay(2.0, 5.0)

        # Sometimes scroll more (reading behavior)
        if random.random() < 0.5:
            await human_scroll(page, 'down')
            await human_delay(1.0, 3.0)

        # Extract details
        details = await extract_job_details(page)

        # Scroll back up sometimes
        if random.random() < 0.3:
            await human_scroll(page, 'up')
            await human_delay(0.5, 1.5)

        return True, details

    except Exception as e:
        logger.error(f"Error enriching job {apply_url}: {e}")
        return False, {}


async def enrich_indeed_jobs(
    jobs: List[Dict],
    batch_size: int = 5,
    headless: bool = True,
) -> List[Dict]:
    """
    Enrich a batch of Indeed jobs with full descriptions.

    Args:
        jobs: List of job dicts to enrich
        batch_size: Max jobs to enrich in this session
        headless: Run browser in headless mode

    Returns:
        List of enriched job dicts
    """
    if not jobs:
        return []

    try:
        from playwright.async_api import async_playwright
    except ImportError:
        logger.error("Playwright not installed")
        return []

    # Limit batch size
    jobs_to_process = jobs[:batch_size]
    enriched_jobs = []

    async with async_playwright() as p:
        browser, context = await create_stealth_context(p, headless)
        page = await context.new_page()

        try:
            # Start with Indeed homepage to get cookies (looks more natural)
            logger.info("Warming up session with Indeed homepage...")
            await page.goto('https://www.indeed.com', wait_until='domcontentloaded', timeout=30000)
            await human_delay(3.0, 6.0)
            await human_scroll(page)

            # Process jobs with breaks
            for i, job in enumerate(jobs_to_process):
                success, details = await enrich_single_job(page, job)

                if details.get('blocked'):
                    logger.warning("Session blocked - stopping batch")
                    break

                if success and details.get('description_full'):
                    enriched_job = {**job, **details, 'enriched_at': datetime.now(timezone.utc).isoformat()}
                    enriched_jobs.append(enriched_job)
                    logger.info(f"Enriched {i+1}/{len(jobs_to_process)}: {job.get('title')}")

                # Longer delay between jobs
                if i < len(jobs_to_process) - 1:
                    await human_delay(5.0, 12.0)

        except Exception as e:
            logger.error(f"Error during enrichment session: {e}")
        finally:
            await browser.close()

    logger.info(f"Enriched {len(enriched_jobs)}/{len(jobs_to_process)} jobs")
    return enriched_jobs


def get_unenriched_jobs(db, limit: int = 20, priority: str = 'high_fit_first') -> List[Dict]:
    """
    Get Indeed jobs that need enrichment from database.

    Args:
        db: SupabaseClient instance
        limit: Max jobs to return
        priority: 'high_fit_first' or 'recent_first'

    Returns:
        List of job dicts needing enrichment
    """
    try:
        query = (db.client.table('jobs')
            .select('*')
            .eq('source', 'indeed')
            .is_('description_full', 'null')
            .eq('is_hidden', False)
            .eq('passes_title_filter', True))

        if priority == 'high_fit_first':
            # Prioritize by resume_fit_score (highest first, unscored last)
            query = query.order('resume_fit_score', desc=True).order('first_seen_at', desc=True)
        else:
            query = query.order('first_seen_at', desc=True)

        result = query.limit(limit).execute()
        return result.data if result.data else []

    except Exception as e:
        logger.error(f"Error fetching unenriched jobs: {e}")
        return []


def save_enriched_job(db, job_id: str, details: Dict) -> bool:
    """
    Save enriched details back to database.

    Args:
        db: SupabaseClient instance
        job_id: Job UUID
        details: Dict with description_full, employment_type, etc.

    Returns:
        True if successful
    """
    try:
        update_data = {
            'enriched_at': datetime.now(timezone.utc).isoformat(),
        }

        if details.get('description_full'):
            update_data['description_full'] = details['description_full'][:50000]  # Limit size

        if details.get('employment_type'):
            update_data['employment_type'] = details['employment_type'][:100]

        db.client.table('jobs').update(update_data).eq('id', job_id).execute()

        # Set salary_text only if the job doesn't already have one (avoid overwriting).
        # Uses a filtered UPDATE instead of SELECT-then-UPDATE to save a round trip.
        if details.get('salary_text'):
            db.client.table('jobs').update(
                {'salary_text': details['salary_text'][:200]}
            ).eq('id', job_id).is_('salary_text', 'null').execute()
        return True

    except Exception as e:
        logger.error(f"Error saving enriched job {job_id}: {e}")
        return False
