#!/usr/bin/env python3
"""
Unified multi-ATS CommonCrawl discovery script.

Discovers job boards on Greenhouse, Lever, and Ashby via the Common Crawl CDX
API, validates each board against the provider's posting API, scans for
relevant Strategy & Ops titles, compares against the current Supabase database,
and generates a JSON discovery report.

Supersedes the single-provider discover_ashby_boards.py with a provider
abstraction layer that handles all three ATS systems through the same
6-phase pipeline.

Usage:
    # Run for a single provider
    python scripts/discover_ats_boards.py --provider greenhouse
    python scripts/discover_ats_boards.py --provider lever
    python scripts/discover_ats_boards.py --provider ashby

    # Run for all providers sequentially
    python scripts/discover_ats_boards.py --provider all

    # Skip crawl / validation, use cached data
    python scripts/discover_ats_boards.py --provider lever --skip-crawl --limit 50
    python scripts/discover_ats_boards.py --provider greenhouse --skip-crawl --skip-validate

    # Insert new relevant companies into Supabase
    python scripts/discover_ats_boards.py --provider ashby --skip-crawl --insert
"""

import argparse
import json
import logging
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parent.parent
REPORTS_DIR = PROJECT_ROOT / "reports"

# Recent CC indexes (Greenhouse, Ashby — these providers are indexed in current crawls)
CC_INDEXES = ["CC-MAIN-2026-12", "CC-MAIN-2026-08", "CC-MAIN-2026-04"]

# Lever blocks crawlers in recent indexes. Older crawls (2023-2025) have the data.
CC_INDEXES_LEVER = [
    "CC-MAIN-2025-21", "CC-MAIN-2025-08",
    "CC-MAIN-2024-51", "CC-MAIN-2024-42", "CC-MAIN-2024-33", "CC-MAIN-2024-22", "CC-MAIN-2024-10",
    "CC-MAIN-2023-50", "CC-MAIN-2023-40", "CC-MAIN-2023-23", "CC-MAIN-2023-14", "CC-MAIN-2023-06",
]

CC_CDX_URL = "https://index.commoncrawl.org/{index}-index"
CC_CDX_LIMIT = 50000

VALIDATION_CACHE_TTL_DAYS = 7
MAX_RETRIES = 3
BACKOFF_BASE_SECONDS = 2
PROGRESSIVE_SAVE_INTERVAL = 500
MAX_CACHED_TITLES = 100
MAX_CACHED_LOCATIONS = 50

# Title keywords for relevance scan — synced from seed_source_parameters.py
# These must match the pipeline's global_filters in Supabase.
TITLE_INCLUDE = [
    # Core S&O
    "strategy", "operations", "bizops", "biz ops", "chief of staff",
    "strategic", "general manager", "program manager", "s&o",
    "business operations", "corporate development", "corp dev",
    "planning", "transformation", "initiatives", "special projects",
    "head of", "director of ops", "vp operations",
    # VC/PE operating roles
    "operating partner", "portfolio operations", "portfolio strategy",
    "entrepreneur in residence", "venture operations", "value creation",
    # Internal consulting
    "internal consulting", "strategic programs",
    # Marketplace/Platform
    "pricing strategy",
    # Transformation
    "digital transformation", "business transformation",
    # Innovation & New Ventures
    "new ventures", "business incubation", "strategic ventures",
    # M&A adjacent
    "post-merger integration",
    # AI/Agent PM roles
    "ai agent", "agent builder", "agent platform", "agent ops",
    "llm product", "ml product", "ai operations",
    "automation manager", "automation lead", "head of automation",
    # Product roles
    "product manager", "product ops", "product operations",
    # Growth roles
    "growth ops", "growth operations", "head of growth",
    # Consulting-adjacent
    "strategy consultant", "engagement manager",
    # Legacy (kept for backward compat)
    "revenue operations", "revops", "business manager", "gm", "cos",
]

TITLE_EXCLUDE = [
    # Engineering / Technical
    "engineer", "developer", "architect", "designer", "devops", "sre", "qa", "test",
    "frontend", "backend", "full stack", "fullstack", "ios", "android",
    "data scientist", "data analyst", "machine learning", "ml engineer", "ai engineer",
    "security analyst", "security engineer", "cybersecurity",
    "network engineer", "systems administrator", "sysadmin", "dba", "database administrator",
    "product designer", "ui/ux", "ux researcher", "graphic design", "visual design",
    "scrum master", "agile coach",
    # Recruiting / HR / People Ops
    "recruiter", "recruiting", "talent acquisition", "sourcing",
    "people ops", "people operations", "hr ops",
    # Sales / BD
    "sales", "account executive", "account manager", "business development", "bdr", "sdr",
    # Marketing
    "marketing", "content", "seo", "sem", "social media", "copywriter", "brand",
    # Support / Customer
    "support", "customer service", "customer success", "help desk",
    "community manager", "community specialist",
    # Legal / Compliance
    "compliance", "legal", "counsel", "paralegal", "attorney",
    # Finance / Accounting
    "accounting", "accountant", "bookkeeper", "payroll", "tax",
    # Healthcare
    "nurse", "physician", "therapist", "clinician", "pharmacist", "dental",
    # Trades / Manual
    "mechanic", "technician", "electrician", "plumber", "hvac", "welder",
    "driver", "warehouse", "forklift", "shipping", "receiving",
    # Junior / Entry-level / Internship
    "intern", "internship", "entry level", "junior",
    # Seniority / Function mismatch
    "associate", "coordinator", "specialist", "supervisor",
    "analyst", "executive assistant", "instructor",
    "construction", "inventory", "category manager",
    # Research / Science
    "research", "researcher", "scientist",
    # Training / Education
    "training", "trainer", "education", "fluency",
    # Healthcare / Clinical
    "clinical", "medical",
    # Media / Creative
    "communications", "creative", "editor", "video",
    # Industry-specific
    "manufacturing", "production", "real estate", "insurance", "loan",
    "supply chain", "procurement", "regulatory", "reliability",
    # Misc function mismatch
    "representative", "assistant", "expert", "demand", "advanced",
]

# Context-specific exclusions: if title contains key AND any qualifier, exclude even if rescued
TITLE_CONTEXT_EXCLUDES = {
    "operations": [
        "retail", "warehouse", "store", "forklift", "shipping", "receiving",
        "logistics", "manufacturing", "plant",
        "culinary", "hotel", "restaurant", "food", "hospitality",
        "brewery", "brewhouse", "coffee", "catering", "kitchen",
        "pickup", "copack", "production", "transportation", "delivery",
        "facility", "building", "janitorial", "community program", "school",
        "people", "it", "security", "marketing",
        "associate", "analyst", "engineer", "specialist", "intern",
        "supervisor", "data", "technician", "coordinator",
    ],
    "program manager": [
        "recruiting", "university", "campus", "talent acquisition", "training", "learning",
        "customer support", "customer success", "customer service", "customer experience",
        "compliance", "marketing",
    ],
    "general manager": [
        "store", "retail", "restaurant", "hotel", "property", "branch",
        "logistics", "transportation", "distribution", "food", "beverage",
        "construction",
    ],
    "head of": [
        "people", "hr", "talent", "finance", "accounting",
        "legal", "compliance", "security", "facilities", "chaos",
        "engineering", "design", "ai", "sales", "content", "marketing",
        "internal audit", "machine learning", "construction", "recruiting",
        "communications", "customer success", "support", "brand",
        "public relations", "implementation", "tax",
    ],
    "strategic": [
        "account", "retail partner", "sourcing", "buyer",
        "sales", "customer", "success", "marketing", "finance", "regional",
    ],
    "planning": ["engineer", "software", "motion"],
}

# Ashby GraphQL query for company name enrichment
ASHBY_GRAPHQL_URL = "https://jobs.ashbyhq.com/api/non-user-graphql"
ASHBY_GRAPHQL_QUERY = """query ApiOrganizationFromHostedJobsPageName($organizationHostedJobsPageName: String!) {
  organization: organizationFromHostedJobsPageName(organizationHostedJobsPageName: $organizationHostedJobsPageName) {
    name
  }
}"""

# Lever title suffixes to strip during name enrichment
LEVER_TITLE_SUFFIXES = [
    " - Job Listings",
    " - Jobs",
    " - Lever",
    " Jobs",
    " Careers",
    " | Lever",
]


# ---------------------------------------------------------------------------
# Provider Abstraction
# ---------------------------------------------------------------------------


@dataclass
class ATSProvider:
    """Configuration for a single ATS provider."""

    name: str
    cc_domains: list[str]
    slug_blacklist: set[str]
    validate_url_template: str
    careers_url_template: str
    request_delay: float
    max_workers: int
    valid_hosts: list[str] = field(default_factory=list)

    @property
    def slug_cache_path(self) -> Path:
        return PROJECT_ROOT / f"_{self.name}_slugs_from_cc.json"

    @property
    def validation_cache_path(self) -> Path:
        return PROJECT_ROOT / f"_{self.name}_validation_cache.json"


GREENHOUSE = ATSProvider(
    name="greenhouse",
    cc_domains=[
        "boards.greenhouse.io/*",
        "job-boards.greenhouse.io/*",
        "job-boards.eu.greenhouse.io/*",
    ],
    slug_blacklist={
        "api", "embed", "departments", "jobs", "inclusion", "people",
        "static", "favicon.ico", "robots.txt", "sitemap.xml",
    },
    validate_url_template="https://boards-api.greenhouse.io/v1/boards/{token}/jobs",
    careers_url_template="https://boards.greenhouse.io/{token}",
    request_delay=0.5,
    max_workers=3,
    valid_hosts=[
        "boards.greenhouse.io",
        "job-boards.greenhouse.io",
        "job-boards.eu.greenhouse.io",
    ],
)

LEVER = ATSProvider(
    name="lever",
    cc_domains=["jobs.lever.co/*"],
    slug_blacklist={
        "api", "apply", "commit", "_next", "static",
        "favicon.ico", "robots.txt",
    },
    validate_url_template="https://api.lever.co/v0/postings/{token}?mode=json",
    careers_url_template="https://jobs.lever.co/{token}",
    request_delay=0.3,
    max_workers=5,
    valid_hosts=["jobs.lever.co"],
)

ASHBY = ATSProvider(
    name="ashby",
    cc_domains=["jobs.ashbyhq.com/*"],
    slug_blacklist={"api", "_next", "static", "favicon.ico", "robots.txt"},
    validate_url_template="https://api.ashbyhq.com/posting-api/job-board/{token}?includeCompensation=true",
    careers_url_template="https://jobs.ashbyhq.com/{token}",
    request_delay=0.3,
    max_workers=5,
    valid_hosts=["jobs.ashbyhq.com", "www.jobs.ashbyhq.com"],
)

GEM = ATSProvider(
    name="gem",
    cc_domains=["jobs.gem.com/*"],
    slug_blacklist={"api", "static", "favicon.ico", "robots.txt", "docs"},
    validate_url_template="https://api.gem.com/job_board/v0/{token}/job_posts/",
    careers_url_template="https://jobs.gem.com/{token}",
    request_delay=0.3,
    max_workers=5,
    valid_hosts=["jobs.gem.com"],
)

WORKABLE = ATSProvider(
    name="workable",
    cc_domains=["apply.workable.com/*"],
    slug_blacklist={
        "api", "j", "static", "favicon.ico", "robots.txt",
        "privacy", "terms", "sitemap", "auth",
    },
    validate_url_template="https://apply.workable.com/api/v1/widget/accounts/{token}",
    careers_url_template="https://apply.workable.com/{token}",
    request_delay=0.5,
    max_workers=3,
    valid_hosts=["apply.workable.com"],
)

RECRUITEE = ATSProvider(
    name="recruitee",
    cc_domains=["*.recruitee.com/*"],
    slug_blacklist={
        "api", "app", "www", "static", "docs", "help", "support",
        "blog", "career", "careers", "status", "auth",
    },
    validate_url_template="https://{token}.recruitee.com/api/offers",
    careers_url_template="https://{token}.recruitee.com",
    request_delay=0.3,
    max_workers=5,
    valid_hosts=[],  # subdomain-based — special handling
)

PINPOINT = ATSProvider(
    name="pinpoint",
    cc_domains=["*.pinpointhq.com/*"],
    slug_blacklist={
        "api", "app", "www", "static", "docs", "help", "support",
        "blog", "auth",
    },
    validate_url_template="https://{token}.pinpointhq.com/postings.json",
    careers_url_template="https://{token}.pinpointhq.com",
    request_delay=0.3,
    max_workers=5,
    valid_hosts=[],  # subdomain-based — special handling
)

PROVIDERS = {
    "greenhouse": GREENHOUSE, "lever": LEVER, "ashby": ASHBY,
    "gem": GEM, "workable": WORKABLE, "recruitee": RECRUITEE, "pinpoint": PINPOINT,
}


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("ats_discovery")


# ---------------------------------------------------------------------------
# Thread-safe rate limiter (per-provider)
# ---------------------------------------------------------------------------

_rate_locks: dict[str, threading.Lock] = {}
_last_request_times: dict[str, float] = {}


def _get_rate_lock(provider_name: str) -> threading.Lock:
    """Get or create a rate limit lock for a provider."""
    if provider_name not in _rate_locks:
        _rate_locks[provider_name] = threading.Lock()
        _last_request_times[provider_name] = 0.0
    return _rate_locks[provider_name]


def _rate_limited_get(url: str, provider: ATSProvider, **kwargs) -> requests.Response:
    """GET with per-call delay enforced across threads for the provider."""
    lock = _get_rate_lock(provider.name)
    with lock:
        now = time.monotonic()
        wait = provider.request_delay - (now - _last_request_times.get(provider.name, 0.0))
        if wait > 0:
            time.sleep(wait)
        _last_request_times[provider.name] = time.monotonic()

    return requests.get(url, timeout=30, **kwargs)


def _rate_limited_post(url: str, provider: ATSProvider, **kwargs) -> requests.Response:
    """POST with per-call delay enforced across threads for the provider."""
    lock = _get_rate_lock(provider.name)
    with lock:
        now = time.monotonic()
        wait = provider.request_delay - (now - _last_request_times.get(provider.name, 0.0))
        if wait > 0:
            time.sleep(wait)
        _last_request_times[provider.name] = time.monotonic()

    return requests.post(url, timeout=30, **kwargs)


# ---------------------------------------------------------------------------
# Phase 1: Slug Discovery from Common Crawl
# ---------------------------------------------------------------------------


def extract_slug_greenhouse(raw_url: str) -> str | None:
    """Extract the company slug from a Greenhouse URL."""
    try:
        parsed = urlparse(raw_url)
    except Exception:
        return None

    if parsed.hostname not in GREENHOUSE.valid_hosts:
        return None

    parts = [p for p in parsed.path.strip("/").split("/") if p]
    if not parts:
        return None

    slug = parts[0].lower()

    if slug in GREENHOUSE.slug_blacklist:
        return None
    if "." in slug or "%" in slug:
        return None
    if len(slug) < 2:
        return None
    # Reject numeric-only strings (job IDs, not company slugs)
    if slug.isdigit():
        return None

    return slug


def extract_slug_lever(raw_url: str) -> str | None:
    """Extract the company slug from a Lever URL."""
    try:
        parsed = urlparse(raw_url)
    except Exception:
        return None

    if parsed.hostname not in LEVER.valid_hosts:
        return None

    parts = [p for p in parsed.path.strip("/").split("/") if p]
    if not parts:
        return None

    slug = parts[0].lower()

    if slug in LEVER.slug_blacklist:
        return None
    if "." in slug or "%" in slug:
        return None
    if len(slug) < 2:
        return None
    if slug.isdigit():
        return None

    return slug


def extract_slug_ashby(raw_url: str) -> str | None:
    """Extract the company slug from a jobs.ashbyhq.com URL."""
    try:
        parsed = urlparse(raw_url)
    except Exception:
        return None

    if parsed.hostname not in ASHBY.valid_hosts:
        return None

    parts = [p for p in parsed.path.strip("/").split("/") if p]
    if not parts:
        return None

    slug = parts[0].lower()

    if slug in ASHBY.slug_blacklist:
        return None
    if "." in slug or "%" in slug:
        return None
    if len(slug) < 2:
        return None

    return slug


# Map provider names to their slug extractors
def extract_slug_gem(raw_url: str) -> str | None:
    """Extract the company slug from a jobs.gem.com URL."""
    try:
        parsed = urlparse(raw_url)
    except Exception:
        return None
    if parsed.hostname not in GEM.valid_hosts:
        return None
    parts = [p for p in parsed.path.strip("/").split("/") if p]
    if not parts:
        return None
    slug = parts[0].lower()
    if slug in GEM.slug_blacklist or slug.isdigit() or len(slug) < 2:
        return None
    return slug


def extract_slug_workable(raw_url: str) -> str | None:
    """Extract the company slug from an apply.workable.com URL."""
    try:
        parsed = urlparse(raw_url)
    except Exception:
        return None
    if parsed.hostname not in WORKABLE.valid_hosts:
        return None
    parts = [p for p in parsed.path.strip("/").split("/") if p]
    if not parts:
        return None
    slug = parts[0].lower()
    if slug in WORKABLE.slug_blacklist or slug.isdigit() or len(slug) < 2:
        return None
    return slug


def extract_slug_recruitee(raw_url: str) -> str | None:
    """Extract the company slug from a {slug}.recruitee.com subdomain."""
    try:
        parsed = urlparse(raw_url)
    except Exception:
        return None
    hostname = (parsed.hostname or "").lower()
    if not hostname.endswith(".recruitee.com"):
        return None
    slug = hostname.replace(".recruitee.com", "")
    if not slug or slug in RECRUITEE.slug_blacklist or slug.isdigit() or len(slug) < 2:
        return None
    return slug


def extract_slug_pinpoint(raw_url: str) -> str | None:
    """Extract the company slug from a {slug}.pinpointhq.com subdomain."""
    try:
        parsed = urlparse(raw_url)
    except Exception:
        return None
    hostname = (parsed.hostname or "").lower()
    if not hostname.endswith(".pinpointhq.com"):
        return None
    slug = hostname.replace(".pinpointhq.com", "")
    if not slug or slug in PINPOINT.slug_blacklist or slug.isdigit() or len(slug) < 2:
        return None
    return slug


_SLUG_EXTRACTORS = {
    "greenhouse": extract_slug_greenhouse,
    "lever": extract_slug_lever,
    "ashby": extract_slug_ashby,
    "gem": extract_slug_gem,
    "workable": extract_slug_workable,
    "recruitee": extract_slug_recruitee,
    "pinpoint": extract_slug_pinpoint,
}


def discover_slugs_from_commoncrawl(provider: ATSProvider) -> set[str]:
    """Query Common Crawl CDX API and extract company slugs for a provider."""
    all_slugs: set[str] = set()
    extract_fn = _SLUG_EXTRACTORS[provider.name]

    # Lever needs older indexes (blocks crawlers in recent ones)
    indexes = CC_INDEXES_LEVER if provider.name == "lever" else CC_INDEXES

    for index in indexes:
        for domain in provider.cc_domains:
            url = CC_CDX_URL.format(index=index)
            params = {
                "url": domain,
                "output": "json",
                "fl": "url",
                "limit": CC_CDX_LIMIT,
            }
            log.info("Querying Common Crawl %s for %s ...", index, domain)
            try:
                resp = requests.get(url, params=params, timeout=120)
                if resp.status_code == 404:
                    log.warning("Index %s not found, trying next.", index)
                    continue
                resp.raise_for_status()
            except requests.RequestException as exc:
                log.warning("Failed to query %s / %s: %s", index, domain, exc)
                continue

            # Parse JSON-lines response
            count_before = len(all_slugs)
            for line in resp.text.strip().splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                raw_url = record.get("url", "")
                slug = extract_fn(raw_url)
                if slug:
                    all_slugs.add(slug)

            new = len(all_slugs) - count_before
            log.info("  %s / %s yielded %d new slugs (total unique: %d)", index, domain, new, len(all_slugs))

    log.info("Common Crawl total for %s: %d unique slugs", provider.name, len(all_slugs))
    return all_slugs


def merge_and_save_slugs(new_slugs: set[str], provider: ATSProvider) -> set[str]:
    """Merge new slugs with cached file, save back, return union."""
    cache_path = provider.slug_cache_path
    existing: set[str] = set()
    if cache_path.exists():
        try:
            data = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                existing = set(data)
                log.info("Loaded %d cached slugs from %s", len(existing), cache_path.name)
        except (json.JSONDecodeError, OSError) as exc:
            log.warning("Could not read slug cache: %s", exc)

    merged = existing | new_slugs
    log.info(
        "Merged: %d existing + %d new = %d total (net new: %d)",
        len(existing),
        len(new_slugs),
        len(merged),
        len(merged) - len(existing),
    )

    cache_path.write_text(
        json.dumps(sorted(merged), indent=2) + "\n", encoding="utf-8"
    )
    return merged


# ---------------------------------------------------------------------------
# Phase 2: Validate Slugs Against Posting API
# ---------------------------------------------------------------------------


def load_validation_cache(provider: ATSProvider) -> dict[str, dict]:
    """Load validation cache, dropping expired entries."""
    cache_path = provider.validation_cache_path
    if not cache_path.exists():
        return {}
    try:
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}

    cutoff = (datetime.now(tz=timezone.utc) - timedelta(days=VALIDATION_CACHE_TTL_DAYS)).isoformat()
    fresh = {}
    expired = 0
    for slug, entry in raw.items():
        if entry.get("validated_at", "") >= cutoff:
            fresh[slug] = entry
        else:
            expired += 1

    if expired:
        log.info("Validation cache: %d fresh, %d expired (dropped)", len(fresh), expired)
    else:
        log.info("Validation cache: %d entries loaded", len(fresh))
    return fresh


def save_validation_cache(cache: dict[str, dict], provider: ATSProvider) -> None:
    """Persist validation cache to disk."""
    provider.validation_cache_path.write_text(
        json.dumps(cache, indent=2, default=str) + "\n", encoding="utf-8"
    )


def _now_iso() -> str:
    """Return current UTC time as ISO string."""
    return datetime.now(tz=timezone.utc).isoformat()


def validate_single_greenhouse(token: str) -> dict:
    """Validate one slug against the Greenhouse Posting API."""
    url = GREENHOUSE.validate_url_template.format(token=token)

    for attempt in range(MAX_RETRIES + 1):
        try:
            resp = _rate_limited_get(url, GREENHOUSE)
        except requests.RequestException as exc:
            return {"status": "error", "error": str(exc), "validated_at": _now_iso()}

        if resp.status_code == 429:
            if attempt < MAX_RETRIES:
                backoff = BACKOFF_BASE_SECONDS * (2 ** attempt)
                log.warning("429 for %s, backing off %ds (attempt %d)", token, backoff, attempt + 1)
                time.sleep(backoff)
                continue
            else:
                return {"status": "rate_limited", "validated_at": _now_iso()}

        # Greenhouse-specific: retry once on HTTP 500
        if resp.status_code == 500:
            if attempt < 1:
                log.warning("500 for %s, retrying once after 3s", token)
                time.sleep(3)
                continue
            else:
                return {"status": "error", "error": "HTTP 500 (after retry)", "validated_at": _now_iso()}

        if resp.status_code == 404:
            return {"status": "dead", "validated_at": _now_iso()}

        if resp.status_code != 200:
            return {"status": "error", "error": f"HTTP {resp.status_code}", "validated_at": _now_iso()}

        # 200 OK
        try:
            data = resp.json()
        except (json.JSONDecodeError, ValueError):
            return {"status": "error", "error": "Invalid JSON", "validated_at": _now_iso()}

        jobs = data.get("jobs", [])
        if not jobs:
            return {"status": "dormant", "job_count": 0, "validated_at": _now_iso()}

        titles = [j.get("title", "") for j in jobs][:MAX_CACHED_TITLES]
        locations = list({
            j.get("location", {}).get("name", "")
            for j in jobs
            if j.get("location", {}).get("name")
        })[:MAX_CACHED_LOCATIONS]

        return {
            "status": "active",
            "job_count": len(jobs),
            "titles": titles,
            "locations": locations,
            "validated_at": _now_iso(),
        }

    return {"status": "error", "error": "Max retries exhausted", "validated_at": _now_iso()}


def validate_single_lever(token: str) -> dict:
    """Validate one slug against the Lever Posting API."""
    url = LEVER.validate_url_template.format(token=token)

    for attempt in range(MAX_RETRIES + 1):
        try:
            resp = _rate_limited_get(url, LEVER)
        except requests.RequestException as exc:
            return {"status": "error", "error": str(exc), "validated_at": _now_iso()}

        if resp.status_code == 429:
            if attempt < MAX_RETRIES:
                backoff = BACKOFF_BASE_SECONDS * (2 ** attempt)
                log.warning("429 for %s, backing off %ds (attempt %d)", token, backoff, attempt + 1)
                time.sleep(backoff)
                continue
            else:
                return {"status": "rate_limited", "validated_at": _now_iso()}

        if resp.status_code == 404:
            return {"status": "dead", "validated_at": _now_iso()}

        if resp.status_code != 200:
            return {"status": "error", "error": f"HTTP {resp.status_code}", "validated_at": _now_iso()}

        # 200 OK — Lever returns a flat array
        try:
            data = resp.json()
        except (json.JSONDecodeError, ValueError):
            return {"status": "error", "error": "Invalid JSON", "validated_at": _now_iso()}

        # Lever returns [] for empty boards, not {"jobs": []}
        if not isinstance(data, list) or not data:
            return {"status": "dormant", "job_count": 0, "validated_at": _now_iso()}

        titles = [j.get("text", "") for j in data][:MAX_CACHED_TITLES]
        locations = list({
            j.get("categories", {}).get("location", "")
            for j in data
            if j.get("categories", {}).get("location")
        })[:MAX_CACHED_LOCATIONS]

        return {
            "status": "active",
            "job_count": len(data),
            "titles": titles,
            "locations": locations,
            "validated_at": _now_iso(),
        }

    return {"status": "error", "error": "Max retries exhausted", "validated_at": _now_iso()}


def validate_single_ashby(token: str) -> dict:
    """Validate one slug against the Ashby Posting API."""
    url = ASHBY.validate_url_template.format(token=token)

    for attempt in range(MAX_RETRIES + 1):
        try:
            resp = _rate_limited_get(url, ASHBY)
        except requests.RequestException as exc:
            return {"status": "error", "error": str(exc), "validated_at": _now_iso()}

        if resp.status_code == 429:
            if attempt < MAX_RETRIES:
                backoff = BACKOFF_BASE_SECONDS * (2 ** attempt)
                log.warning("429 for %s, backing off %ds (attempt %d)", token, backoff, attempt + 1)
                time.sleep(backoff)
                continue
            else:
                return {"status": "rate_limited", "validated_at": _now_iso()}

        if resp.status_code == 404:
            return {"status": "dead", "validated_at": _now_iso()}

        if resp.status_code != 200:
            return {"status": "error", "error": f"HTTP {resp.status_code}", "validated_at": _now_iso()}

        # 200 OK
        try:
            data = resp.json()
        except (json.JSONDecodeError, ValueError):
            return {"status": "error", "error": "Invalid JSON", "validated_at": _now_iso()}

        jobs = data.get("jobs", [])
        if not jobs:
            return {"status": "dormant", "job_count": 0, "validated_at": _now_iso()}

        titles = [j.get("title", "") for j in jobs][:MAX_CACHED_TITLES]
        locations = list({
            j.get("location", "")
            for j in jobs
            if j.get("location")
        })[:MAX_CACHED_LOCATIONS]

        return {
            "status": "active",
            "job_count": len(jobs),
            "titles": titles,
            "locations": locations,
            "validated_at": _now_iso(),
        }

    return {"status": "error", "error": "Max retries exhausted", "validated_at": _now_iso()}


def validate_single_gem(token: str) -> dict:
    """Validate one slug against the Gem Job Board API."""
    url = GEM.validate_url_template.format(token=token)
    for attempt in range(MAX_RETRIES + 1):
        try:
            resp = _rate_limited_get(url, GEM)
        except requests.RequestException as exc:
            return {"status": "error", "error": str(exc), "validated_at": _now_iso()}
        if resp.status_code == 429:
            if attempt < MAX_RETRIES:
                time.sleep(BACKOFF_BASE_SECONDS * (2 ** attempt))
                continue
            return {"status": "rate_limited", "validated_at": _now_iso()}
        if resp.status_code == 404:
            return {"status": "dead", "validated_at": _now_iso()}
        if resp.status_code != 200:
            return {"status": "error", "error": f"HTTP {resp.status_code}", "validated_at": _now_iso()}
        try:
            data = resp.json()
        except (json.JSONDecodeError, ValueError):
            return {"status": "error", "error": "Invalid JSON", "validated_at": _now_iso()}
        jobs = data if isinstance(data, list) else []
        if not jobs:
            return {"status": "dormant", "job_count": 0, "validated_at": _now_iso()}
        titles = [j.get("title", "") for j in jobs][:MAX_CACHED_TITLES]
        locations = list({j.get("location", {}).get("name", "") for j in jobs if j.get("location", {}).get("name")})[:MAX_CACHED_LOCATIONS]
        return {"status": "active", "job_count": len(jobs), "titles": titles, "locations": locations, "validated_at": _now_iso()}
    return {"status": "error", "error": "Max retries exhausted", "validated_at": _now_iso()}


def validate_single_workable(token: str) -> dict:
    """Validate one slug against the Workable Widget API."""
    url = WORKABLE.validate_url_template.format(token=token)
    for attempt in range(MAX_RETRIES + 1):
        try:
            resp = _rate_limited_get(url, WORKABLE)
        except requests.RequestException as exc:
            return {"status": "error", "error": str(exc), "validated_at": _now_iso()}
        if resp.status_code == 429:
            if attempt < MAX_RETRIES:
                time.sleep(BACKOFF_BASE_SECONDS * (2 ** attempt))
                continue
            return {"status": "rate_limited", "validated_at": _now_iso()}
        if resp.status_code == 404:
            return {"status": "dead", "validated_at": _now_iso()}
        if resp.status_code != 200:
            return {"status": "error", "error": f"HTTP {resp.status_code}", "validated_at": _now_iso()}
        try:
            data = resp.json()
        except (json.JSONDecodeError, ValueError):
            return {"status": "error", "error": "Invalid JSON", "validated_at": _now_iso()}
        # Workable returns {"name": "...", "jobs": [...]}
        jobs = data.get("jobs", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        if not jobs:
            return {"status": "dormant", "job_count": 0, "validated_at": _now_iso()}
        titles = [j.get("title", "") for j in jobs][:MAX_CACHED_TITLES]
        locations = list({j.get("city", "") for j in jobs if j.get("city")})[:MAX_CACHED_LOCATIONS]
        return {"status": "active", "job_count": len(jobs), "titles": titles, "locations": locations, "validated_at": _now_iso()}
    return {"status": "error", "error": "Max retries exhausted", "validated_at": _now_iso()}


def validate_single_recruitee(token: str) -> dict:
    """Validate one slug against the Recruitee API."""
    url = RECRUITEE.validate_url_template.format(token=token)
    for attempt in range(MAX_RETRIES + 1):
        try:
            resp = _rate_limited_get(url, RECRUITEE)
        except requests.RequestException as exc:
            return {"status": "error", "error": str(exc), "validated_at": _now_iso()}
        if resp.status_code == 429:
            if attempt < MAX_RETRIES:
                time.sleep(BACKOFF_BASE_SECONDS * (2 ** attempt))
                continue
            return {"status": "rate_limited", "validated_at": _now_iso()}
        if resp.status_code == 404:
            return {"status": "dead", "validated_at": _now_iso()}
        if resp.status_code != 200:
            return {"status": "error", "error": f"HTTP {resp.status_code}", "validated_at": _now_iso()}
        try:
            data = resp.json()
        except (json.JSONDecodeError, ValueError):
            return {"status": "error", "error": "Invalid JSON", "validated_at": _now_iso()}
        offers = data.get("offers", [])
        if not offers:
            return {"status": "dormant", "job_count": 0, "validated_at": _now_iso()}
        titles = [j.get("title", "") for j in offers][:MAX_CACHED_TITLES]
        locations = list({j.get("city", "") or j.get("location", "") for j in offers if j.get("city") or j.get("location")})[:MAX_CACHED_LOCATIONS]
        return {"status": "active", "job_count": len(offers), "titles": titles, "locations": locations, "validated_at": _now_iso()}
    return {"status": "error", "error": "Max retries exhausted", "validated_at": _now_iso()}


def validate_single_pinpoint(token: str) -> dict:
    """Validate one slug against the Pinpoint postings API."""
    url = PINPOINT.validate_url_template.format(token=token)
    for attempt in range(MAX_RETRIES + 1):
        try:
            resp = _rate_limited_get(url, PINPOINT)
        except requests.RequestException as exc:
            return {"status": "error", "error": str(exc), "validated_at": _now_iso()}
        if resp.status_code == 429:
            if attempt < MAX_RETRIES:
                time.sleep(BACKOFF_BASE_SECONDS * (2 ** attempt))
                continue
            return {"status": "rate_limited", "validated_at": _now_iso()}
        if resp.status_code == 404:
            return {"status": "dead", "validated_at": _now_iso()}
        if resp.status_code != 200:
            return {"status": "error", "error": f"HTTP {resp.status_code}", "validated_at": _now_iso()}
        try:
            data = resp.json()
        except (json.JSONDecodeError, ValueError):
            return {"status": "error", "error": "Invalid JSON", "validated_at": _now_iso()}
        postings = data.get("data", [])
        if not postings:
            return {"status": "dormant", "job_count": 0, "validated_at": _now_iso()}
        titles = [j.get("title", "") for j in postings][:MAX_CACHED_TITLES]
        locations = list({(j.get("location") or {}).get("name", "") for j in postings if (j.get("location") or {}).get("name")})[:MAX_CACHED_LOCATIONS]
        return {"status": "active", "job_count": len(postings), "titles": titles, "locations": locations, "validated_at": _now_iso()}
    return {"status": "error", "error": "Max retries exhausted", "validated_at": _now_iso()}


# Map provider names to their validation functions
_VALIDATORS = {
    "greenhouse": validate_single_greenhouse,
    "lever": validate_single_lever,
    "ashby": validate_single_ashby,
    "gem": validate_single_gem,
    "workable": validate_single_workable,
    "recruitee": validate_single_recruitee,
    "pinpoint": validate_single_pinpoint,
}


def validate_slugs(slugs: set[str], provider: ATSProvider, limit: int | None = None) -> dict[str, dict]:
    """Validate all slugs with caching and parallel execution."""
    cache = load_validation_cache(provider)
    validate_fn = _VALIDATORS[provider.name]

    # Determine which slugs need validation
    to_validate = []
    for s in sorted(slugs):
        if s in cache:
            continue
        to_validate.append(s)

    if limit and len(to_validate) > limit:
        log.info("Limiting validation to %d of %d unvalidated slugs", limit, len(to_validate))
        to_validate = to_validate[:limit]

    cached_count = len(slugs) - len(to_validate)
    log.info(
        "Validation: %d total slugs, %d cached, %d to validate",
        len(slugs), cached_count, len(to_validate),
    )

    if not to_validate:
        log.info("All slugs already cached. Skipping validation.")
        return {s: cache[s] for s in slugs if s in cache}

    # Parallel validation
    completed = 0
    total = len(to_validate)

    def _validate_and_track(token: str) -> tuple[str, dict]:
        result = validate_fn(token)
        return token, result

    with ThreadPoolExecutor(max_workers=provider.max_workers) as pool:
        futures = {pool.submit(_validate_and_track, s): s for s in to_validate}

        for future in as_completed(futures):
            slug, result = future.result()
            cache[slug] = result
            completed += 1

            if completed % 100 == 0 or completed == total:
                active = sum(1 for v in cache.values() if v.get("status") == "active")
                log.info(
                    "Progress: %d/%d validated (%d active so far)",
                    completed, total, active,
                )

            # Progressive cache save
            if completed % PROGRESSIVE_SAVE_INTERVAL == 0:
                save_validation_cache(cache, provider)

    # Final save
    save_validation_cache(cache, provider)

    # Return only entries for the requested slugs
    return {s: cache[s] for s in slugs if s in cache}


# ---------------------------------------------------------------------------
# Phase 3: Relevance Scan
# ---------------------------------------------------------------------------


def _title_is_relevant(title: str) -> bool:
    """Check if a job title matches our Strategy & Ops keywords.

    Logic mirrors the pipeline's 3-pass filter:
    1. Exclude if title contains any TITLE_EXCLUDE substring
    2. Rescue if title contains any TITLE_INCLUDE substring
    3. Context-exclude if title matches a key AND any of its qualifiers
    """
    lower = title.lower()

    # Pass 1: Must contain at least one include keyword
    matching_includes = [kw for kw in TITLE_INCLUDE if kw in lower]
    if not matching_includes:
        return False

    # Pass 2: Exclude if contains excluded substring
    has_exclude = any(kw in lower for kw in TITLE_EXCLUDE)
    if has_exclude:
        return False

    # Pass 3: Context exclusions — even rescued titles can be killed here
    for key, qualifiers in TITLE_CONTEXT_EXCLUDES.items():
        if key in lower:
            if any(q in lower for q in qualifiers):
                return False

    return True


def scan_relevance(validated: dict[str, dict]) -> dict[str, dict]:
    """Tag each active board with relevance based on job titles."""
    relevant_count = 0
    irrelevant_count = 0

    for slug, info in validated.items():
        if info.get("status") != "active":
            continue

        titles = info.get("titles", [])
        matching = [t for t in titles if _title_is_relevant(t)]

        if matching:
            info["relevant"] = True
            info["relevant_titles"] = matching
            relevant_count += 1
        else:
            info["relevant"] = False
            info["relevant_titles"] = []
            irrelevant_count += 1

    log.info(
        "Relevance scan: %d relevant boards, %d irrelevant",
        relevant_count, irrelevant_count,
    )
    return validated


# ---------------------------------------------------------------------------
# Phase 4: Company Name Enrichment
# ---------------------------------------------------------------------------


def fetch_greenhouse_name(token: str) -> str | None:
    """Fetch company name from Greenhouse board metadata API."""
    url = f"https://boards-api.greenhouse.io/v1/boards/{token}"
    try:
        resp = _rate_limited_get(url, GREENHOUSE)
        if resp.status_code != 200:
            return None
        data = resp.json()
        return data.get("name") or None
    except (requests.RequestException, json.JSONDecodeError, ValueError):
        return None


def fetch_lever_name(token: str) -> str | None:
    """Fetch company name by scraping Lever job board HTML title tag."""
    url = f"https://jobs.lever.co/{token}"
    try:
        resp = _rate_limited_get(url, LEVER)
        if resp.status_code != 200:
            return None

        # Extract <title> via simple regex (no BeautifulSoup dependency)
        match = re.search(r"<title[^>]*>(.*?)</title>", resp.text, re.IGNORECASE | re.DOTALL)
        if not match:
            return None

        title = match.group(1).strip()

        # Strip known suffixes
        for suffix in LEVER_TITLE_SUFFIXES:
            if title.endswith(suffix):
                title = title[: -len(suffix)].strip()
                break

        if title:
            return title
    except (requests.RequestException, ValueError):
        pass

    # Fallback: humanize the token
    return token.replace("-", " ").title()


def fetch_ashby_name(token: str) -> str | None:
    """Fetch company name via Ashby's GraphQL endpoint."""
    payload = {
        "operationName": "ApiOrganizationFromHostedJobsPageName",
        "variables": {"organizationHostedJobsPageName": token},
        "query": ASHBY_GRAPHQL_QUERY,
    }
    try:
        resp = _rate_limited_post(
            ASHBY_GRAPHQL_URL,
            ASHBY,
            json=payload,
            headers={"Content-Type": "application/json"},
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
        org = data.get("data", {}).get("organization")
        if org:
            return org.get("name")
    except (requests.RequestException, json.JSONDecodeError, ValueError):
        pass
    return None


# Map provider names to their name enrichment functions
def fetch_slug_name(token: str) -> str | None:
    """Fallback: derive company name from slug."""
    return token.replace("-", " ").title()


def fetch_workable_name(token: str) -> str | None:
    """Fetch company name from Workable widget API."""
    try:
        resp = requests.get(
            WORKABLE.validate_url_template.format(token=token),
            timeout=10,
        )
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, dict) and data.get("name"):
                return data["name"]
    except Exception:
        pass
    return token.replace("-", " ").title()


_NAME_FETCHERS = {
    "greenhouse": fetch_greenhouse_name,
    "lever": fetch_lever_name,
    "ashby": fetch_ashby_name,
    "gem": fetch_slug_name,
    "workable": fetch_workable_name,
    "recruitee": fetch_slug_name,
    "pinpoint": fetch_slug_name,
}


def enrich_company_names(validated: dict[str, dict], provider: ATSProvider) -> None:
    """Fetch company names for boards that are active AND relevant."""
    fetch_fn = _NAME_FETCHERS[provider.name]

    targets = [
        slug for slug, info in validated.items()
        if info.get("status") == "active" and info.get("relevant")
        and not info.get("company_name")
    ]
    if not targets:
        log.info("No boards need company name enrichment.")
        return

    log.info("Fetching company names for %d relevant %s boards ...", len(targets), provider.name)
    completed = 0

    def _fetch(slug: str) -> tuple[str, str | None]:
        return slug, fetch_fn(slug)

    with ThreadPoolExecutor(max_workers=provider.max_workers) as pool:
        futures = {pool.submit(_fetch, s): s for s in targets}
        for future in as_completed(futures):
            slug, name = future.result()
            if name:
                validated[slug]["company_name"] = name
            completed += 1
            if completed % 50 == 0 or completed == len(targets):
                log.info("  Company names: %d/%d fetched", completed, len(targets))

    # Merge enriched names back into the full cache
    full_cache = load_validation_cache(provider)
    for slug in targets:
        if validated.get(slug, {}).get("company_name"):
            if slug in full_cache:
                full_cache[slug]["company_name"] = validated[slug]["company_name"]
    save_validation_cache(full_cache, provider)


# ---------------------------------------------------------------------------
# Phase 5: Compare Against Current Database
# ---------------------------------------------------------------------------


def get_tracked_slugs(provider: ATSProvider) -> dict[str, dict]:
    """Fetch active companies for a provider from Supabase. Returns {token: {id, name}}."""
    load_dotenv(PROJECT_ROOT / ".env")
    supabase_url = os.getenv("SUPABASE_URL")
    supabase_key = os.getenv("SUPABASE_SERVICE_KEY")

    if not supabase_url or not supabase_key:
        log.error("SUPABASE_URL or SUPABASE_SERVICE_KEY not set in .env")
        return {}

    url = f"{supabase_url}/rest/v1/companies"
    params = {
        "select": "id,name,ats_provider,ats_token",
        "ats_provider": f"eq.{provider.name}",
        "is_active": "eq.true",
    }
    headers = {
        "apikey": supabase_key,
        "Authorization": f"Bearer {supabase_key}",
    }

    try:
        resp = requests.get(url, params=params, headers=headers, timeout=30)
        resp.raise_for_status()
        rows = resp.json()
    except (requests.RequestException, json.JSONDecodeError) as exc:
        log.error("Failed to query Supabase: %s", exc)
        return {}

    result = {}
    for row in rows:
        token = row.get("ats_token", "")
        if token:
            result[token.lower()] = {
                "id": row.get("id"),
                "name": row.get("name", ""),
            }

    log.info("Database has %d active %s companies", len(result), provider.name)
    return result


def compare_with_database(validated: dict[str, dict], provider: ATSProvider) -> dict:
    """Compare validated CC slugs against the DB. Returns comparison dict."""
    tracked = get_tracked_slugs(provider)
    tracked_slugs = set(tracked.keys())

    cc_slugs = set(validated.keys())

    already_tracked = cc_slugs & tracked_slugs
    tracked_not_in_cc = tracked_slugs - cc_slugs
    new_from_cc = cc_slugs - tracked_slugs
    new_and_relevant = {
        s for s in new_from_cc
        if validated.get(s, {}).get("relevant")
    }

    log.info(
        "Comparison: %d already tracked, %d tracked-not-in-CC, %d new, %d new+relevant",
        len(already_tracked), len(tracked_not_in_cc), len(new_from_cc), len(new_and_relevant),
    )

    return {
        "already_tracked": len(already_tracked),
        "tracked_not_in_cc": len(tracked_not_in_cc),
        "new_from_cc": len(new_from_cc),
        "new_and_relevant": len(new_and_relevant),
        "tracked_not_in_cc_list": sorted(tracked_not_in_cc),
        "new_and_relevant_slugs": sorted(new_and_relevant),
    }


# ---------------------------------------------------------------------------
# Phase 6: Insert New Companies + Report
# ---------------------------------------------------------------------------


def insert_new_companies(validated: dict[str, dict], comparison: dict, provider: ATSProvider) -> int:
    """Insert new relevant companies into Supabase. Returns count inserted."""
    load_dotenv(PROJECT_ROOT / ".env")
    supabase_url = os.getenv("SUPABASE_URL")
    supabase_key = os.getenv("SUPABASE_SERVICE_KEY")

    if not supabase_url or not supabase_key:
        log.error("SUPABASE_URL or SUPABASE_SERVICE_KEY not set — skipping insert")
        return 0

    new_slugs = set(comparison.get("new_and_relevant_slugs", []))
    if not new_slugs:
        log.info("No new relevant companies to insert.")
        return 0

    headers = {
        "apikey": supabase_key,
        "Authorization": f"Bearer {supabase_key}",
        "Content-Type": "application/json",
        "Prefer": "resolution=merge-duplicates,return=minimal",
    }

    rows = []
    for slug in sorted(new_slugs):
        info = validated.get(slug, {})
        name = info.get("company_name") or slug
        rows.append({
            "name": name,
            "ats_provider": provider.name,
            "ats_token": slug,
            "careers_url": provider.careers_url_template.format(token=slug),
            "is_active": True,
        })

    log.info("Inserting %d new %s companies ...", len(rows), provider.name)
    inserted = 0
    batch_size = 50

    for i in range(0, len(rows), batch_size):
        batch = rows[i : i + batch_size]
        resp = requests.post(
            f"{supabase_url}/rest/v1/companies",
            headers=headers,
            json=batch,
            params={"on_conflict": "ats_provider,ats_token"},
            timeout=30,
        )
        if resp.status_code in (200, 201):
            inserted += len(batch)
        else:
            log.error("Insert batch failed: %s %s", resp.status_code, resp.text[:200])

    log.info("Inserted %d new companies (of %d attempted)", inserted, len(rows))
    return inserted


def build_report(
    slugs_discovered: int,
    validated: dict[str, dict],
    comparison: dict,
    provider: ATSProvider,
) -> dict:
    """Build the final JSON report."""
    # Validation stats
    active = sum(1 for v in validated.values() if v.get("status") == "active")
    dormant = sum(1 for v in validated.values() if v.get("status") == "dormant")
    dead = sum(1 for v in validated.values() if v.get("status") == "dead")

    # Relevance stats
    relevant = sum(
        1 for v in validated.values()
        if v.get("status") == "active" and v.get("relevant")
    )
    irrelevant = sum(
        1 for v in validated.values()
        if v.get("status") == "active" and v.get("relevant") is False
    )

    # Top new companies (new + relevant, sorted by job_count desc)
    new_relevant_slugs = set(comparison.get("new_and_relevant_slugs", []))
    top_new = []
    for slug in new_relevant_slugs:
        info = validated.get(slug, {})
        top_new.append({
            "slug": slug,
            "name": info.get("company_name", ""),
            "job_count": info.get("job_count", 0),
            "relevant_titles": info.get("relevant_titles", []),
            "locations": info.get("locations", []),
        })
    top_new.sort(key=lambda x: x["job_count"], reverse=True)

    report = {
        "provider": provider.name,
        "run_date": datetime.now(tz=timezone.utc).strftime("%Y-%m-%d"),
        "slugs_discovered": slugs_discovered,
        "validation": {
            "active": active,
            "dormant": dormant,
            "dead": dead,
        },
        "relevance": {
            "relevant_boards": relevant,
            "irrelevant_boards": irrelevant,
        },
        "comparison": {
            "already_tracked": comparison["already_tracked"],
            "tracked_not_in_cc": comparison["tracked_not_in_cc"],
            "new_from_cc": comparison["new_from_cc"],
            "new_and_relevant": comparison["new_and_relevant"],
        },
        "top_new_companies": top_new[:100],
        "tracked_not_in_cc": comparison.get("tracked_not_in_cc_list", []),
    }

    return report


def _safe_print(text: str) -> None:
    """Print text, replacing unencodable characters (Windows cp1252 safety)."""
    try:
        print(text)
    except UnicodeEncodeError:
        print(text.encode("ascii", errors="replace").decode("ascii"))


def print_summary(report: dict) -> None:
    """Print a human-readable summary to stdout."""
    provider_upper = report.get("provider", "UNKNOWN").upper()
    _safe_print("\n" + "=" * 60)
    _safe_print(f"  {provider_upper} DISCOVERY REPORT")
    _safe_print("=" * 60)
    _safe_print(f"  Run date:           {report['run_date']}")
    _safe_print(f"  Slugs discovered:   {report['slugs_discovered']}")
    _safe_print("")

    v = report["validation"]
    _safe_print("  VALIDATION")
    _safe_print(f"    Active boards:    {v['active']}")
    _safe_print(f"    Dormant (empty):  {v['dormant']}")
    _safe_print(f"    Dead (404):       {v['dead']}")
    _safe_print("")

    r = report["relevance"]
    _safe_print("  RELEVANCE (Strategy & Ops titles)")
    _safe_print(f"    Relevant boards:  {r['relevant_boards']}")
    _safe_print(f"    Irrelevant:       {r['irrelevant_boards']}")
    _safe_print("")

    c = report["comparison"]
    _safe_print("  DATABASE COMPARISON")
    _safe_print(f"    Already tracked:  {c['already_tracked']}")
    _safe_print(f"    Tracked not in CC:{c['tracked_not_in_cc']}")
    _safe_print(f"    New from CC:      {c['new_from_cc']}")
    _safe_print(f"    New + relevant:   {c['new_and_relevant']}")
    _safe_print("")

    top = report.get("top_new_companies", [])
    if top:
        _safe_print(f"  TOP NEW COMPANIES (showing {min(len(top), 20)} of {len(top)})")
        for i, co in enumerate(top[:20], 1):
            name_display = co["name"] or co["slug"]
            locs = ", ".join(co["locations"][:3]) if co["locations"] else "N/A"
            _safe_print(f"    {i:>2}. {name_display} ({co['job_count']} jobs) [{locs}]")
            for title in co["relevant_titles"][:3]:
                _safe_print(f"        - {title}")
        _safe_print("")

    missing = report.get("tracked_not_in_cc", [])
    if missing:
        _safe_print(f"  TRACKED BUT NOT IN CC ({len(missing)} slugs)")
        for s in missing[:20]:
            _safe_print(f"    - {s}")
        if len(missing) > 20:
            _safe_print(f"    ... and {len(missing) - 20} more")
        _safe_print("")

    _safe_print("=" * 60)


# ---------------------------------------------------------------------------
# Cross-Probe: Test slugs from other ATS providers against a target provider
# ---------------------------------------------------------------------------


def cross_probe_slugs(target_provider: ATSProvider) -> set[str]:
    """Test slugs from other providers' caches against the target provider API.

    Companies often use similar slugs across ATS platforms. E.g., a company
    with token 'acme' on Greenhouse may also have 'acme' on Lever.
    Returns the set of slugs that are active on the target provider.
    """
    # Collect slugs from all OTHER providers' caches
    candidate_slugs: set[str] = set()
    for name, provider in PROVIDERS.items():
        if name == target_provider.name:
            continue
        slug_path = provider.slug_cache_path
        if slug_path.exists():
            try:
                data = json.loads(slug_path.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    candidate_slugs |= set(data)
                    log.info("Loaded %d slugs from %s cache", len(data), name)
            except (json.JSONDecodeError, OSError):
                pass

    # Also load slugs from DB for all providers (catches manually-seeded companies)
    load_dotenv(PROJECT_ROOT / ".env")
    supabase_url = os.getenv("SUPABASE_URL")
    supabase_key = os.getenv("SUPABASE_SERVICE_KEY")
    if supabase_url and supabase_key:
        for name in PROVIDERS:
            if name == target_provider.name:
                continue
            try:
                resp = requests.get(
                    f"{supabase_url}/rest/v1/companies",
                    params={"select": "ats_token", "ats_provider": f"eq.{name}", "is_active": "eq.true"},
                    headers={"apikey": supabase_key, "Authorization": f"Bearer {supabase_key}"},
                    timeout=30,
                )
                if resp.status_code == 200:
                    db_slugs = {r["ats_token"].lower() for r in resp.json() if r.get("ats_token")}
                    candidate_slugs |= db_slugs
                    log.info("Added %d slugs from %s DB records", len(db_slugs), name)
            except Exception:
                pass

    # Remove slugs already in the target's slug cache
    target_cache_path = target_provider.slug_cache_path
    existing_slugs: set[str] = set()
    if target_cache_path.exists():
        try:
            data = json.loads(target_cache_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                existing_slugs = set(data)
        except (json.JSONDecodeError, OSError):
            pass

    new_candidates = candidate_slugs - existing_slugs
    log.info(
        "Cross-probe: %d candidate slugs from other providers (%d already known, %d to test)",
        len(candidate_slugs), len(candidate_slugs - new_candidates), len(new_candidates),
    )

    if not new_candidates:
        return set()

    # Validate candidates against target provider API
    validate_fn = _VALIDATORS[target_provider.name]
    active_slugs: set[str] = set()
    completed = 0
    total = len(new_candidates)

    def _probe(slug: str) -> tuple[str, dict]:
        return slug, validate_fn(slug)

    with ThreadPoolExecutor(max_workers=target_provider.max_workers) as pool:
        futures = {pool.submit(_probe, s): s for s in sorted(new_candidates)}
        for future in as_completed(futures):
            slug, result = future.result()
            if result.get("status") == "active":
                active_slugs.add(slug)
            completed += 1
            if completed % 200 == 0 or completed == total:
                log.info(
                    "Cross-probe progress: %d/%d tested (%d active)",
                    completed, total, len(active_slugs),
                )

    log.info("Cross-probe found %d active slugs on %s", len(active_slugs), target_provider.name)
    return active_slugs


# ---------------------------------------------------------------------------
# Run Pipeline for a Single Provider
# ---------------------------------------------------------------------------


def run_provider_pipeline(
    provider: ATSProvider,
    *,
    skip_crawl: bool = False,
    skip_validate: bool = False,
    limit: int | None = None,
    do_insert: bool = False,
    do_cross_probe: bool = False,
    output_path: Path | None = None,
) -> dict:
    """Execute the full 6-phase pipeline for one provider. Returns the report dict."""
    start_time = time.monotonic()
    log.info("=" * 50)
    log.info("Starting %s discovery run", provider.name.upper())
    log.info("=" * 50)

    # Phase 1: Discover slugs
    if skip_crawl:
        log.info("Skipping Common Crawl fetch (--skip-crawl)")
        if provider.slug_cache_path.exists():
            try:
                data = json.loads(provider.slug_cache_path.read_text(encoding="utf-8"))
                all_slugs = set(data) if isinstance(data, list) else set()
            except (json.JSONDecodeError, OSError):
                all_slugs = set()
            log.info("Loaded %d slugs from cache", len(all_slugs))
        else:
            log.error("No slug cache found at %s. Run without --skip-crawl first.", provider.slug_cache_path)
            sys.exit(1)
    else:
        cc_slugs = discover_slugs_from_commoncrawl(provider)
        all_slugs = merge_and_save_slugs(cc_slugs, provider)

    # Phase 1b: Cross-probe (test slugs from other providers against this one)
    if do_cross_probe:
        cross_hits = cross_probe_slugs(provider)
        if cross_hits:
            log.info("Cross-probe added %d new slugs to %s", len(cross_hits - all_slugs), provider.name)
            all_slugs |= cross_hits
            # Re-save merged slug cache
            merge_and_save_slugs(all_slugs, provider)

    slugs_discovered = len(all_slugs)

    # Phase 2: Validate slugs
    if skip_validate:
        log.info("Skipping validation (--skip-validate)")
        cache = load_validation_cache(provider)
        validated = {s: cache[s] for s in all_slugs if s in cache}
        log.info("Using %d cached validation entries (of %d slugs)", len(validated), len(all_slugs))
    else:
        validated = validate_slugs(all_slugs, provider, limit=limit)

    # Phase 3: Relevance scan
    validated = scan_relevance(validated)

    # Persist relevance flags back to the full cache
    full_cache = load_validation_cache(provider)
    for slug, info in validated.items():
        if slug in full_cache and "relevant" in info:
            full_cache[slug]["relevant"] = info["relevant"]
            full_cache[slug]["relevant_titles"] = info.get("relevant_titles", [])
    save_validation_cache(full_cache, provider)

    # Phase 4: Enrich company names for relevant boards
    enrich_company_names(validated, provider)

    # Phase 5: Compare with database
    comparison = compare_with_database(validated, provider)

    # Insert new relevant companies if requested
    if do_insert:
        insert_new_companies(validated, comparison, provider)

    # Phase 6: Generate report
    report = build_report(slugs_discovered, validated, comparison, provider)

    # Save report
    if output_path:
        report_path = output_path
    else:
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        date_str = datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")
        report_path = REPORTS_DIR / f"{provider.name}_discovery_{date_str}.json"

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8"
    )
    log.info("Report saved to %s", report_path)

    # Print summary
    print_summary(report)

    elapsed = time.monotonic() - start_time
    log.info("Done with %s in %.1f seconds", provider.name, elapsed)

    return report


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Discover ATS job boards via Common Crawl (Greenhouse, Lever, Ashby)"
    )
    parser.add_argument(
        "--provider",
        required=True,
        choices=list(PROVIDERS.keys()) + ["all"],
        help="ATS provider to discover (or 'all' for sequential run)",
    )
    parser.add_argument(
        "--skip-crawl",
        action="store_true",
        help="Skip Common Crawl fetch, use cached slugs",
    )
    parser.add_argument(
        "--skip-validate",
        action="store_true",
        help="Skip Posting API validation, use cached results",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Only validate first N unvalidated slugs (for testing)",
    )
    parser.add_argument(
        "--insert",
        action="store_true",
        help="Insert new relevant companies into the database",
    )
    parser.add_argument(
        "--cross-probe",
        action="store_true",
        help="Test slugs from other ATS providers against this provider's API",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="Output report path (default: reports/{provider}_discovery_{date}.json)",
    )
    args = parser.parse_args()

    # Determine which providers to run
    if args.provider == "all":
        provider_names = ["greenhouse", "lever", "ashby"]
    else:
        provider_names = [args.provider]

    for name in provider_names:
        provider = PROVIDERS[name]
        output_path = Path(args.output) if args.output else None

        # When running --provider all with --output, append provider name to avoid collisions
        if args.provider == "all" and args.output:
            base = Path(args.output)
            output_path = base.parent / f"{name}_{base.name}"

        run_provider_pipeline(
            provider,
            skip_crawl=args.skip_crawl,
            skip_validate=args.skip_validate,
            limit=args.limit,
            do_insert=args.insert,
            do_cross_probe=args.cross_probe,
            output_path=output_path,
        )


if __name__ == "__main__":
    main()
