# CUSTOMIZE: Replace the candidate profile details in FIELD_RESOLVE_PROMPT
# and ESSAY_DRAFT_PROMPT below with your own career details.

"""Unknown field and short essay resolution for the FILL phase.

Uses Haiku for fast field resolution and Sonnet for essay quality.
"""

import glob
import logging
import os
from typing import Optional

from .answer_profile import PROFILE
from .llm_client import call_llm, call_llm_text

logger = logging.getLogger(__name__)

# Model choices
_HAIKU_MODEL = "haiku"
_SONNET_MODEL = "sonnet"

FIELD_RESOLVE_PROMPT = f"""\
You are answering a job application form question for a specific candidate.
Respond ONLY with a JSON object.

## Candidate Profile
- Name: {PROFILE['name']}
- Email: {PROFILE['email']}
- Phone: {PROFILE['phone']}
- Location: {PROFILE['location']}
- Current role: {PROFILE['current_title']} at {PROFILE['current_company']}
- Total experience: {PROFILE['years_experience_total']} years
- PM experience: {PROFILE['years_pm']} year (~1yr as Director of Product)
- Strategy/Ops: {PROFILE['years_strategy_ops']} years
- Consulting: {PROFILE['years_consulting']} years
- Engineering experience: {PROFILE['years_engineering']} years
- People managed: {PROFILE['people_managed']} (dispatchers)
- US work authorization: Yes (US citizen, no sponsorship needed)
- Desired salary: {PROFILE['desired_salary']}
- School: {PROFILE['school']}
- Degree: {PROFILE['degree']}

## Honesty Rules (CRITICAL — never stretch qualifications)
- Limited PM experience → answer "No" to "5+ years PM", "3+ years PM" unless you have it
- Direct reports managed: {PROFILE['people_managed']}
- Engineering experience: {PROFILE['years_engineering']} years
- No hardware, nonprofit, or veteran experience
- If unsure, err toward "No" or the conservative option
- For years-of-experience questions, use exact numbers from the profile

## Response Schema (JSON only)
{{"answer": "<the answer to fill>", "confidence": "high"|"medium"|"low", "reasoning": "<1 sentence why>"}}
"""

ESSAY_DRAFT_PROMPT = f"""\
You are drafting a short application essay for a job candidate.
Respond ONLY with a JSON object.

## Candidate Profile
CANDIDATE_NAME. Customize this career summary with your own background. \
Example: consulting (McKinsey), product ops (TechCorp), startup leadership (GrowthCo — Senior Manager Strategy & Ops).

Key stories:
- Built an AI-powered job search agent (this project) with custom scoring pipeline
- Led cross-functional initiatives at a Series B startup, managing a team of 6
- Consulting: led strategy engagements, built analytical models for large clients
- Shipped process automation that saved the ops team 20+ hours per week
- Update these bullet points with your own career highlights

Voice: Direct, specific, confident but not boastful. Avoids corporate jargon. \
Uses concrete numbers and outcomes. Personality comes through in specificity, not adjectives.

## Essay Bank (pre-approved reusable answers)
{{essay_bank}}

## Instructions
1. Check if the question matches an essay bank entry — if so, adapt it (source: "essay_bank")
2. Otherwise, draft an original response (source: "original")
3. Keep under 400 characters unless the question demands more
4. Classify the question category

## Response Schema (JSON only)
{{"draft": "<the essay text>", "source": "essay_bank"|"original", "category": "<category>"}}

Categories: bank_match, why_company, experience_story, accomplishment, motivation, qualification
"""


def _load_essay_bank() -> str:
    """Load essay bank files from memory/essay_*.md and return as context string."""
    project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    pattern = os.path.join(project_root, "memory", "essay_*.md")
    entries = []
    for filepath in sorted(glob.glob(pattern)):
        basename = os.path.basename(filepath)
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                content = f.read().strip()
            entries.append(f"### {basename}\n{content}")
        except OSError:
            logger.warning("Could not read essay bank file: %s", filepath)
    return "\n\n".join(entries) if entries else "(no essay bank files found)"


def resolve_unknown_field(
    question_text: str,
    field_type: str,
    options: Optional[list[str]],
    jd_context: str,
) -> dict:
    """Resolve an unknown form field via Haiku LLM call.

    Args:
        question_text: The question or label text from the form.
        field_type: Field type (e.g., 'text', 'select', 'textarea', 'radio').
        options: Available options for select/radio fields, or None.
        jd_context: Relevant JD text for context.

    Returns:
        {"answer": "...", "confidence": "high"|"medium"|"low", "reasoning": "..."}
    """
    parts = [f"Question: {question_text}", f"Field type: {field_type}"]
    if options:
        parts.append(f"Available options: {', '.join(options)}")
    if jd_context:
        parts.append(f"\nJob description context:\n{jd_context[:2000]}")

    user_message = "\n".join(parts)

    result = call_llm(
        system=FIELD_RESOLVE_PROMPT,
        user_message=user_message,
        model=_HAIKU_MODEL,
        max_tokens=300,
    )

    # Ensure required keys exist with defaults
    result.setdefault("answer", "")
    result.setdefault("confidence", "low")
    result.setdefault("reasoning", "")
    return result


def draft_short_essay(
    question_text: str,
    company: str,
    title: str,
    jd_context: str,
    essay_bank: Optional[list[dict]] = None,
    max_chars: int = 500,
    use_skill: bool = True,
) -> dict:
    """Draft a short essay response via the free-response skill (preferred) or inline prompt.

    When use_skill=True (default), invokes `claude -p` with instructions to read
    `.claude/skills/free-response/SKILL.md` and follow it. The skill handles essay
    bank lookup, review passes, and kill-list checking. Returns raw text.

    When use_skill=False, falls back to the original inline ESSAY_DRAFT_PROMPT with
    JSON-parsed response (for testing or when the skill is unavailable).

    Args:
        question_text: The essay prompt from the application form.
        company: Company name.
        title: Job title.
        jd_context: Relevant JD text for context.
        essay_bank: Optional pre-loaded essay bank entries. If None, loads from disk.
        max_chars: Maximum character count for the answer.
        use_skill: If True, use free-response skill via call_llm_text.

    Returns:
        {"draft": "...", "source": "free_response_skill"|"essay_bank"|"original", "category": "..."}
    """
    if use_skill:
        return _draft_via_skill(question_text, company, title, jd_context, max_chars)
    return _draft_via_inline(question_text, company, title, jd_context, essay_bank)


def _draft_via_skill(
    question_text: str,
    company: str,
    title: str,
    jd_context: str,
    max_chars: int,
) -> dict:
    """Draft essay by invoking the free-response skill via claude -p."""
    jd_snippet = jd_context[:4000] if jd_context else "(no JD available)"
    user_message = (
        "Read .claude/skills/free-response/SKILL.md and follow every instruction in it.\n\n"
        f"Company: {company} | Role: {title}\n"
        f"JD:\n{jd_snippet}\n\n"
        f"Question: {question_text}\n"
        f"Max length: {max_chars} characters\n\n"
        "Draft the answer. Return ONLY the answer text, no JSON wrapper."
    )

    try:
        result_text = call_llm_text(
            system="",
            user_message=user_message,
            model=_SONNET_MODEL,
            max_tokens=1000,
        )
        return {
            'draft': result_text,
            'source': 'free_response_skill',
            'category': 'unknown',
        }
    except ValueError as e:
        logger.warning("Free-response skill call failed, falling back to inline: %s", e)
        return _draft_via_inline(question_text, company, title, jd_context, None)


def _draft_via_inline(
    question_text: str,
    company: str,
    title: str,
    jd_context: str,
    essay_bank: Optional[list[dict]],
) -> dict:
    """Draft essay using the inline ESSAY_DRAFT_PROMPT (fallback)."""
    if essay_bank is not None:
        bank_text = "\n\n".join(
            f"### {e.get('name', 'untitled')}\n{e.get('content', '')}"
            for e in essay_bank
        )
    else:
        bank_text = _load_essay_bank()

    system = ESSAY_DRAFT_PROMPT.replace("{essay_bank}", bank_text)

    user_message = (
        f"Company: {company}\n"
        f"Role: {title}\n"
        f"Question: {question_text}\n"
    )
    if jd_context:
        user_message += f"\nJD context:\n{jd_context[:3000]}"

    result = call_llm(
        system=system,
        user_message=user_message,
        model=_SONNET_MODEL,
        max_tokens=500,
    )

    result.setdefault("draft", "")
    result.setdefault("source", "original")
    result.setdefault("category", "motivation")
    return result
