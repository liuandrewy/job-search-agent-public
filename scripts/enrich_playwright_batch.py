#!/usr/bin/env python3
"""Playwright batch enrichment for 26 remaining jobs.

Navigates to each URL, extracts job description, saves to DB.
Groups by domain for session reuse.
"""

import asyncio
import json
import os
import re
import sys
import time
import requests
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dotenv import load_dotenv
load_dotenv()

SUPABASE_ACCESS_TOKEN = os.environ['SUPABASE_ACCESS_TOKEN']
SUPABASE_API = 'https://api.supabase.com/v1/projects/your-project-ref/database/query'
HEADERS = {
    'Authorization': f'Bearer {SUPABASE_ACCESS_TOKEN}',
    'Content-Type': 'application/json',
}


def sql(query):
    r = requests.post(SUPABASE_API, headers=HEADERS, json={'query': query})
    return r.json()


def escape_sql(s):
    return s.replace("'", "''") if s else ''


def save_enrichment(job_id, desc):
    d = escape_sql(desc[:50000])
    return sql(f"""
        UPDATE jobs SET description_full = '{d}', enriched_at = NOW(), enrichment_failure_reason = NULL
        WHERE id = '{job_id}' RETURNING id, title
    """)


def mark_closed(job_id, reason="Closed: posting no longer available"):
    r = escape_sql(reason[:500])
    sql(f"UPDATE jobs SET enrichment_failure_reason = '{r}', is_hidden = true WHERE id = '{job_id}'")


def mark_failed(job_id, reason):
    r = escape_sql(reason[:500])
    sql(f"UPDATE jobs SET enrichment_failure_reason = '{r}' WHERE id = '{job_id}'")


# Extraction JS that works across most career sites
EXTRACT_JS = """
() => {
    // 1. Try JSON-LD
    const jsonLd = document.querySelector('script[type="application/ld+json"]');
    if (jsonLd) {
        try {
            let data = JSON.parse(jsonLd.textContent);
            if (Array.isArray(data)) data = data.find(d => d.description || d.jobDescription) || data[0];
            const desc = data.description || data.jobDescription;
            if (desc && desc.length > 100) return {source: 'json-ld', html: desc};
        } catch(e) {}
    }

    // 2. Try common selectors
    const selectors = [
        '[data-testid="job-description"]',
        '.job-description', '#job-description',
        '[class*="jobDescription"]', '[class*="job-description"]',
        '[class*="posting-description"]',
        '.description-container',
        'article[class*="job"]',
        '[data-automation-id="jobPostingDescription"]',
        '.job-details', '.job-detail',
        '.content-payload',
        'main article', 'main .content',
    ];

    for (const sel of selectors) {
        const el = document.querySelector(sel);
        if (el && el.innerHTML.length > 200) {
            return {source: 'selector:' + sel, html: el.innerHTML};
        }
    }

    // 3. Try finding description heading and its container
    for (const heading of document.querySelectorAll('h1, h2, h3, h4')) {
        const text = heading.textContent.toLowerCase();
        if (text.includes('description') || text.includes('about the role') ||
            text.includes('about this role') || text.includes('what you')) {
            // Get parent container
            let container = heading.parentElement;
            if (container && container.innerHTML.length > 200) {
                return {source: 'heading:' + text.trim(), html: container.innerHTML};
            }
        }
    }

    // 4. Try main or article
    const main = document.querySelector('main');
    if (main && main.innerHTML.length > 500) {
        return {source: 'main', html: main.innerHTML};
    }

    const article = document.querySelector('article');
    if (article && article.innerHTML.length > 500) {
        return {source: 'article', html: article.innerHTML};
    }

    return null;
}
"""

# Microsoft-specific extractor (their career site is React-heavy)
MICROSOFT_EXTRACT_JS = """
() => {
    // Microsoft careers uses specific structure
    const selectors = [
        '[data-automation-id="jobPostingDescription"]',
        '.job-description',
        '[class*="JobDetail"]',
        '[class*="jobDescription"]',
        '.ms-rte-field',
    ];

    for (const sel of selectors) {
        const el = document.querySelector(sel);
        if (el && el.innerHTML.length > 200) {
            return {source: sel, html: el.innerHTML};
        }
    }

    // Try finding the main content area
    const main = document.querySelector('main');
    if (main && main.innerHTML.length > 500) {
        return {source: 'main', html: main.innerHTML};
    }

    return null;
}
"""

CLOSED_INDICATORS = [
    'no longer accepting', 'position has been filled', 'position closed',
    'job has been removed', 'no longer available', 'this job is no longer',
    'page not found', '404', 'this position has been closed',
    'this posting has expired', 'job not found', 'role has been filled',
]


async def check_closed(page):
    """Check if the page indicates the job is closed."""
    try:
        text = await page.evaluate('document.body.innerText.toLowerCase().substring(0, 2000)')
        for indicator in CLOSED_INDICATORS:
            if indicator in text:
                return True
    except:
        pass
    return False


async def enrich_job(page, job, extract_js=EXTRACT_JS):
    """Navigate to job URL, extract description, save to DB."""
    url = job['canonical_url']
    if not url.startswith('http'):
        url = f'https://{url}'

    title = job['title']
    company = job['company_name']
    job_id = job['id']

    try:
        resp = await page.goto(url, wait_until='domcontentloaded', timeout=20000)
        status = resp.status if resp else 0

        if status == 404:
            print(f"  CLOSED (404) {company} - {title}")
            mark_closed(job_id, 'Closed: HTTP 404')
            return 'closed'

        # Wait for content to load
        await asyncio.sleep(3)

        # Check if closed
        if await check_closed(page):
            print(f"  CLOSED (indicator) {company} - {title}")
            mark_closed(job_id, 'Closed: page indicates position no longer available')
            return 'closed'

        # Extract description
        result = await page.evaluate(extract_js)

        if result and result.get('html') and len(result['html']) > 100:
            desc = result['html']
            save_enrichment(job_id, desc)
            print(f"  OK ({result['source']}, {len(desc)} chars) {company} - {title}")
            return 'enriched'
        else:
            # Try scrolling and waiting more
            await page.evaluate('window.scrollTo(0, document.body.scrollHeight / 2)')
            await asyncio.sleep(2)
            result = await page.evaluate(extract_js)

            if result and result.get('html') and len(result['html']) > 100:
                desc = result['html']
                save_enrichment(job_id, desc)
                print(f"  OK (after scroll, {result['source']}, {len(desc)} chars) {company} - {title}")
                return 'enriched'

            print(f"  FAIL (no content extracted) {company} - {title}")
            mark_failed(job_id, 'Playwright: no description content extracted')
            return 'failed'

    except asyncio.TimeoutError:
        print(f"  TIMEOUT {company} - {title}")
        mark_failed(job_id, 'Playwright: page load timeout')
        return 'failed'
    except Exception as e:
        print(f"  ERROR {company} - {title}: {e}")
        mark_failed(job_id, f'Playwright: {str(e)[:400]}')
        return 'failed'


async def main():
    from playwright.async_api import async_playwright

    # Load remaining jobs
    with open('needs_playwright_filtered.json') as f:
        all_jobs = json.load(f)

    # Filter out already-handled jobs
    skip_ids_prefix = ['aa26f0a9', '4062839d']  # Serent (closed)
    skip_urls = [
        'workable.com/rokt',
    ]

    jobs = [j for j in all_jobs
            if not any(j['id'].startswith(p) for p in skip_ids_prefix)
            and not any(s in j['canonical_url'] for s in skip_urls)]

    print(f"Processing {len(jobs)} jobs with Playwright\n")

    stats = {'enriched': 0, 'closed': 0, 'failed': 0}

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36',
            viewport={'width': 1440, 'height': 900},
            locale='en-US',
        )
        page = await context.new_page()

        # Group by domain
        from collections import defaultdict
        by_domain = defaultdict(list)
        for j in jobs:
            parsed = urlparse(j['canonical_url'])
            domain = parsed.netloc.replace('www.', '')
            by_domain[domain].append(j)

        for domain, domain_jobs in sorted(by_domain.items(), key=lambda x: -len(x[1])):
            print(f"\n{'='*50}")
            print(f"{domain}: {len(domain_jobs)} jobs")
            print(f"{'='*50}")

            extract_js = EXTRACT_JS
            if 'microsoft' in domain:
                extract_js = MICROSOFT_EXTRACT_JS

            for j in domain_jobs:
                result = await enrich_job(page, j, extract_js)
                stats[result] += 1
                await asyncio.sleep(1.5)  # Rate limit between jobs

        await browser.close()

    print(f"\n{'='*50}")
    print(f"FINAL: {stats['enriched']} enriched, {stats['closed']} closed, {stats['failed']} failed")


if __name__ == '__main__':
    asyncio.run(main())
