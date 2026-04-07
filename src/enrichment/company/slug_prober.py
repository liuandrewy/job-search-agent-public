"""Method 2: Extended slug probing across all ATS providers.

Last resort — generates extended slug variants and probes all providers.
Most expensive method (~40 HTTP requests per company).
"""

import logging
from typing import Dict, Optional

from src.utils.slug_generator import generate_extended_slugs
from src.utils.ats_prober import probe_company

logger = logging.getLogger(__name__)


def detect_ats_from_slugs(company_name: str) -> Optional[Dict]:
    """Generate extended slugs and probe all ATS providers.

    Uses generate_extended_slugs() for broad coverage, then
    probe_company() which tries Greenhouse, Lever, Ashby,
    and SmartRecruiters.

    Args:
        company_name: Company name to generate slugs from

    Returns:
        Dict with 'provider', 'token', 'board_name', 'job_count',
        or None if no match found.
    """
    if not company_name:
        return None

    slugs = generate_extended_slugs(company_name)
    if not slugs:
        return None

    logger.debug(f"Slug prober trying {len(slugs)} slugs for {company_name}")

    result = probe_company(slugs)
    if result:
        logger.info(
            f"Slug prober found ATS for {company_name}: "
            f"{result['provider']}/{result['token']} ({result['job_count']} jobs)"
        )

    return result
