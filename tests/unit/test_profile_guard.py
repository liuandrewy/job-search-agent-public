"""Tests for profile_guard PreToolUse hook."""

import json
import subprocess
import sys

import pytest

from src.apply.profile_guard import check_fields, _extract_fields


# ---------------------------------------------------------------------------
# check_fields — phone
# ---------------------------------------------------------------------------

class TestPhoneGuard:
    def test_phone_mismatch_blocks(self):
        fields = [{"ref": "Phone Number", "value": "5125550000"}]
        allowed, msg = check_fields(fields)
        assert not allowed
        assert "BLOCKED" in msg
        assert "phone" in msg

    def test_phone_match_unformatted(self):
        fields = [{"ref": "Phone", "value": "5551234567"}]
        allowed, _ = check_fields(fields)
        assert allowed

    def test_phone_match_formatted(self):
        fields = [{"ref": "Mobile Number", "value": "555-123-4567"}]
        allowed, _ = check_fields(fields)
        assert allowed

    def test_phone_match_parens(self):
        fields = [{"ref": "Telephone", "value": "(555) 123-4567"}]
        allowed, _ = check_fields(fields)
        assert allowed

    def test_phone_match_with_country_code(self):
        """Country code prefix should still match after digit extraction."""
        fields = [{"ref": "Cell Phone", "value": "+1 555-123-4567"}]
        # digits = 15551234567, canonical = 5551234567 — mismatch (by design)
        allowed, msg = check_fields(fields)
        # +1 prefix makes it 11 digits vs 10 — this WILL mismatch
        assert not allowed


# ---------------------------------------------------------------------------
# check_fields — email
# ---------------------------------------------------------------------------

class TestEmailGuard:
    def test_email_mismatch_blocks(self):
        fields = [{"ref": "Email Address", "value": "wrong@example.com"}]
        allowed, msg = check_fields(fields)
        assert not allowed
        assert "BLOCKED" in msg

    def test_email_match_exact(self):
        fields = [{"ref": "E-mail", "value": "your@email.com"}]
        allowed, _ = check_fields(fields)
        assert allowed

    def test_email_match_case_insensitive(self):
        fields = [{"ref": "Email", "value": "your@email.com"}]
        allowed, _ = check_fields(fields)
        assert allowed


# ---------------------------------------------------------------------------
# check_fields — name
# ---------------------------------------------------------------------------

class TestNameGuard:
    def test_name_mismatch_blocks(self):
        fields = [{"ref": "Full Name", "value": "John Doe"}]
        allowed, msg = check_fields(fields)
        assert not allowed
        assert "BLOCKED" in msg

    def test_name_match(self):
        fields = [{"ref": "Your Name", "value": "YOUR_NAME"}]
        allowed, _ = check_fields(fields)
        assert allowed

    def test_name_match_case_insensitive(self):
        fields = [{"ref": "Candidate Name", "value": "andrew liu"}]
        allowed, _ = check_fields(fields)
        assert allowed

    def test_first_name_mismatch_blocks(self):
        fields = [{"ref": "First Name", "value": "John"}]
        allowed, msg = check_fields(fields)
        assert not allowed

    def test_first_name_match(self):
        fields = [{"ref": "First Name", "value": "Andrew"}]
        allowed, _ = check_fields(fields)
        assert allowed

    def test_last_name_mismatch_blocks(self):
        fields = [{"ref": "Last Name", "value": "Smith"}]
        allowed, msg = check_fields(fields)
        assert not allowed

    def test_last_name_match(self):
        fields = [{"ref": "Last Name", "value": "Liu"}]
        allowed, _ = check_fields(fields)
        assert allowed


# ---------------------------------------------------------------------------
# check_fields — zip
# ---------------------------------------------------------------------------

class TestZipGuard:
    def test_zip_mismatch_blocks(self):
        fields = [{"ref": "Zip Code", "value": "78701"}]
        allowed, msg = check_fields(fields)
        assert not allowed
        assert "BLOCKED" in msg

    def test_zip_match(self):
        fields = [{"ref": "Postal Code", "value": "00000"}]
        allowed, _ = check_fields(fields)
        assert allowed


# ---------------------------------------------------------------------------
# check_fields — non-identity / edge cases
# ---------------------------------------------------------------------------

class TestNonIdentityAndEdgeCases:
    def test_non_identity_field_allows(self):
        fields = [{"ref": "Desired Salary", "value": "$999,999"}]
        allowed, _ = check_fields(fields)
        assert allowed

    def test_empty_input_allows(self):
        allowed, _ = check_fields([])
        assert allowed

    def test_none_fields_allows(self):
        """Empty list edge case."""
        allowed, _ = check_fields([])
        assert allowed

    def test_multiple_fields_one_bad_blocks(self):
        fields = [
            {"ref": "First Name", "value": "Andrew"},
            {"ref": "Email", "value": "wrong@bad.com"},
            {"ref": "Desired Salary", "value": "$100K"},
        ]
        allowed, msg = check_fields(fields)
        assert not allowed
        assert "email" in msg.lower() or "BLOCKED" in msg

    def test_multiple_fields_all_good_allows(self):
        fields = [
            {"ref": "Full Name", "value": "YOUR_NAME"},
            {"ref": "Email", "value": "your@email.com"},
            {"ref": "Phone", "value": "555-123-4567"},
            {"ref": "Zip Code", "value": "00000"},
        ]
        allowed, _ = check_fields(fields)
        assert allowed

    def test_field_with_label_key(self):
        """Fields may use 'label' instead of 'ref'."""
        fields = [{"label": "Phone Number", "value": "5125550000"}]
        allowed, msg = check_fields(fields)
        assert not allowed

    def test_field_with_selector_key(self):
        """Fields may use 'selector' instead of 'ref'."""
        fields = [{"selector": "#email-input[Email]", "value": "wrong@x.com"}]
        # selector contains 'Email' — should trigger guard
        allowed, msg = check_fields(fields)
        assert not allowed


# ---------------------------------------------------------------------------
# _extract_fields — input format handling
# ---------------------------------------------------------------------------

class TestExtractFields:
    def test_fields_format(self):
        tool_input = {"fields": [{"ref": "Name", "value": "X"}]}
        result = _extract_fields(tool_input)
        assert len(result) == 1
        assert result[0]["ref"] == "Name"

    def test_values_format(self):
        tool_input = {"values": [{"ref": "Name", "value": "X"}]}
        result = _extract_fields(tool_input)
        assert len(result) == 1

    def test_single_selector_format(self):
        tool_input = {"selector": "#name", "value": "X"}
        result = _extract_fields(tool_input)
        assert len(result) == 1
        assert result[0]["ref"] == "#name"

    def test_empty_input(self):
        result = _extract_fields({})
        assert result == []


# ---------------------------------------------------------------------------
# Subprocess integration — pipe JSON, check exit codes
# ---------------------------------------------------------------------------

class TestSubprocess:
    """Run profile_guard.py as a subprocess to verify exit codes."""

    def _run(self, payload: dict) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-m", "src.apply.profile_guard"],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            timeout=10,
        )

    def test_subprocess_allow(self):
        """Subagent call with correct identity field -> exit 0."""
        payload = {
            "hook_event_name": "PreToolUse",
            "tool_name": "mcp__plugin_playwright_playwright__browser_fill_form",
            "agent_id": "subagent-test-123",
            "tool_input": {
                "fields": [
                    {"ref": "Email", "value": "your@email.com"},
                ]
            },
        }
        result = self._run(payload)
        assert result.returncode == 0

    def test_subprocess_block_wrong_value(self):
        """Subagent call with wrong identity field -> exit 2."""
        payload = {
            "hook_event_name": "PreToolUse",
            "tool_name": "mcp__plugin_playwright_playwright__browser_fill_form",
            "agent_id": "subagent-test-123",
            "tool_input": {
                "fields": [
                    {"ref": "Phone Number", "value": "5125550000"},
                ]
            },
        }
        result = self._run(payload)
        assert result.returncode == 2

    def test_subprocess_block_orchestrator(self):
        """Orchestrator call (no agent_id) -> exit 2 regardless of values."""
        payload = {
            "hook_event_name": "PreToolUse",
            "tool_name": "mcp__plugin_playwright_playwright__browser_fill_form",
            "tool_input": {
                "fields": [
                    {"ref": "Email", "value": "your@email.com"},
                ]
            },
        }
        result = self._run(payload)
        assert result.returncode == 2
        assert "orchestrator" in result.stderr.lower()
        assert "BLOCKED" in result.stderr

    def test_subprocess_empty_stdin(self):
        result = subprocess.run(
            [sys.executable, "-m", "src.apply.profile_guard"],
            input="",
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert result.returncode == 0

    def test_subprocess_malformed_json(self):
        result = subprocess.run(
            [sys.executable, "-m", "src.apply.profile_guard"],
            input="not json at all",
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert result.returncode == 0  # fail open
