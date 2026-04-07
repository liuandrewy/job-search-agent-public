# CUSTOMIZE: Replace the candidate summary in JD_ASSESS_PROMPT below with your
# own career details and target roles.

"""JD assessment for the ASSESS phase of the auto-apply orchestrator.

Calls Sonnet to evaluate job fit, then applies a deterministic salary floor gate.
"""

import logging
import re
from typing import Optional

from .llm_client import call_llm

logger = logging.getLogger(__name__)

# Salary floors by location bucket (annual, USD)
SALARY_FLOORS = {
    "austin": 175_000,
    "remote": 175_000,
    "sf_ny": 200_000,
    "seattle": 170_000,
    "chi_atl": 170_000,
}

JD_ASSESS_PROMPT = """\
You are a job-fit evaluator for a specific candidate. Respond ONLY with a JSON object.

## Candidate Summary
CANDIDATE_NAME. Customize this career summary with your own background. \
Example: McKinsey consulting, TechCorp product ops, GrowthCo Senior Manager of Strategy & Ops. \
Target roles: Strategy & Ops, BizOps, Chief of Staff, Program Management. \
Open to relocation anywhere — location is NOT a factor in the decision.

NOT a fit for: pure FP&A roles, deep vertical specialties requiring domain expertise \
(clinical/healthcare, supply chain ERP, lending/loan operations), roles requiring >5yr \
product management experience, engineering/software development roles.

## Decision Rules
- PROCEED: Role aligns with strategy/ops/bizops/CoS/PM. Seniority is Manager-Director \
range. No blocking requirements (e.g., specific licenses, clearances, deep domain expertise).
- HIDE: Domain mismatch requiring deep vertical expertise the candidate lacks. Travel >25%. \
Clearly wrong function (engineering, sales, recruiting, design). Requires 15+ years experience.
- MANUAL: Cover letter explicitly required. Ambiguous fit that needs human judgment.

Do NOT factor location, onsite requirements, or relocation into the decision. \
The candidate is open to relocating anywhere.

## Salary Extraction
If the JD mentions a salary range, extract it into salary_from_jd as "$XK-$YK" format. \
If no salary is mentioned, set salary_from_jd to null.

## Response Schema (JSON only, no other text)
{"decision": "PROCEED"|"HIDE"|"MANUAL", "reason": "<2-3 sentence explanation of WHY this decision, referencing specific JD requirements or red flags>", "salary_from_jd": "<$XK-$YK or null>"}
"""


def _parse_salary_max(salary_str: str) -> Optional[int]:
    """Extract the maximum salary value from a string like '$150K-$200K'.

    Returns the top-of-range in dollars, or None if unparseable.
    """
    if not salary_str:
        return None
    # Find all dollar amounts: $200K, $200,000, $200k
    amounts = re.findall(r"\$\s*([\d,]+)\s*[kK]?", salary_str)
    if not amounts:
        return None
    values = []
    for raw in amounts:
        num = int(raw.replace(",", ""))
        # If the number is small (e.g., 200), it's in thousands
        if num < 1000:
            num *= 1000
        values.append(num)
    return max(values) if values else None


def assess_jd(
    title: str,
    company: str,
    location: str,
    jd_text: str,
    salary_info: str,
    coverage: float,
    location_bucket: str,
) -> dict:
    """Assess job description fit via LLM + deterministic salary gate.

    Returns:
        {"decision": "PROCEED"|"HIDE"|"MANUAL",
         "reason": "...",
         "salary_from_jd": "$X-$YK" | None}
    """
    # Truncate JD to ~8K chars to control cost
    jd_truncated = jd_text[:8000] if jd_text else "(no JD available)"

    user_message = (
        f"Title: {title}\n"
        f"Company: {company}\n"
        f"Location: {location}\n"
        f"Coverage score: {coverage}%\n"
        f"Known salary info: {salary_info or 'none'}\n\n"
        f"Job Description:\n{jd_truncated}"
    )

    result = call_llm(
        system=JD_ASSESS_PROMPT,
        user_message=user_message,
        model="sonnet",
        max_tokens=500,
    )

    # Normalize decision field
    decision = result.get("decision", "MANUAL").upper()
    if decision not in ("PROCEED", "HIDE", "MANUAL"):
        decision = "MANUAL"
    result["decision"] = decision

    # --- Deterministic salary floor gate ---
    salary_from_jd = result.get("salary_from_jd")
    if salary_from_jd:
        salary_max = _parse_salary_max(salary_from_jd)
        floor = SALARY_FLOORS.get(location_bucket, 170_000)
        if salary_max is not None and salary_max < floor:
            logger.info(
                "Salary gate override: %s top=%d < floor=%d (%s) — HIDE",
                salary_from_jd, salary_max, floor, location_bucket,
            )
            result["decision"] = "HIDE"
            result["reason"] = (
                f"Salary override: top of range {salary_from_jd} "
                f"(${salary_max:,}) < floor ${floor:,} for {location_bucket}"
            )

    return result
