"""Re-enrich jobs that failed initial enrichment.

Uses Playwright to visit career site URLs directly, detect closed jobs,
extract descriptions from live postings, and validate extraction quality.

Usage:
    python scripts/enrich_failed.py                    # Dry run (no DB writes)
    python scripts/enrich_failed.py --commit           # Write results to DB
    python scripts/enrich_failed.py --commit --headless # Headless mode
    python scripts/enrich_failed.py --category stripe  # Only process Stripe jobs
"""

import asyncio
import argparse
import json
import os
import re
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from difflib import SequenceMatcher
from typing import Optional
from urllib.parse import urlparse

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from supabase import create_client

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_KEY")

# Patterns that indicate a job posting is closed/removed
CLOSED_PATTERNS = [
    r"job\s+not\s+found",
    r"this\s+job\s+(has\s+been|may\s+have\s+been)\s+(removed|taken\s+down|closed|filled)",
    r"position\s+(has\s+been\s+)?(closed|filled|removed)",
    r"no\s+longer\s+(available|accepting|open)",
    r"page\s+not\s+found",
    r"404",
    r"this\s+role\s+is\s+no\s+longer",
    r"posting\s+has\s+expired",
    r"we\s+couldn.t\s+find\s+that\s+job",
    r"this\s+job\s+posting\s+is\s+no\s+longer",
]

# Minimum description length to consider valid
MIN_DESCRIPTION_LENGTH = 200

# Rate limit between page visits (seconds)
RATE_LIMIT_DELAY = (3.0, 6.0)

# ---------------------------------------------------------------------------
# Site-specific extractors (JavaScript to run in browser)
# ---------------------------------------------------------------------------

EXTRACTORS = {
    "stripe.com": """() => {
        // Stripe job pages have structured content in the main area
        const sections = document.querySelectorAll('h2, h3, p, li');
        const parts = [];
        let inJob = false;
        for (const el of sections) {
            const text = el.textContent.trim();
            if (!text) continue;
            // Skip navigation/footer content
            if (text.match(/^(Our opportunity|Life at Stripe|Benefits|University|Roles at Stripe|Products|Solutions|Developers|Resources|Company|Support|Sign in)$/i)) continue;
            if (text.startsWith('©')) continue;
            if (el.tagName === 'H2' && (text === 'Who we are' || text === "What you'll do" || text === "Who you are")) inJob = true;
            if (inJob || el.closest('[class*="Listing"]') || el.closest('main')) {
                parts.push(text);
            }
        }
        // Get salary/location info
        const meta = document.querySelectorAll('p');
        for (const p of meta) {
            const text = p.textContent.trim();
            if (text.match(/annual.*salary.*range/i) || text.match(/\\$[\\d,]+/)) {
                if (!parts.includes(text)) parts.push(text);
            }
        }
        return parts.length > 3 ? parts.join('\\n') : null;
    }""",

    "uber.com": """() => {
        // Uber careers uses React with data attributes
        const desc = document.querySelector('[data-testid="job-description"]')
            || document.querySelector('.job-description')
            || document.querySelector('[class*="JobDetail"]')
            || document.querySelector('main');
        if (desc) return desc.innerText;
        // Fallback: collect all content from main
        const main = document.querySelector('main') || document.querySelector('#__next');
        return main ? main.innerText : null;
    }""",

    "careers.google.com": """() => {
        // Google Careers uses Angular - check for job-not-found first
        const notFound = document.querySelector('h2');
        if (notFound && notFound.textContent.includes('Job not found')) return '__CLOSED__';
        const desc = document.querySelector('.job-description')
            || document.querySelector('[data-testid="job-description"]')
            || document.querySelector('main');
        return desc ? desc.innerText : null;
    }""",

    "careers.airbnb.com": """() => {
        // Airbnb careers uses tabpanel for job description
        const panel = document.querySelector('[role="tabpanel"]');
        if (panel && panel.innerText.length > 100) return panel.innerText;
        const desc = document.querySelector('[data-testid="job-description"]')
            || document.querySelector('.job-details')
            || document.querySelector('[class*="JobDescription"]')
            || document.querySelector('main');
        if (desc) return desc.innerText;
        // Check for closed
        const body = document.body.innerText;
        if (body.match(/position.*closed|no longer.*available|not found/i)) return '__CLOSED__';
        return null;
    }""",

    "careersatdoordash.com": """() => {
        // DoorDash custom careers site
        const desc = document.querySelector('#job-description')
            || document.querySelector('.job-details-content')
            || document.querySelector('[data-ui="job-description"]')
            || document.querySelector('section[data-testid*="job"]')
            || document.querySelector('[class*="description"]');
        if (desc) return desc.innerText;
        // Check for closed/redirect
        const body = document.body.innerText;
        if (body.match(/not found|no longer|page.*not.*exist/i)) return '__CLOSED__';
        const main = document.querySelector('main');
        return main ? main.innerText : null;
    }""",

    "brex.com": """() => {
        // Brex uses Greenhouse embed or custom page
        const desc = document.querySelector('#content')
            || document.querySelector('.job-description')
            || document.querySelector('[class*="posting"]')
            || document.querySelector('main');
        if (desc) return desc.innerText;
        const body = document.body.innerText;
        if (body.match(/not found|no longer/i)) return '__CLOSED__';
        return null;
    }""",

    "metacareers.com": """() => {
        // Meta careers - often requires login, check for login wall
        const loginWall = document.querySelector('[data-testid="login"]')
            || document.querySelector('input[name="email"]');
        if (loginWall) return '__BLOCKED__';
        const desc = document.querySelector('[data-testid="job-details"]')
            || document.querySelector('.job-details')
            || document.querySelector('[class*="jobDescription"]')
            || document.querySelector('[role="tabpanel"]')
            || document.querySelector('main');
        if (desc && desc.innerText.length > 100) return desc.innerText;
        const body = document.body.innerText;
        if (body.match(/not found|no longer|position.*closed|log in/i)) return '__BLOCKED__';
        return null;
    }""",

    "ats.rippling.com": """() => {
        // Rippling ATS - description is in a nested div structure
        // Look for the main content area containing About/Responsibilities/Requirements
        const allPs = document.querySelectorAll('p, li, h3');
        const parts = [];
        let inContent = false;
        for (const el of allPs) {
            const text = el.textContent.trim();
            if (!text) continue;
            if (text.match(/^(About|Responsibilities|Requirements|Job Benefits|What you|The role)/i)) inContent = true;
            if (inContent) parts.push(text);
        }
        if (parts.length > 5) return parts.join('\\n');
        // Fallback: try breadcrumb sibling content
        const nav = document.querySelector('nav[aria-label="Breadcrumb"]');
        if (nav && nav.parentElement) {
            const content = nav.parentElement.innerText;
            if (content && content.length > 200) return content;
        }
        const body = document.body.innerText;
        if (body.match(/not found|no longer/i)) return '__CLOSED__';
        return null;
    }""",

    "app.careerpuck.com": """() => {
        // CareerPuck (Lyft job board proxy)
        const desc = document.querySelector('.job-description')
            || document.querySelector('[class*="description"]')
            || document.querySelector('main');
        if (desc) return desc.innerText;
        const body = document.body.innerText;
        if (body.match(/not found|no longer/i)) return '__CLOSED__';
        return null;
    }""",

    "careers.alvarezandmarsal.com": """() => {
        // Alvarez & Marsal
        const desc = document.querySelector('.job-description')
            || document.querySelector('[class*="posting"]')
            || document.querySelector('[id*="description"]')
            || document.querySelector('article')
            || document.querySelector('main');
        if (desc) return desc.innerText;
        const body = document.body.innerText;
        if (body.match(/not found|no longer|access denied|403/i)) return '__BLOCKED__';
        return null;
    }""",

    "jobs.bureau.id": """() => {
        // Bureau - Ashby-powered, uses ashby_jid query param
        // Wait for Ashby widget to render
        const panel = document.querySelector('[role="tabpanel"]');
        if (panel && panel.innerText.length > 100) return panel.innerText;
        // Try Ashby embed selectors
        const desc = document.querySelector('[class*="description"]')
            || document.querySelector('[class*="ashby"]')
            || document.querySelector('.job-details')
            || document.querySelector('main');
        if (desc && desc.innerText.length > 100) return desc.innerText;
        const body = document.body.innerText;
        if (body.match(/not found|no longer/i)) return '__CLOSED__';
        return null;
    }""",
}

# Generic fallback extractor
GENERIC_EXTRACTOR = """() => {
    // Try JSON-LD first
    const jsonLd = document.querySelector('script[type="application/ld+json"]');
    if (jsonLd) {
        try {
            const data = JSON.parse(jsonLd.textContent);
            const desc = data.description || data.jobDescription;
            if (desc && desc.length > 100) return desc;
        } catch(e) {}
    }
    // Try common selectors
    const selectors = [
        '[role="tabpanel"]',
        '[data-testid="job-description"]',
        '.job-description', '#job-description',
        '[class*="jobDescription"]', '[class*="job-details"]',
        'article', 'main'
    ];
    for (const sel of selectors) {
        const el = document.querySelector(sel);
        if (el && el.innerText.length > 100) return el.innerText;
    }
    // Check for closed patterns
    const body = document.body.innerText.substring(0, 2000);
    if (body.match(/job\\s+not\\s+found|position.*closed|no longer.*available|page not found|404/i)) {
        return '__CLOSED__';
    }
    return null;
}"""


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def title_similarity(db_title: str, extracted_text: str) -> float:
    """Check if the job title appears in the extracted content."""
    if not db_title or not extracted_text:
        return 0.0
    db_title_lower = db_title.lower().strip()
    text_lower = extracted_text[:500].lower()

    # Exact match in first 500 chars
    if db_title_lower in text_lower:
        return 1.0

    # Check key words
    words = [w for w in db_title_lower.split() if len(w) > 3]
    if not words:
        return 0.5
    matches = sum(1 for w in words if w in text_lower)
    return matches / len(words)


def is_closed_content(text: str) -> bool:
    """Check if extracted text indicates the job is closed."""
    if not text:
        return False
    if text == "__CLOSED__" or text == "__BLOCKED__":
        return True
    text_lower = text.lower()[:2000]
    for pattern in CLOSED_PATTERNS:
        if re.search(pattern, text_lower):
            # Make sure it's not just a small match within a large description
            if len(text) < 500:
                return True
    return False


def validate_extraction(db_title: str, db_company: str, extracted_text: str) -> dict:
    """Validate extracted description quality.

    Returns dict with:
        valid: bool - whether extraction passes quality checks
        reason: str - explanation
        score: float - quality score 0-1
    """
    if not extracted_text:
        return {"valid": False, "reason": "no_content", "score": 0.0}

    if extracted_text in ("__CLOSED__", "__BLOCKED__"):
        return {"valid": False, "reason": extracted_text.strip("_").lower(), "score": 0.0}

    if is_closed_content(extracted_text):
        return {"valid": False, "reason": "closed_detected", "score": 0.0}

    if len(extracted_text) < MIN_DESCRIPTION_LENGTH:
        return {"valid": False, "reason": f"too_short ({len(extracted_text)} chars)", "score": 0.1}

    # Too long likely means we scraped an entire page instead of the job description
    if len(extracted_text) > 20000:
        return {"valid": False, "reason": f"too_long ({len(extracted_text)} chars, likely whole page)", "score": 0.1}

    # Title similarity
    title_sim = title_similarity(db_title, extracted_text)

    # Content quality signals
    has_responsibilities = bool(re.search(r"responsibilit|what you.ll do|duties|role", extracted_text, re.I))
    has_requirements = bool(re.search(r"require|qualif|experience|skills|who you are|minimum", extracted_text, re.I))
    has_company_name = db_company.lower() in extracted_text.lower() if db_company else False

    signals = [title_sim > 0.5, has_responsibilities, has_requirements, has_company_name]
    signal_score = sum(signals) / len(signals)

    # Length bonus (longer = more likely real)
    length_score = min(1.0, len(extracted_text) / 2000)

    score = 0.4 * title_sim + 0.35 * signal_score + 0.25 * length_score

    # Threshold
    if score >= 0.3 and len(extracted_text) >= MIN_DESCRIPTION_LENGTH:
        return {"valid": True, "reason": "passed", "score": round(score, 2)}
    else:
        return {"valid": False, "reason": f"low_quality (score={score:.2f})", "score": round(score, 2)}


# ---------------------------------------------------------------------------
# URL helpers
# ---------------------------------------------------------------------------

def normalize_url(url: str) -> str:
    """Ensure URL has https:// prefix."""
    if not url:
        return url
    if not url.startswith("http"):
        url = f"https://{url}"
    return url


def get_extractor_for_url(url: str) -> str:
    """Find the best extractor JS for a given URL."""
    parsed = urlparse(url)
    domain = parsed.netloc.lower()

    for key, extractor_js in EXTRACTORS.items():
        if key in domain:
            return extractor_js

    return GENERIC_EXTRACTOR


def categorize_url(url: str) -> str:
    """Categorize a URL into a site bucket."""
    url_lower = (url or "").lower()
    if "stripe.com" in url_lower: return "stripe"
    if "uber.com" in url_lower: return "uber"
    if "google.com" in url_lower: return "google"
    if "airbnb.com" in url_lower: return "airbnb"
    if "doordash" in url_lower: return "doordash"
    if "brex.com" in url_lower: return "brex"
    if "metacareers" in url_lower: return "meta"
    if "careerpuck" in url_lower: return "lyft"
    if "rippling" in url_lower: return "rippling"
    if "bureau.id" in url_lower: return "bureau"
    if "alvarezandmarsal" in url_lower: return "alvarez_marsal"
    return "other"


# ---------------------------------------------------------------------------
# Main enrichment logic
# ---------------------------------------------------------------------------

async def enrich_batch(jobs: list, headless: bool = False, commit: bool = False):
    """Enrich a batch of jobs using Playwright.

    Args:
        jobs: List of job dicts with id, title, company_name, canonical_url
        headless: Run browser headless
        commit: Actually write to DB (False = dry run)
    """
    from playwright.async_api import async_playwright

    if not jobs:
        print("No jobs to process.")
        return

    print(f"\n{'='*70}")
    print(f"  Enrichment Batch: {len(jobs)} jobs")
    print(f"  Mode: {'COMMIT' if commit else 'DRY RUN'}")
    print(f"  Headless: {headless}")
    print(f"{'='*70}\n")

    # Initialize Supabase
    supabase = None
    if commit:
        if not SUPABASE_URL or not SUPABASE_KEY:
            print("ERROR: SUPABASE_URL and SUPABASE_SERVICE_KEY must be set for commit mode")
            return
        supabase = create_client(SUPABASE_URL, SUPABASE_KEY)

    results = {
        "enriched": [],
        "closed": [],
        "blocked": [],
        "failed": [],
    }

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=headless)
        context = await browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
            viewport={"width": 1440, "height": 900},
        )
        page = await context.new_page()

        for i, job in enumerate(jobs):
            job_id = job["id"]
            title = job["title"]
            company = job["company_name"]
            url = normalize_url(job["canonical_url"])
            category = categorize_url(url)

            print(f"\n[{i+1}/{len(jobs)}] {company} -{title}")
            print(f"  URL: {url}")
            print(f"  Category: {category}")

            try:
                # Navigate with timeout
                response = await page.goto(url, wait_until="domcontentloaded", timeout=20000)
                status_code = response.status if response else None
                print(f"  HTTP: {status_code}")

                # Wait for dynamic content to load
                await page.wait_for_timeout(2000)

                # Check for redirect (job might have moved)
                final_url = page.url
                if final_url != url:
                    print(f"  Redirected -> {final_url}")

                # Detect redirects that indicate job was taken down
                closed_redirect = False
                close_reason = None

                if "error=true" in final_url or "error=Job+not+found" in final_url:
                    closed_redirect = True
                    close_reason = "ATS error redirect"
                elif final_url.rstrip("/").endswith("/job-search") or final_url.rstrip("/").endswith("/careers"):
                    # Redirected to general job search/careers page
                    closed_redirect = True
                    close_reason = "Redirected to general careers page"
                elif final_url.rstrip("/").endswith("/open-positions"):
                    closed_redirect = True
                    close_reason = "Redirected to open positions page"
                elif status_code == 404:
                    closed_redirect = True
                    close_reason = f"HTTP 404"

                if closed_redirect:
                    print(f"  [X] Job removed ({close_reason})")
                    results["closed"].append({
                        "id": job_id, "title": title, "company": company,
                    })
                    if commit and supabase:
                        supabase.table("jobs").update({
                            "enrichment_failure_reason": f"Closed - {close_reason} verified {datetime.now().strftime('%Y-%m-%d')}",
                        }).eq("id", job_id).execute()
                        print(f"  -> Marked as closed in DB")
                    import random
                    await asyncio.sleep(random.uniform(*RATE_LIMIT_DELAY))
                    continue

                # Get the appropriate extractor and run it
                extractor_js = get_extractor_for_url(url)
                extracted = await page.evaluate(extractor_js)

                # Validate extraction
                validation = validate_extraction(title, company, extracted)
                print(f"  Extraction: {validation['reason']} (score={validation['score']})")

                if validation["valid"]:
                    # Clean up HTML tags if present and trim
                    desc_text = extracted[:50000] if extracted else ""
                    if "<p>" in desc_text or "<li>" in desc_text or "<div>" in desc_text:
                        # Strip HTML tags but preserve line breaks
                        import re as _re
                        desc_text = _re.sub(r"<br\s*/?>", "\n", desc_text)
                        desc_text = _re.sub(r"</(p|div|li|h[1-6])>", "\n", desc_text)
                        desc_text = _re.sub(r"<[^>]+>", "", desc_text)
                        desc_text = _re.sub(r"\n{3,}", "\n\n", desc_text).strip()
                    print(f"  Description: {len(desc_text)} chars")
                    print(f"  Preview: {desc_text[:150]}...")

                    results["enriched"].append({
                        "id": job_id,
                        "title": title,
                        "company": company,
                        "description_length": len(desc_text),
                        "validation_score": validation["score"],
                    })

                    if commit and supabase:
                        supabase.table("jobs").update({
                            "description_full": desc_text,
                            "enriched_at": datetime.now(timezone.utc).isoformat(),
                            "enrichment_failure_reason": None,
                        }).eq("id", job_id).execute()
                        print(f"  [OK] COMMITTED to DB")

                elif validation["reason"] in ("closed", "closed_detected"):
                    results["closed"].append({
                        "id": job_id,
                        "title": title,
                        "company": company,
                    })
                    print(f"  [X] Job is CLOSED")

                    if commit and supabase:
                        supabase.table("jobs").update({
                            "enrichment_failure_reason": f"Closed - verified {datetime.now().strftime('%Y-%m-%d')}",
                        }).eq("id", job_id).execute()
                        print(f"  -> Marked as closed in DB")

                elif validation["reason"] == "blocked":
                    results["blocked"].append({
                        "id": job_id,
                        "title": title,
                        "company": company,
                    })
                    print(f"  [X] BLOCKED (anti-bot)")

                else:
                    results["failed"].append({
                        "id": job_id,
                        "title": title,
                        "company": company,
                        "reason": validation["reason"],
                        "score": validation["score"],
                    })
                    print(f"  [X] Failed: {validation['reason']}")

            except Exception as e:
                error_msg = str(e)[:200]
                print(f"  [X] ERROR: {error_msg}")

                if "timeout" in error_msg.lower() or "ERR_NAME_NOT_RESOLVED" in error_msg:
                    results["failed"].append({
                        "id": job_id,
                        "title": title,
                        "company": company,
                        "reason": f"error: {error_msg[:100]}",
                    })
                else:
                    results["failed"].append({
                        "id": job_id,
                        "title": title,
                        "company": company,
                        "reason": f"error: {error_msg[:100]}",
                    })

            # Rate limit
            import random
            delay = random.uniform(*RATE_LIMIT_DELAY)
            await asyncio.sleep(delay)

        await browser.close()

    # Summary
    print(f"\n{'='*70}")
    print(f"  RESULTS SUMMARY")
    print(f"{'='*70}")
    print(f"  Enriched:  {len(results['enriched'])}")
    print(f"  Closed:    {len(results['closed'])}")
    print(f"  Blocked:   {len(results['blocked'])}")
    print(f"  Failed:    {len(results['failed'])}")
    print()

    if results["enriched"]:
        print("  ENRICHED:")
        for r in results["enriched"]:
            print(f"    [OK] {r['company']} - {r['title']} ({r['description_length']} chars, score={r['validation_score']})")

    if results["closed"]:
        print("\n  CLOSED:")
        for r in results["closed"]:
            print(f"    [X] {r['company']} - {r['title']}")

    if results["blocked"]:
        print("\n  BLOCKED:")
        for r in results["blocked"]:
            print(f"    [!] {r['company']} - {r['title']}")

    if results["failed"]:
        print("\n  FAILED:")
        for r in results["failed"]:
            print(f"    [X] {r['company']} - {r['title']} - {r.get('reason', 'unknown')}")

    return results


def fetch_failed_jobs(category: str = None) -> list:
    """Fetch failed enrichment jobs from Supabase.

    Excludes Greenhouse/Lever 404s and Ashby no-description (confirmed closed).
    """
    if not SUPABASE_URL or not SUPABASE_KEY:
        print("ERROR: Set SUPABASE_URL and SUPABASE_SERVICE_KEY env vars")
        sys.exit(1)

    supabase = create_client(SUPABASE_URL, SUPABASE_KEY)

    # Fetch all jobs with enrichment failures
    query = (
        supabase.table("jobs")
        .select("id, title, company_name, canonical_url, enrichment_failure_reason, source")
        .not_.is_("enrichment_failure_reason", "null")
        .is_("description_full", "null")
    )
    result = query.execute()
    jobs = result.data

    # Filter out known-closed categories
    recoverable = []
    for j in jobs:
        reason = j.get("enrichment_failure_reason", "")
        # Skip already-processed jobs marked as closed
        if reason.startswith("Closed"):
            continue
        # Skip specific Greenhouse/Lever 404s (job ID in message = confirmed closed)
        if re.match(r"(Greenhouse|Lever) 404 - job \d+", reason):
            continue
        # Skip Ashby "No description found" (confirmed closed via browser tests)
        if "No description found for job ID" in reason:
            continue
        recoverable.append(j)

    # Apply category filter
    if category:
        recoverable = [j for j in recoverable if categorize_url(j.get("canonical_url", "")) == category]

    print(f"Fetched {len(jobs)} total failed, {len(recoverable)} recoverable")

    if category:
        print(f"Filtered to category: {category}")

    # Show distribution
    cats = Counter(categorize_url(j.get("canonical_url", "")) for j in recoverable)
    for cat, count in cats.most_common():
        print(f"  {cat}: {count}")

    return recoverable


async def main():
    parser = argparse.ArgumentParser(description="Re-enrich failed job enrichments")
    parser.add_argument("--commit", action="store_true", help="Write results to DB (default: dry run)")
    parser.add_argument("--headless", action="store_true", help="Run browser headless")
    parser.add_argument("--category", type=str, help="Only process jobs from this site category")
    parser.add_argument("--limit", type=int, default=50, help="Max jobs to process")
    args = parser.parse_args()

    jobs = fetch_failed_jobs(category=args.category)

    if args.limit and len(jobs) > args.limit:
        print(f"Limiting to {args.limit} jobs (of {len(jobs)})")
        jobs = jobs[:args.limit]

    results = await enrich_batch(jobs, headless=args.headless, commit=args.commit)
    return results


if __name__ == "__main__":
    # Load .env
    from dotenv import load_dotenv
    load_dotenv()
    # Re-read after dotenv
    SUPABASE_URL = os.environ.get("SUPABASE_URL")
    SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_KEY")

    asyncio.run(main())
