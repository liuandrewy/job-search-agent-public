"""All file I/O for the auto-apply orchestrator.

Reads/writes session state, appends to log files. Matches existing log
file formats exactly (Markdown tables, section headers, per-job blocks).
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from src.apply.session_guard import validate_state

# ---------------------------------------------------------------------------
# Paths (relative to project root)
# ---------------------------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_SESSION_STATE_PATH = PROJECT_ROOT / '_auto_apply' / 'session_state.json'
APPLY_LOG_PATH = PROJECT_ROOT / 'docs' / 'auto_apply_log.md'
SKIP_LOG_PATH = PROJECT_ROOT / 'docs' / 'auto_apply_skip_log.md'
VALIDATOR_LOG_PATH = PROJECT_ROOT / 'docs' / 'validator_log.md'
FREE_RESPONSE_LOG_PATH = PROJECT_ROOT / 'docs' / 'free_response_log.md'


# ---------------------------------------------------------------------------
# Session state I/O
# ---------------------------------------------------------------------------


def load_session_state(path: Optional[str] = None) -> dict:
    """Load session state from JSON file.

    Returns empty dict if file doesn't exist or is invalid.
    """
    p = Path(path) if path else DEFAULT_SESSION_STATE_PATH
    try:
        with open(p, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}


def write_session_state(
    state: dict,
    path: Optional[str] = None,
    skip_regression: bool = False,
) -> None:
    """Write session state to JSON file after validation.

    Validates using session_guard rules. Raises ValueError if invalid.
    Also performs regression check against the current on-disk state
    unless skip_regression is True (used for fresh session init).
    """
    p = Path(path) if path else DEFAULT_SESSION_STATE_PATH

    # Load previous state for regression protection
    previous_state = None
    if not skip_regression:
        try:
            with open(p, 'r', encoding='utf-8') as f:
                previous_state = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            pass

    violations = validate_state(state, previous_state)
    if violations:
        msg = 'Session state validation failed:\n' + '\n'.join(
            f'  - {v}' for v in violations
        )
        raise ValueError(msg)

    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, 'w', encoding='utf-8') as f:
        json.dump(state, f, indent=2, ensure_ascii=False)
        f.write('\n')


def update_session_state(
    state: dict,
    job: dict,
    outcome: str,
    reason: str,
    rank: int,
) -> None:
    """Update session state dict in-place for a processed job.

    Adds the job to the appropriate outcome array and bumps
    last_processed_rank. Does NOT write to disk — call write_session_state()
    after this.

    Args:
        state: Session state dict (mutated in-place).
        job: Job dict with title, company_name, etc.
        outcome: One of 'submitted', 'hidden', 'skipped', 'manual'.
        reason: Human-readable reason string.
        rank: Queue rank of this job.
    """
    company = job.get('company_name') or 'Unknown'
    title = job.get('title') or 'Unknown'

    entry: dict[str, Any] = {
        'rank': rank,
        'company': company,
    }

    if outcome == 'submitted':
        entry['role'] = title
        salary_info = job.get('salary_max')
        if salary_info:
            entry['salary'] = f'${salary_info:,}'
        else:
            entry['salary'] = 'Not posted'
        state.setdefault('submitted', []).append(entry)

    elif outcome == 'hidden':
        entry['reason'] = reason
        state.setdefault('hidden', []).append(entry)

    elif outcome == 'skipped':
        entry['reason'] = reason
        state.setdefault('skipped', []).append(entry)

    elif outcome == 'manual':
        entry['reason'] = reason
        state.setdefault('manual_pile', []).append(entry)

    # Bump rank
    state['last_processed_rank'] = max(
        state.get('last_processed_rank', 0), rank
    )


# ---------------------------------------------------------------------------
# Apply log (docs/auto_apply_log.md)
# ---------------------------------------------------------------------------

def append_apply_log(job: dict, outcome: str, reason: str) -> None:
    """Append a row to the auto_apply_log.md table.

    Matches the existing format:
    | Company | Role | Location | Cov | Salary | Outcome | Reason | CRM |
    """
    company = job.get('company_name') or 'Unknown'
    title = job.get('title') or 'Unknown'
    location = job.get('location') or job.get('_location_bucket') or ''
    coverage = job.get('_coverage')
    cov_str = f'{coverage}%' if coverage is not None else '-'

    salary_max = job.get('salary_max')
    salary_min = job.get('salary_min')
    if salary_max and salary_min:
        salary_str = f'${salary_min / 1000:.0f}-{salary_max / 1000:.0f}K'
    elif salary_max:
        salary_str = f'${salary_max / 1000:.0f}K'
    else:
        salary_str = 'N/A'

    outcome_label = outcome.capitalize()
    reason_str = reason or '-'
    crm = 'Yes' if outcome == 'submitted' else 'No'

    row = (
        f'| {company} | {title} | {location} | {cov_str} '
        f'| {salary_str} | {outcome_label} | {reason_str} | {crm} |\n'
    )

    with open(APPLY_LOG_PATH, 'a', encoding='utf-8') as f:
        f.write(row)


# ---------------------------------------------------------------------------
# Skip/hide log (docs/auto_apply_skip_log.md)
# ---------------------------------------------------------------------------

def append_skip_log(job: dict, outcome: str, reason: str) -> None:
    """Append an entry to the auto_apply_skip_log.md.

    Matches the existing format — entries grouped by session under
    ### Hidden or ### Skipped headers with table rows:
    | Rank | Company | Role | Reason | Rule |
    """
    company = job.get('company_name') or 'Unknown'
    title = job.get('title') or 'Unknown'
    reason_str = reason or 'No reason'

    # Derive rule label from reason
    reason_lower = reason_str.lower()
    if 'salary' in reason_lower:
        rule = 'Salary'
    elif 'dead link' in reason_lower:
        rule = 'Dead link'
    elif 'talent pool' in reason_lower or 'general interest' in reason_lower:
        rule = 'Title pre-filter'
    elif 'fp&a' in reason_lower:
        rule = 'Title pre-filter'
    elif 'project' in reason_lower and 'manager' in reason_lower:
        rule = 'Title pre-filter'
    elif 'program' in reason_lower and 'manager' in reason_lower:
        rule = 'Title pre-filter'
    elif 's&op' in reason_lower:
        rule = 'Title pre-filter'
    elif 'contract' in reason_lower or 'temp' in reason_lower:
        rule = 'Title pre-filter'
    elif 'domain' in reason_lower:
        rule = 'Domain mismatch'
    elif 'ats' in reason_lower:
        rule = 'ATS routing'
    elif 'blocked' in reason_lower:
        rule = 'Blocked company'
    elif 'already applied' in reason_lower:
        rule = 'Company dedup'
    else:
        rule = 'Other'

    rank_str = str(job.get('_rank', '-'))

    row = f'| {rank_str} | {company} | {title} | {reason_str} | {rule} |\n'

    with open(SKIP_LOG_PATH, 'a', encoding='utf-8') as f:
        f.write(row)


# ---------------------------------------------------------------------------
# Validator log (docs/validator_log.md)
# ---------------------------------------------------------------------------

def append_validator_log(job: dict, result: dict) -> None:
    """Append a validator run to validator_log.md.

    Matches the existing per-job format:
    ### Company — Role (ATS)
    - **Date:** YYYY-MM-DD
    - **Verdict:** PASS/BLOCK
    - **Checked:** N fields, M categories
    - **Issues:** None / list
    - **Action taken:** ...
    """
    company = job.get('company_name') or 'Unknown'
    title = job.get('title') or 'Unknown'
    ats = job.get('_ats_provider') or 'unknown'
    date_str = datetime.now().strftime('%Y-%m-%d')

    passed = result.get('passed', False)
    verdict = 'PASS' if passed else 'BLOCK'
    fields_checked = result.get('fields_checked', 0)
    issues = result.get('issues', [])

    if issues:
        issue_lines = '; '.join(
            f"{iss.get('category', '?')}: {iss.get('message', '?')}"
            for iss in issues
        )
    else:
        issue_lines = 'None'

    block = (
        f'\n### {company} — {title} ({ats})\n'
        f'- **Date:** {date_str}\n'
        f'- **Verdict:** {verdict}\n'
        f'- **Checked:** {fields_checked} fields\n'
        f'- **Issues:** {issue_lines}\n'
        f'- **Action taken:** Path B orchestrator\n'
    )

    with open(VALIDATOR_LOG_PATH, 'a', encoding='utf-8') as f:
        f.write(block)


# ---------------------------------------------------------------------------
# Free-response log (docs/free_response_log.md)
# ---------------------------------------------------------------------------

def append_free_response_log(job: dict, essay_qa: list) -> None:
    """Append essay Q&A to free_response_log.md.

    Matches the existing per-job format:
    ## Company — Role (date, ATS, OUTCOME)
    1. **"Question text"** (required/optional)
       - **Status:** Answered/Pending
       - **Source:** ...
       - **Answer:** ...
    """
    if not essay_qa:
        return

    company = job.get('company_name') or 'Unknown'
    title = job.get('title') or 'Unknown'
    ats = job.get('_ats_provider') or 'unknown'
    date_str = datetime.now().strftime('%Y-%m-%d')
    outcome = job.get('_outcome', 'UNKNOWN').upper()

    block = f'\n## {company} — {title} ({date_str}, {ats}, {outcome})\n'

    for i, qa in enumerate(essay_qa, 1):
        question = qa.get('question', '?')
        required = 'required' if qa.get('required') else 'optional'
        status = qa.get('status', 'Answered')
        source = qa.get('source', 'LLM draft')
        answer = qa.get('answer', '')

        block += (
            f'{i}. **"{question}"** ({required})\n'
            f'   - **Status:** {status}\n'
            f'   - **Source:** {source}\n'
            f'   - **Answer:** {answer}\n'
        )

    with open(FREE_RESPONSE_LOG_PATH, 'a', encoding='utf-8') as f:
        f.write(block)
