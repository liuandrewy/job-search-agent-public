"""PreToolUse hook for _session_state.json writes.

Validates proposed session state against structural, consistency, content,
and regression rules. Blocks invalid writes with exit code 2.

Usage as a Claude Code hook (stdin receives JSON with tool_input.content):
    python -m src.apply.session_guard
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any

# Evidence keywords that must accompany "dead link" hide reasons.
# Must prove a RE-POST SEARCH was done, not just that the link is dead.
# "404" alone is NOT sufficient — it confirms the link died but says nothing
# about whether the role was re-posted on LinkedIn, careers page, etc.
DEAD_LINK_EVIDENCE = re.compile(
    r"404|not found|page (does not|doesn.t) exist|page removed|job closed"
    r"|gone|removed|verified|searched|no re-?post|not re-?posted|truly gone"
    r"|confirmed gone|error.?=.?true|careers page"
    r"|search.{0,20}(linkedin|careers|greenhouse|lever|ashby)",
    re.IGNORECASE,
)

REQUIRED_ARRAYS = ("submitted", "hidden", "manual_pile", "skipped")

MIN_HIDE_REASON_LEN = 10


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def validate_state(
    state: dict[str, Any],
    previous_state: dict[str, Any] | None = None,
) -> list[str]:
    """Return a list of violation messages. Empty list means valid."""
    violations: list[str] = []

    # -- Structural rules --------------------------------------------------
    if "last_processed_rank" not in state:
        violations.append("Missing required field: last_processed_rank")
    elif not isinstance(state["last_processed_rank"], (int, float)):
        violations.append("last_processed_rank must be numeric")

    for arr_name in REQUIRED_ARRAYS:
        if arr_name not in state:
            violations.append(f"Missing required array: {arr_name}")

    # If any structural field is missing we can't do deeper checks.
    if violations:
        return violations

    last_rank: float = state["last_processed_rank"]

    # -- Per-entry structural checks ----------------------------------------
    all_ranks: list[int | float] = []
    for arr_name in REQUIRED_ARRAYS:
        arr = state[arr_name]
        if not isinstance(arr, list):
            violations.append(f"{arr_name} must be an array")
            continue
        for i, entry in enumerate(arr):
            if not isinstance(entry, dict):
                violations.append(f"{arr_name}[{i}]: entry must be an object")
                continue
            # rank
            if "rank" not in entry:
                violations.append(f"{arr_name}[{i}]: missing required field 'rank'")
            elif not isinstance(entry["rank"], (int, float)):
                violations.append(f"{arr_name}[{i}]: 'rank' must be numeric")
            else:
                all_ranks.append(entry["rank"])
            # company
            if "company" not in entry:
                violations.append(f"{arr_name}[{i}]: missing required field 'company'")
            elif not isinstance(entry["company"], str) or not entry["company"].strip():
                violations.append(f"{arr_name}[{i}]: 'company' must be a non-empty string")

    # -- Consistency rules --------------------------------------------------
    # Duplicate ranks within each array (cross-list duplicates are allowed
    # because different jobs can occupy the same queue position when the
    # queue is regenerated between sessions or entries are added manually).
    seen_ranks: dict[int | float, str] = {}
    for arr_name in REQUIRED_ARRAYS:
        arr = state[arr_name]
        if not isinstance(arr, list):
            continue
        seen_in_list: set[int | float] = set()
        for entry in arr:
            rank = entry.get("rank")
            if rank is None or not isinstance(rank, (int, float)):
                continue
            if rank in seen_in_list:
                violations.append(
                    f"Duplicate rank {rank} within '{arr_name}'"
                )
            seen_in_list.add(rank)
            seen_ranks[rank] = arr_name

    # Ranks must not exceed last_processed_rank
    for rank in all_ranks:
        if rank > last_rank:
            violations.append(
                f"Rank {rank} exceeds last_processed_rank ({last_rank})"
            )

    # -- Content rules: hidden entries --------------------------------------
    if isinstance(state.get("hidden"), list):
        for i, entry in enumerate(state["hidden"]):
            if not isinstance(entry, dict):
                continue
            reason = entry.get("reason", "")
            if not isinstance(reason, str) or len(reason) < MIN_HIDE_REASON_LEN:
                violations.append(
                    f"hidden[{i}]: reason must be >= {MIN_HIDE_REASON_LEN} characters "
                    f"(got {len(reason) if isinstance(reason, str) else 0})"
                )
            elif re.search(r"dead\s+link", reason, re.IGNORECASE):
                if not DEAD_LINK_EVIDENCE.search(reason):
                    violations.append(
                        f"hidden[{i}]: 'dead link' reason must include evidence "
                        f"(e.g. 404, not found, verified, page removed, job closed, "
                        f"error=true, careers page, gone, removed)"
                    )

    # -- Content rules: submitted entries -----------------------------------
    if isinstance(state.get("submitted"), list):
        seen_submissions: set[tuple[str, str]] = set()
        for i, entry in enumerate(state["submitted"]):
            if not isinstance(entry, dict):
                continue
            if "role" not in entry:
                violations.append(f"submitted[{i}]: missing required field 'role'")
            company = entry.get("company", "")
            role = entry.get("role", "")
            if isinstance(company, str) and isinstance(role, str) and company and role:
                key = (company.lower(), role.lower())
                if key in seen_submissions:
                    violations.append(
                        f"submitted[{i}]: duplicate company+role: "
                        f"{company} / {role}"
                    )
                else:
                    seen_submissions.add(key)

    # -- Regression protection ----------------------------------------------
    if previous_state is not None:
        prev_rank = previous_state.get("last_processed_rank")
        if isinstance(prev_rank, (int, float)) and last_rank < prev_rank:
            violations.append(
                f"last_processed_rank decreased from {prev_rank} to {last_rank}"
            )

        # Submitted entries must not disappear
        prev_submitted = previous_state.get("submitted")
        if isinstance(prev_submitted, list):
            new_submitted = state.get("submitted", [])
            new_keys: set[tuple[str, str]] = set()
            if isinstance(new_submitted, list):
                for entry in new_submitted:
                    if isinstance(entry, dict):
                        c = entry.get("company", "")
                        r = entry.get("role", "")
                        if isinstance(c, str) and isinstance(r, str):
                            new_keys.add((c.lower(), r.lower()))

            for entry in prev_submitted:
                if not isinstance(entry, dict):
                    continue
                c = entry.get("company", "")
                r = entry.get("role", "")
                if isinstance(c, str) and isinstance(r, str) and c and r:
                    if (c.lower(), r.lower()) not in new_keys:
                        violations.append(
                            f"Submitted entry disappeared: {c} / {r}"
                        )

    return violations


# ---------------------------------------------------------------------------
# Hook entry point
# ---------------------------------------------------------------------------

def _load_previous_state(file_path: str) -> dict[str, Any] | None:
    """Load the current on-disk state for regression comparison."""
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return None


def main() -> int:
    """Read hook payload from stdin, validate, return exit code."""
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError) as exc:
        print(f"Failed to parse hook payload: {exc}", file=sys.stderr)
        return 2

    tool_input = payload.get("tool_input", {})
    file_path = tool_input.get("file_path", "")
    content_str = tool_input.get("content", "")

    # Only guard session_state.json writes (lives in _auto_apply/)
    if not file_path.endswith("session_state.json"):
        return 0

    # Parse the proposed content
    try:
        state = json.loads(content_str)
    except (json.JSONDecodeError, ValueError):
        print("Invalid JSON in proposed _session_state.json content", file=sys.stderr)
        return 2

    if not isinstance(state, dict):
        print("Session state must be a JSON object", file=sys.stderr)
        return 2

    # Load previous state from disk for regression checks
    previous_state = _load_previous_state(file_path)

    violations = validate_state(state, previous_state)

    if violations:
        msg = "Session state validation failed:\n" + "\n".join(
            f"  - {v}" for v in violations
        )
        print(msg, file=sys.stderr)
        return 2

    return 0


if __name__ == "__main__":
    sys.exit(main())
