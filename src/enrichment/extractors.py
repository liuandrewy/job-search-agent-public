"""Site-specific HTML extractors for anti-bot career sites.

Each extractor is tuned for a specific careers site's HTML structure.
Falls back to generic extraction if site-specific handler is not available.
"""

import json
from typing import Optional
from urllib.parse import urlparse

from src.utils.logging_config import get_logger

logger = get_logger(__name__)


async def extract_with_fallback(page, selectors: list) -> Optional[str]:
    """Try selectors in order until one returns content.

    Args:
        page: Playwright page object
        selectors: List of CSS selectors to try

    Returns:
        Inner HTML of first matching selector with content > 100 chars
    """
    for selector in selectors:
        try:
            elem = await page.query_selector(selector)
            if elem:
                html = await elem.inner_html()
                if html and len(html) > 100:
                    return html
        except Exception as e:
            logger.debug(f"Selector {selector} failed: {e}")
            continue

    return None


async def extract_doordash(page) -> Optional[str]:
    """Extract job description from DoorDash careers page.

    DoorDash uses custom UI with job details in specific divs.
    """
    selectors = [
        '#job-description',
        '.job-details-content',
        '[data-ui="job-description"]',
        'section[data-testid*="job"]',
        '.job-posting',
        '[class*="description"]',
    ]
    return await extract_with_fallback(page, selectors)


async def extract_servicenow(page) -> Optional[str]:
    """Extract job description from ServiceNow careers page.

    ServiceNow uses Angular - requires scrolling to trigger lazy loading.
    """
    # Scroll to trigger lazy loading
    try:
        await page.evaluate('window.scrollTo(0, document.body.scrollHeight)')
        await page.wait_for_timeout(1000)
    except Exception as e:
        logger.debug(f"Scroll failed: {e}")

    selectors = [
        '.job-description',
        '[data-testid="job-description"]',
        'article',
        '[class*="job-detail"]',
        'div[class*="description"]',
        '.content',
        'main',
    ]
    return await extract_with_fallback(page, selectors)


async def extract_icims(page) -> Optional[str]:
    """Extract job description from iCIMS careers page.

    iCIMS is a generic ATS - try common patterns.
    """
    selectors = [
        '.job-description',
        '#jobDescription',
        '[data-testid="description"]',
        '.job-details',
        '[class*="job-posting"]',
        'article',
        'main',
    ]
    return await extract_with_fallback(page, selectors)


async def extract_smartrecruiters(page) -> Optional[str]:
    """Extract job description from SmartRecruiters careers page.

    SmartRecruiters uses React - look for job posting container.
    """
    selectors = [
        '.job-posting',
        '.posting-description',
        '[data-testid="job-posting"]',
        '.content',
        'article',
        '[class*="description"]',
    ]
    return await extract_with_fallback(page, selectors)


async def extract_generic(page) -> Optional[str]:
    """Generic extraction fallback using common patterns.

    1. Try JSON-LD structured data
    2. Try common HTML selectors
    3. Extract main content
    """
    # Try JSON-LD first
    try:
        json_ld = await page.query_selector('script[type="application/ld+json"]')
        if json_ld:
            content = await json_ld.inner_text()
            try:
                data = json.loads(content)
                if isinstance(data, dict):
                    description = data.get('description') or data.get('jobDescription')
                    if description and isinstance(description, str) and len(description) > 100:
                        return description
            except json.JSONDecodeError:
                logger.debug("Failed to parse JSON-LD")
    except Exception as e:
        logger.debug(f"JSON-LD extraction failed: {e}")

    # Try common HTML selectors
    selectors = [
        'main[role="main"]',
        'main',
        'article',
        '[class*="job-description"]',
        '[id*="description"]',
        '.content',
        '.job-posting',
        '[data-testid*="description"]',
        '.description',
        '.posting',
    ]

    html = await extract_with_fallback(page, selectors)
    if html:
        return html

    # Last resort: get everything in main or body
    try:
        main = await page.query_selector('main')
        if main:
            html = await main.inner_html()
            if html and len(html) > 100:
                return html
    except Exception as e:
        logger.debug(f"Main extraction failed: {e}")

    return None


# Registry of extractors by domain
EXTRACTORS = {
    'doordash.com': extract_doordash,
    'servicenow.com': extract_servicenow,
    'icims.com': extract_icims,
    'smartrecruiters.com': extract_smartrecruiters,
}


async def extract_description(page, url: str) -> Optional[str]:
    """Extract job description from URL using site-specific or generic extractor.

    Args:
        page: Playwright page object
        url: Job URL (used to identify site)

    Returns:
        HTML content of job description, or None if extraction failed
    """
    parsed = urlparse(url)
    domain = parsed.netloc.lower()

    # Find matching extractor
    extractor = None
    for key in EXTRACTORS:
        if key in domain:
            extractor = EXTRACTORS[key]
            logger.debug(f"Using {key} extractor for {domain}")
            break

    # Fall back to generic if no specific extractor
    if not extractor:
        logger.debug(f"No specific extractor for {domain}, using generic")
        extractor = extract_generic

    try:
        html = await extractor(page)
        if html:
            logger.info(f"Successfully extracted description from {domain}")
            return html
        else:
            logger.warning(f"Extraction failed for {domain} (no content found)")
            return None
    except Exception as e:
        logger.error(f"Extraction error for {domain}: {e}")
        return None
