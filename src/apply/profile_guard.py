"""PreToolUse hook: block browser_fill_form calls with wrong identity values
or from the orchestrator (top-level) instead of a subagent.

Claude Code hook (PreToolUse). Reads JSON from stdin describing a
browser_fill_form tool call, then:
1. Blocks if the caller is the orchestrator (no agent_id) — only subagents fill forms
2. Blocks if identity fields (name, email, phone, zip) don't match PROFILE

Every invocation is logged to _guard_log.jsonl for observability.

Exit codes:
    0 — allow
    2 — block (stderr describes the violation)
"""

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Dict, Tuple

# Ensure project root is on sys.path so `src.apply` resolves
# when this script is invoked directly by a Claude Code hook.
_PROJECT_ROOT = str(Path(__file__).resolve().parents[2])
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from src.apply.answer_profile import PROFILE

# Log file for observability — append one JSON line per hook invocation
_LOG_FILE = Path(__file__).resolve().parents[2] / "_auto_apply" / "guard_log.jsonl"

# Canonical identity values
_CANONICAL = {
    "name": PROFILE["name"],
    "email": PROFILE["email"],
    "phone": PROFILE["phone"],
    "zip": "00000",
}

# Label patterns → canonical key
# Each tuple: (compiled regex matching label/ref text, canonical dict key)
_FIELD_GUARDS: List[Tuple[re.Pattern, str]] = [
    (re.compile(r"\b(full\s*name|your\s*name|first\s*.*last|candidate\s*name)\b", re.I), "name"),
    (re.compile(r"\b(first\s*name)\b", re.I), "first_name"),
    (re.compile(r"\b(last\s*name|surname|family\s*name)\b", re.I), "last_name"),
    (re.compile(r"\b(e[\-\s]?mail)\b", re.I), "email"),
    (re.compile(r"\b(phone|mobile|cell|telephone)\b", re.I), "phone"),
    (re.compile(r"\b(zip\s*code|postal\s*code|zip)\b", re.I), "zip"),
]


def _digits_only(value: str) -> str:
    return re.sub(r"\D", "", value)


def _normalize(key: str, value: str) -> str:
    """Normalize a field value for comparison."""
    value = value.strip()
    if key == "phone":
        return _digits_only(value)
    if key == "email":
        return value.lower()
    if key in ("name", "first_name", "last_name"):
        return value.lower()
    return value


def _canonical_value(key: str) -> str:
    """Return the normalized canonical value for a guard key."""
    if key == "first_name":
        return _CANONICAL["name"].split()[0].lower()
    if key == "last_name":
        return _CANONICAL["name"].split()[-1].lower()
    raw = _CANONICAL[key]
    return _normalize(key, raw)


def check_fields(fields: List[Dict]) -> Tuple[bool, str]:
    """Check a list of {ref, value} dicts against identity guards.

    Returns:
        (allowed, message) — allowed=True means all OK, allowed=False means
        a mismatch was found. message describes the violation when blocked.
    """
    if not fields:
        return True, ""

    for field in fields:
        ref = field.get("ref", field.get("selector", field.get("label", "")))
        value = field.get("value", "")
        if not ref or not value:
            continue

        ref_str = str(ref)
        value_str = str(value)

        for pattern, guard_key in _FIELD_GUARDS:
            if pattern.search(ref_str):
                norm_value = _normalize(guard_key, value_str)
                expected = _canonical_value(guard_key)
                if norm_value != expected:
                    return False, (
                        f"BLOCKED: identity field '{ref_str}' has value "
                        f"'{value_str}' but expected '{expected}' "
                        f"(guard: {guard_key})"
                    )
                break  # matched a guard, passed — no need to check other patterns

    return True, ""


def _extract_fields(tool_input: dict) -> List[Dict]:
    """Extract field list from various browser_fill_form input formats."""
    # Format 1: fields: [{ref, value}, ...]
    if "fields" in tool_input and isinstance(tool_input["fields"], list):
        return tool_input["fields"]
    # Format 2: values: [{ref, value}, ...]
    if "values" in tool_input and isinstance(tool_input["values"], list):
        return tool_input["values"]
    # Format 3: single {selector, value}
    if "selector" in tool_input and "value" in tool_input:
        return [{"ref": tool_input["selector"], "value": tool_input["value"]}]
    return []


def _log(event: dict) -> None:
    """Append a JSON line to guard_log.jsonl. Best-effort, never raises."""
    try:
        _LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        event["ts"] = datetime.now(timezone.utc).isoformat()
        with open(_LOG_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(event) + "\n")
    except Exception:
        pass  # logging must never break the hook


def main() -> None:
    """Hook entry point: read stdin JSON, check caller + fields, exit 0 or 2."""
    try:
        raw = sys.stdin.read()
        if not raw.strip():
            sys.exit(0)
        payload = json.loads(raw)
    except (json.JSONDecodeError, Exception):
        # Malformed input → fail open
        sys.exit(0)

    tool_name = payload.get("tool_name", "")
    agent_id = payload.get("agent_id")
    tool_input = payload.get("tool_input", {})
    if not isinstance(tool_input, dict):
        sys.exit(0)

    # --- Gate 1: Block orchestrator-level fill calls ---
    # Only subagents (form-fill agent) should call browser_fill_form.
    # The orchestrator (no agent_id) must dispatch the subagent instead.
    if not agent_id:
        msg = (
            "BLOCKED: browser_fill_form called from orchestrator (top-level). "
            "The orchestrator must dispatch the form-fill subagent — it never "
            "fills form fields directly. See SKILL.md section 3.2."
        )
        _log({"guard": "profile_guard", "verdict": "BLOCK",
              "reason": "orchestrator_fill", "tool": tool_name})
        print(msg, file=sys.stderr)
        sys.exit(2)

    # --- Gate 2: Check identity field values ---
    fields = _extract_fields(tool_input)
    allowed, message = check_fields(fields)

    if not allowed:
        _log({"guard": "profile_guard", "verdict": "BLOCK",
              "reason": "identity_mismatch", "detail": message,
              "agent_id": agent_id})
        print(message, file=sys.stderr)
        sys.exit(2)

    _log({"guard": "profile_guard", "verdict": "ALLOW",
          "fields_checked": len(fields), "agent_id": agent_id})
    sys.exit(0)


if __name__ == "__main__":
    main()
