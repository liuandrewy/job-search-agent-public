"""Unit tests for src.apply.llm_client (Claude CLI subprocess wrapper)."""

import json
import subprocess
from unittest.mock import patch, MagicMock

import pytest

from src.apply.llm_client import _extract_json, call_llm, call_llm_text


# ---------------------------------------------------------------------------
# _extract_json helper
# ---------------------------------------------------------------------------

class TestExtractJson:
    """Test JSON extraction from raw LLM text."""

    def test_clean_json(self):
        raw = '{"decision": "PROCEED", "reason": "good fit"}'
        assert _extract_json(raw) == {"decision": "PROCEED", "reason": "good fit"}

    def test_json_in_markdown_code_block(self):
        raw = '```json\n{"decision": "HIDE", "reason": "wrong domain"}\n```'
        assert _extract_json(raw) == {"decision": "HIDE", "reason": "wrong domain"}

    def test_json_in_plain_code_block(self):
        raw = '```\n{"answer": "Yes"}\n```'
        assert _extract_json(raw) == {"answer": "Yes"}

    def test_json_with_surrounding_whitespace(self):
        raw = '  \n  {"key": "value"}  \n  '
        assert _extract_json(raw) == {"key": "value"}

    def test_malformed_json_raises(self):
        with pytest.raises(json.JSONDecodeError):
            _extract_json("{not valid json}")

    def test_empty_string_raises(self):
        with pytest.raises(json.JSONDecodeError):
            _extract_json("")


# ---------------------------------------------------------------------------
# Helpers for mocking subprocess.run
# ---------------------------------------------------------------------------

def _make_result(stdout: str, returncode: int = 0, stderr: str = ""):
    """Build a fake subprocess.CompletedProcess."""
    return subprocess.CompletedProcess(
        args=["claude", "-p"],
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
    )


# ---------------------------------------------------------------------------
# call_llm tests
# ---------------------------------------------------------------------------

class TestCallLlm:
    """Test call_llm retry logic and JSON parsing via Claude CLI."""

    @patch("src.apply.llm_client.subprocess.run")
    def test_successful_call(self, mock_run):
        mock_run.return_value = _make_result(
            '{"decision": "PROCEED", "reason": "good fit"}'
        )
        result = call_llm(system="test", user_message="test")
        assert result == {"decision": "PROCEED", "reason": "good fit"}
        assert mock_run.call_count == 1

    @patch("src.apply.llm_client.subprocess.run")
    def test_json_in_code_block(self, mock_run):
        mock_run.return_value = _make_result(
            '```json\n{"answer": "Yes", "confidence": "high"}\n```'
        )
        result = call_llm(system="test", user_message="test")
        assert result == {"answer": "Yes", "confidence": "high"}

    @patch("src.apply.llm_client.subprocess.run")
    def test_retry_on_json_parse_error(self, mock_run):
        """First call returns bad JSON, second succeeds."""
        mock_run.side_effect = [
            _make_result("not json at all"),
            _make_result('{"decision": "HIDE", "reason": "retry worked"}'),
        ]
        result = call_llm(system="test", user_message="test")
        assert result["decision"] == "HIDE"
        assert mock_run.call_count == 2

    @patch("src.apply.llm_client.subprocess.run")
    def test_retry_on_cli_timeout(self, mock_run):
        """First call times out, second succeeds."""
        mock_run.side_effect = [
            subprocess.TimeoutExpired(cmd="claude", timeout=120),
            _make_result('{"ok": true}'),
        ]
        result = call_llm(system="test", user_message="test")
        assert result == {"ok": True}
        assert mock_run.call_count == 2

    @patch("src.apply.llm_client.subprocess.run")
    def test_raises_after_two_failures(self, mock_run):
        """Both attempts fail — should raise ValueError."""
        mock_run.side_effect = [
            _make_result("bad json 1"),
            _make_result("bad json 2"),
        ]
        with pytest.raises(ValueError, match="LLM call failed after 2 attempts"):
            call_llm(system="test", user_message="test")

    @patch("src.apply.llm_client.subprocess.run")
    def test_two_timeouts_raises(self, mock_run):
        """Both attempts time out — should raise ValueError."""
        mock_run.side_effect = [
            subprocess.TimeoutExpired(cmd="claude", timeout=120),
            subprocess.TimeoutExpired(cmd="claude", timeout=120),
        ]
        with pytest.raises(ValueError, match="LLM call failed after 2 attempts"):
            call_llm(system="test", user_message="test")

    @patch("src.apply.llm_client.subprocess.run")
    def test_nonzero_exit_retries(self, mock_run):
        """CLI non-zero exit code triggers retry."""
        mock_run.side_effect = [
            _make_result("", returncode=1, stderr="some error"),
            _make_result('{"ok": true}'),
        ]
        result = call_llm(system="test", user_message="test")
        assert result == {"ok": True}
        assert mock_run.call_count == 2

    @patch("src.apply.llm_client.subprocess.run")
    def test_empty_response_retries(self, mock_run):
        """Empty stdout triggers retry."""
        mock_run.side_effect = [
            _make_result(""),
            _make_result('{"ok": true}'),
        ]
        result = call_llm(system="test", user_message="test")
        assert result == {"ok": True}

    @patch("src.apply.llm_client.subprocess.run")
    def test_model_mapping(self, mock_run):
        """Full model IDs get mapped to short names for CLI."""
        mock_run.return_value = _make_result('{"ok": true}')
        call_llm(system="s", user_message="u", model="claude-sonnet-4-20250514")
        args = mock_run.call_args[0][0]
        assert '--model' in args
        model_idx = args.index('--model')
        assert args[model_idx + 1] == 'sonnet'

    @patch("src.apply.llm_client.subprocess.run")
    def test_prompt_piped_via_stdin(self, mock_run):
        """Full prompt is piped via stdin (not CLI arg) to avoid length limits."""
        mock_run.return_value = _make_result('{"ok": true}')
        call_llm(system="SYS_PROMPT", user_message="USER_MSG")
        # Check stdin input was provided
        stdin_text = mock_run.call_args[1]["input"]
        assert "SYS_PROMPT" in stdin_text
        assert "USER_MSG" in stdin_text
        # CLI args should use '-' for stdin
        args = mock_run.call_args[0][0]
        assert args[2] == '-'  # claude -p -

    @patch("src.apply.llm_client.subprocess.run")
    def test_passes_timeout(self, mock_run):
        """subprocess.run is called with timeout=120."""
        mock_run.return_value = _make_result('{"ok": true}')
        call_llm(system="s", user_message="u")
        assert mock_run.call_args[1]["timeout"] == 120


# ---------------------------------------------------------------------------
# call_llm_text tests
# ---------------------------------------------------------------------------


class TestCallLlmText:
    """Test call_llm_text — raw text response (no JSON parsing)."""

    @patch("src.apply.llm_client.subprocess.run")
    def test_returns_raw_text(self, mock_run):
        mock_run.return_value = _make_result("This is a raw essay response.")
        result = call_llm_text(system="", user_message="Write an essay")
        assert result == "This is a raw essay response."

    @patch("src.apply.llm_client.subprocess.run")
    def test_strips_whitespace(self, mock_run):
        mock_run.return_value = _make_result("  \n  some text  \n  ")
        result = call_llm_text(system="", user_message="test")
        assert result == "some text"

    @patch("src.apply.llm_client.subprocess.run")
    def test_no_json_parsing(self, mock_run):
        """Even if response looks like JSON, return as raw text."""
        mock_run.return_value = _make_result('{"this": "is json"}')
        result = call_llm_text(system="", user_message="test")
        assert result == '{"this": "is json"}'
        assert isinstance(result, str)

    @patch("src.apply.llm_client.subprocess.run")
    def test_retry_on_cli_error(self, mock_run):
        mock_run.side_effect = [
            _make_result("", returncode=1, stderr="error"),
            _make_result("retry worked"),
        ]
        result = call_llm_text(system="", user_message="test")
        assert result == "retry worked"
        assert mock_run.call_count == 2

    @patch("src.apply.llm_client.subprocess.run")
    def test_raises_after_two_failures(self, mock_run):
        mock_run.side_effect = [
            _make_result("", returncode=1, stderr="err1"),
            _make_result("", returncode=1, stderr="err2"),
        ]
        with pytest.raises(ValueError, match="LLM text call failed"):
            call_llm_text(system="", user_message="test")

    @patch("src.apply.llm_client.subprocess.run")
    def test_empty_system_prompt(self, mock_run):
        """When system is empty, only user_message is sent."""
        mock_run.return_value = _make_result("output")
        call_llm_text(system="", user_message="just the user msg")
        stdin_text = mock_run.call_args[1]["input"]
        assert "just the user msg" in stdin_text

    @patch("src.apply.llm_client.subprocess.run")
    def test_timeout_retries(self, mock_run):
        mock_run.side_effect = [
            subprocess.TimeoutExpired(cmd="claude", timeout=120),
            _make_result("success after timeout"),
        ]
        result = call_llm_text(system="", user_message="test")
        assert result == "success after timeout"
