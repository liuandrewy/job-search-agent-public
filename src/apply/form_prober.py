"""Inspect ATS application forms to classify as simple or complex.

Simple = resume drop + basic fields (name, email, phone, LinkedIn)
Complex = cover letter, free-response questions, or custom required fields
"""

import logging
import re
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import requests

logger = logging.getLogger(__name__)

# Standard Greenhouse field labels that don't disqualify a form (lowercase)
GREENHOUSE_STANDARD_FIELDS = {
    'first name', 'first_name', 'last name', 'last_name',
    'email', 'phone', 'resume', 'resume/cv',
    'linkedin profile', 'linkedin url', 'linkedin',
    'website', 'website url', 'portfolio',
}

# Patterns for auto-answerable questions (case-insensitive)
# Value = default answer string, None = skip (EEO/demographic, don't answer)
AUTO_ANSWERABLE_PATTERNS = [
    # Source/referral questions
    (re.compile(r'how did you (?:hear|find|learn)', re.I), 'AI Agent'),
    (re.compile(r'where did you (?:hear|find|learn)', re.I), 'AI Agent'),
    (re.compile(r'how did you (?:initially )?hear', re.I), 'AI Agent'),
    (re.compile(r'how were you referred', re.I), 'AI Agent'),
    # Work authorization / eligibility
    (re.compile(r'authorized.*work.*u\.?s|legally.*authorized|work authorization', re.I), 'Yes'),
    (re.compile(r'eligible.*work.*u\.?s|eligible to work in the', re.I), 'Yes'),
    (re.compile(r'require.*(?:sponsor|immig)|need.*(?:sponsor|immig)|visa.*sponsor', re.I), 'No'),
    (re.compile(r'immigration.*(?:sponsor|assist)', re.I), 'No'),
    # Location confirmations
    (re.compile(r'(?:based|located|reside) in.*\?|currently based in', re.I), 'Yes'),
    (re.compile(r'(?:confirm|verify).*(?:willing|able).*(?:relocate|commute|work.*in)', re.I), 'Yes'),
    (re.compile(r'(?:can you|please) confirm.*(?:based|located|willing)', re.I), 'Yes'),
    (re.compile(r'role.*(?:only )?eligible.*based in|role.*requires.*based in', re.I), 'Yes'),
    (re.compile(r'preferred.*office.*location|choose.*(?:preferred|office)', re.I), None),  # skip if optional
    # Age verification
    (re.compile(r'are you.*18|at least 18|over 18', re.I), 'Yes'),
    # Previous employment at company
    (re.compile(r'have you (?:worked|been employed|previously worked)', re.I), 'No'),
    (re.compile(r'(?:former|previous|current) employee', re.I), 'No'),
    (re.compile(r'worked at .+\?', re.I), 'No'),
    # Privacy/legal acknowledgements
    (re.compile(r'privacy.*acknowledge|acknowledge.*privacy', re.I), 'Yes'),
    (re.compile(r'applicant.*privacy', re.I), 'Yes'),
    (re.compile(r'terms.*conditions|consent.*data', re.I), 'Yes'),
    (re.compile(r'(?:please )?confirm.*(?:you understand|that you)', re.I), 'Yes'),
    (re.compile(r'(?:please )?(?:confirm|acknowledge).*(?:policy|statement|notice)', re.I), 'Yes'),
    # Communications opt-in/out
    (re.compile(r'communications.*sms|sms.*whatsapp|receive.*communications', re.I), 'No'),
    (re.compile(r'text.*message|marketing.*email', re.I), 'No'),
    # Resume format reminders (not a real question — acknowledge)
    (re.compile(r'(?:please )?(?:only )?submit.*(?:pdf|resume)', re.I), 'Yes'),
    # Experience confirmations
    (re.compile(r'(?:do you have|have you had).*years.*experience', re.I), 'Yes'),
    (re.compile(r'(?:hands-on|direct).*experience.*(?:required|role requires)', re.I), 'Yes'),
    # Excited about / interfacing (genuine free-response if long_text, but yes/no if dropdown)
    (re.compile(r'excited about.*interfacing|interfacing directly', re.I), 'Yes'),
    # Employment agreements / non-compete
    (re.compile(r'subject to.*(?:employment|non-?compete|restrictive)', re.I), 'No'),
    # Salary expectations (leave blank / skip if possible)
    (re.compile(r'salary.*expect|desired.*salary|compensation.*expect', re.I), None),
    # EEO / demographic (skip — optional)
    (re.compile(r'gender|race|ethnicity|veteran|disability|demographic', re.I), None),
    (re.compile(r'pronouns', re.I), None),
    # Preferred name (skip — optional)
    (re.compile(r'preferred.*(?:first )?name', re.I), None),
    # Location / city
    (re.compile(r'location.*city|city.*location|current.*location|your.*location|where are you located', re.I), 'Austin, TX'),
    (re.compile(r'what city', re.I), 'Austin'),
    (re.compile(r'please enter your location', re.I), 'Austin, TX'),
    # State / region
    (re.compile(r'(?:which )?state.*(?:reside|located|based|live)|state you currently', re.I), 'Texas'),
    (re.compile(r'select.*state|your state', re.I), 'Texas'),
    # Desired salary
    (re.compile(r'desired.*salary|salary.*expectation|compensation.*expectation', re.I), '180000'),
    # Know anyone / referral
    (re.compile(r'do you know anyone.*(?:works|work) at', re.I), 'No'),
    (re.compile(r'were you referred', re.I), 'No'),
    # AI familiarity
    (re.compile(r'familiarity.*(?:artificial intelligence|AI)|rate.*(?:AI|artificial)', re.I), 'Advanced'),
]


@dataclass
class FormProbeResult:
    complexity: str = 'unknown'  # 'simple', 'complex', 'unknown', 'error'
    has_cover_letter: bool = False
    has_free_response: bool = False
    custom_question_count: int = 0
    auto_answerable: Dict[str, str] = field(default_factory=dict)  # question_id -> default answer
    required_fields: List[str] = field(default_factory=list)
    raw_schema: Optional[Dict] = None
    error: Optional[str] = None


def probe_form(provider: str, token: str, job_id: str) -> FormProbeResult:
    """Probe an ATS application form and classify its complexity.

    Args:
        provider: 'greenhouse' or 'lever'
        token: Board/company token
        job_id: ATS-specific job/posting ID

    Returns:
        FormProbeResult with complexity classification
    """
    if provider == 'greenhouse':
        return _probe_greenhouse(token, job_id)
    elif provider == 'lever':
        return _probe_lever(token, job_id)
    else:
        return FormProbeResult(complexity='unknown', error=f'Unsupported provider: {provider}')


def _probe_greenhouse(token: str, job_id: str) -> FormProbeResult:
    """Probe Greenhouse application form via public Job Board API.

    GET /v1/boards/{token}/jobs/{job_id}?questions=true
    """
    url = f'https://boards-api.greenhouse.io/v1/boards/{token}/jobs/{job_id}'
    params = {'questions': 'true'}

    try:
        resp = requests.get(url, params=params, timeout=10)

        if resp.status_code == 404:
            return FormProbeResult(complexity='error', error='Job not found (404)')
        if resp.status_code in (401, 403):
            return FormProbeResult(complexity='error', error=f'Auth required ({resp.status_code})')

        resp.raise_for_status()
        data = resp.json()
    except requests.Timeout:
        return FormProbeResult(complexity='error', error='Timeout')
    except requests.RequestException as e:
        return FormProbeResult(complexity='error', error=str(e))

    questions = data.get('questions', [])
    if not questions:
        # No questions exposed — treat as unknown (may require auth for questions)
        return FormProbeResult(complexity='unknown', raw_schema=data,
                              error='No questions in response')

    result = FormProbeResult(raw_schema={'questions': questions})
    blocking_questions = []

    for q in questions:
        label = (q.get('label') or '').strip()
        required = q.get('required', False)
        fields = q.get('fields', [])
        label_lower = label.lower()

        # Check if it's a standard field
        if label_lower in GREENHOUSE_STANDARD_FIELDS:
            result.required_fields.append(label)
            continue

        # Check for cover letter — ANY cover letter field = complex (even optional)
        if 'cover' in label_lower and 'letter' in label_lower:
            result.has_cover_letter = True
            result.complexity = 'complex'
            return result

        # Check field types
        field_types = [f.get('type', '') for f in fields]

        # Check if auto-answerable or EEO/demographic (skip)
        auto_answer = _get_auto_answer(label)
        if auto_answer is not _NO_MATCH:
            # Recognized pattern: either auto-answerable (string) or EEO (None)
            if auto_answer is not None:
                for f in fields:
                    if f.get('name'):
                        result.auto_answerable[f['name']] = auto_answer
            continue

        # Non-required fields are fine (optional extras)
        if not required:
            continue

        # Required long_text = free response = complex
        if 'long_text' in field_types:
            result.has_free_response = True
            result.complexity = 'complex'
            return result

        # Required short_text or dropdown we can't auto-answer
        blocking_questions.append(label)
        result.custom_question_count += 1

    if blocking_questions:
        result.complexity = 'complex'
        result.error = f"Required custom fields: {', '.join(blocking_questions[:3])}"
    else:
        result.complexity = 'simple'

    return result


def _probe_lever(token: str, posting_id: str) -> FormProbeResult:
    """Probe Lever application form by scraping the public apply page.

    Lever's API doesn't expose custom questions, so we fetch the HTML
    at jobs.lever.co/{token}/{posting_id}/apply and check for non-standard fields.
    """
    url = f'https://jobs.lever.co/{token}/{posting_id}/apply'

    try:
        resp = requests.get(url, timeout=10, headers={
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        })

        if resp.status_code == 404:
            return FormProbeResult(complexity='error', error='Posting not found (404)')

        resp.raise_for_status()
        html = resp.text
    except requests.Timeout:
        return FormProbeResult(complexity='error', error='Timeout')
    except requests.RequestException as e:
        return FormProbeResult(complexity='error', error=str(e))

    result = FormProbeResult(raw_schema={'url': url})

    # Look for required textareas that are NOT the standard "Additional information" field
    # Standard Lever forms have an optional "Additional information" textarea
    # Custom required textareas indicate free-response questions
    required_textareas = re.findall(
        r'<textarea[^>]*(?:required|data-required)[^>]*>', html, re.I
    )
    if required_textareas:
        result.has_free_response = True
        result.complexity = 'complex'
        result.error = f"{len(required_textareas)} required textarea(s)"
        return result

    # Check for custom question sections (Lever adds these as distinct blocks)
    custom_q_sections = re.findall(
        r'class="[^"]*custom-question[^"]*"', html, re.I
    )
    if custom_q_sections:
        # Has custom questions — check if any are required textareas or inputs
        required_custom = re.findall(
            r'custom-question[^"]*"[^>]*>[^<]*<[^>]*required', html, re.I
        )
        if required_custom:
            result.custom_question_count = len(required_custom)
            result.complexity = 'complex'
            result.error = f"{len(required_custom)} required custom questions"
            return result

    # Check for REQUIRED cover letter upload (not just any mention in page text)
    # Look for file input with "cover" in the context that's marked required
    has_required_cover = bool(re.search(
        r'required[^>]*cover.?letter|cover.?letter[^>]*required', html, re.I
    ))
    if has_required_cover:
        result.has_cover_letter = True
        result.complexity = 'complex'
        return result

    # Standard Lever form — simple
    result.complexity = 'simple'
    return result


def _get_auto_answer(label: str) -> Optional[str]:
    """Check if a question label matches an auto-answerable pattern.

    Returns the default answer string, None for skip (EEO/optional), or
    raises no match (returns sentinel _NO_MATCH).
    """
    for pattern, answer in AUTO_ANSWERABLE_PATTERNS:
        if pattern.search(label):
            return answer
    return _NO_MATCH


class _NoMatch:
    """Sentinel to distinguish 'no match' from 'skip this field (None)'."""
    pass


_NO_MATCH = _NoMatch()
