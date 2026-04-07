"""Helpers for deriving user-facing job links."""

from __future__ import annotations

from typing import Any, Mapping, Optional
from urllib.parse import quote_plus, urlparse

WELLFOUND_HOSTS = {"wellfound.com", "angel.co"}


def normalize_absolute_url(url: Optional[str]) -> Optional[str]:
    """Return an absolute URL or None for empty values."""
    if not url:
        return None
    trimmed = str(url).strip()
    if not trimmed:
        return None
    if trimmed.startswith(("http://", "https://")):
        return trimmed
    return f"https://{trimmed}"


def is_wellfound_like_url(url: Optional[str]) -> bool:
    """True when the URL points to Wellfound/AngelList."""
    normalized = normalize_absolute_url(url)
    if not normalized:
        return False

    try:
        host = urlparse(normalized).hostname or ""
    except ValueError:
        return False

    host = host.lower()
    return any(host == base or host.endswith(f".{base}") for base in WELLFOUND_HOSTS)


def build_google_job_search_url(
    company_name: Optional[str],
    role_title: Optional[str],
) -> Optional[str]:
    """Build a Google search URL for a company + role title."""
    company = (company_name or "").strip()
    title = (role_title or "").strip()
    if not company and not title:
        return None

    query_parts = []
    if company:
        query_parts.append(f'"{company}"')
    if title:
        query_parts.append(f'"{title}"')
    query_parts.append("careers")

    query = " ".join(query_parts)
    return f"https://www.google.com/search?q={quote_plus(query)}"


def derive_job_outbound_url(job: Mapping[str, Any]) -> Optional[str]:
    """Return the best user-facing URL for a job record."""
    canonical_url = normalize_absolute_url(job.get("canonical_url"))
    source = str(job.get("source") or "").strip().lower()
    outbound_url = normalize_absolute_url(job.get("outbound_url"))

    if source == "wellfound":
        if canonical_url and not is_wellfound_like_url(canonical_url):
            return canonical_url
        google_url = build_google_job_search_url(
            job.get("company_name"),
            job.get("title"),
        )
        return google_url or canonical_url

    if canonical_url and is_wellfound_like_url(canonical_url):
        google_url = build_google_job_search_url(
            job.get("company_name"),
            job.get("title"),
        )
        return google_url or canonical_url

    return outbound_url or canonical_url
