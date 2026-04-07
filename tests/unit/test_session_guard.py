"""Tests for src.apply.session_guard -- session state write validation."""

from __future__ import annotations

import json
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

import pytest

from src.apply.session_guard import validate_state

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _valid_state() -> dict:
    """Return a minimal well-formed session state."""
    return {
        "session_date": "2026-04-01",
        "queue_source": "test",
        "last_processed_rank": 10,
        "submitted": [
            {"rank": 5, "company": "Acme", "role": "Strategy Lead"},
        ],
        "hidden": [
            {"rank": 2, "company": "BadCorp", "reason": "Domain mismatch -- wrong function entirely"},
        ],
        "manual_pile": [
            {"rank": 8, "company": "ManualCo", "reason": "Workday ATS"},
        ],
        "skipped": [
            {"rank": 3, "company": "SkipCo", "reason": "Free-response essays required"},
        ],
    }


# ---------------------------------------------------------------------------
# 1. Valid state passes
# ---------------------------------------------------------------------------

class TestValidState:
    def test_well_formed_state_passes(self):
        assert validate_state(_valid_state()) == []

    def test_empty_arrays_pass(self):
        state = _valid_state()
        state["submitted"] = []
        state["hidden"] = []
        state["manual_pile"] = []
        state["skipped"] = []
        state["last_processed_rank"] = 0
        assert validate_state(state) == []


# ---------------------------------------------------------------------------
# 2-5. Structural rules
# ---------------------------------------------------------------------------

class TestStructuralRules:
    def test_missing_last_processed_rank_blocks(self):
        state = _valid_state()
        del state["last_processed_rank"]
        violations = validate_state(state)
        assert any("last_processed_rank" in v for v in violations)

    def test_non_numeric_last_processed_rank_blocks(self):
        state = _valid_state()
        state["last_processed_rank"] = "ten"
        violations = validate_state(state)
        assert any("numeric" in v for v in violations)

    def test_missing_hidden_array_blocks(self):
        state = _valid_state()
        del state["hidden"]
        violations = validate_state(state)
        assert any("hidden" in v for v in violations)

    def test_missing_submitted_array_blocks(self):
        state = _valid_state()
        del state["submitted"]
        violations = validate_state(state)
        assert any("submitted" in v for v in violations)

    def test_missing_manual_pile_array_blocks(self):
        state = _valid_state()
        del state["manual_pile"]
        violations = validate_state(state)
        assert any("manual_pile" in v for v in violations)

    def test_missing_skipped_array_blocks(self):
        state = _valid_state()
        del state["skipped"]
        violations = validate_state(state)
        assert any("skipped" in v for v in violations)

    def test_entry_missing_rank_blocks(self):
        state = _valid_state()
        state["hidden"] = [{"company": "NoRank", "reason": "Some long enough reason text"}]
        violations = validate_state(state)
        assert any("rank" in v.lower() for v in violations)

    def test_entry_missing_company_blocks(self):
        state = _valid_state()
        state["hidden"] = [{"rank": 1, "reason": "Some long enough reason text"}]
        violations = validate_state(state)
        assert any("company" in v.lower() for v in violations)

    def test_entry_empty_company_blocks(self):
        state = _valid_state()
        state["hidden"] = [{"rank": 1, "company": "  ", "reason": "Some long enough reason text"}]
        violations = validate_state(state)
        assert any("company" in v.lower() for v in violations)


# ---------------------------------------------------------------------------
# 6-7. Consistency rules
# ---------------------------------------------------------------------------

class TestConsistencyRules:
    def test_duplicate_rank_across_arrays_allowed(self):
        state = _valid_state()
        # rank 5 already in submitted, add to hidden too — cross-list dupes are OK
        # (different jobs can share a rank when queue is regenerated between sessions)
        state["hidden"].append(
            {"rank": 5, "company": "Dupe", "reason": "Duplicate rank test reason text"}
        )
        violations = validate_state(state)
        assert not any("Duplicate rank 5" in v for v in violations)

    def test_duplicate_rank_within_same_array_blocks(self):
        state = _valid_state()
        state["skipped"].append(
            {"rank": 3, "company": "Other", "reason": "Another reason"}
        )
        violations = validate_state(state)
        assert any("Duplicate rank 3" in v for v in violations)

    def test_rank_exceeds_last_processed_blocks(self):
        state = _valid_state()
        state["hidden"].append(
            {"rank": 100, "company": "Future", "reason": "Way too far ahead in processing"}
        )
        violations = validate_state(state)
        assert any("exceeds last_processed_rank" in v for v in violations)

    def test_rank_equal_to_last_processed_passes(self):
        state = _valid_state()
        state["last_processed_rank"] = 10
        state["hidden"].append(
            {"rank": 10, "company": "AtEdge", "reason": "Exactly at the processing boundary"}
        )
        assert validate_state(state) == []


# ---------------------------------------------------------------------------
# 8-11. Content rules: hidden reasons
# ---------------------------------------------------------------------------

class TestHiddenReasonRules:
    def test_short_hide_reason_blocks(self):
        state = _valid_state()
        state["hidden"] = [{"rank": 1, "company": "X", "reason": "bad"}]
        violations = validate_state(state)
        assert any(">= 10 characters" in v for v in violations)

    def test_dead_link_without_evidence_blocks(self):
        state = _valid_state()
        state["hidden"] = [
            {"rank": 1, "company": "GoneCo", "reason": "Dead link -- no further info"}
        ]
        violations = validate_state(state)
        assert any("evidence" in v for v in violations)

    def test_dead_link_with_404_only_blocks(self):
        """A 404 confirms the link is dead but doesn't prove a re-post search."""
        state = _valid_state()
        state["hidden"] = [
            {"rank": 1, "company": "GoneCo", "reason": "Dead link (BuiltIn 404)"}
        ]
        violations = validate_state(state)
        assert any("evidence" in v for v in violations)

    def test_dead_link_with_verified_passes(self):
        state = _valid_state()
        state["hidden"] = [
            {"rank": 1, "company": "GoneCo", "reason": "Dead link -- verified via search"}
        ]
        assert validate_state(state) == []

    def test_dead_link_with_searched_passes(self):
        state = _valid_state()
        state["hidden"] = [
            {"rank": 1, "company": "GoneCo", "reason": "Dead link (404, searched LinkedIn + careers, no re-post)"}
        ]
        assert validate_state(state) == []

    def test_dead_link_with_no_repost_passes(self):
        state = _valid_state()
        state["hidden"] = [
            {"rank": 1, "company": "GoneCo", "reason": "Dead link (Workday 404, no re-post found)"}
        ]
        assert validate_state(state) == []

    def test_dead_link_with_truly_gone_passes(self):
        state = _valid_state()
        state["hidden"] = [
            {"rank": 1, "company": "GoneCo", "reason": "Dead link -- truly gone from all boards"}
        ]
        assert validate_state(state) == []

    def test_dead_link_with_confirmed_gone_passes(self):
        state = _valid_state()
        state["hidden"] = [
            {"rank": 1, "company": "GoneCo", "reason": "Dead link (confirmed gone, checked LinkedIn)"}
        ]
        assert validate_state(state) == []

    def test_dead_link_with_search_linkedin_passes(self):
        state = _valid_state()
        state["hidden"] = [
            {"rank": 1, "company": "GoneCo", "reason": "Dead link (404, search on LinkedIn found nothing)"}
        ]
        assert validate_state(state) == []

    def test_dead_link_with_search_careers_passes(self):
        state = _valid_state()
        state["hidden"] = [
            {"rank": 1, "company": "GoneCo", "reason": "Dead link (search careers page, role not listed)"}
        ]
        assert validate_state(state) == []

    def test_dead_link_not_reposted_passes(self):
        state = _valid_state()
        state["hidden"] = [
            {"rank": 1, "company": "GoneCo", "reason": "Dead link (Wellfound 404, not reposted anywhere)"}
        ]
        assert validate_state(state) == []

    def test_dead_link_error_true_only_blocks(self):
        """error=true alone doesn't prove a re-post search was done."""
        state = _valid_state()
        state["hidden"] = [
            {"rank": 1, "company": "GoneCo", "reason": "Dead link (redirect error=true in URL)"}
        ]
        violations = validate_state(state)
        assert any("evidence" in v for v in violations)


# ---------------------------------------------------------------------------
# 12. Content rules: submitted entries
# ---------------------------------------------------------------------------

class TestSubmittedRules:
    def test_submitted_missing_role_blocks(self):
        state = _valid_state()
        state["submitted"] = [{"rank": 1, "company": "NoRole"}]
        violations = validate_state(state)
        assert any("role" in v.lower() for v in violations)

    def test_duplicate_company_role_blocks(self):
        state = _valid_state()
        state["submitted"] = [
            {"rank": 1, "company": "Acme", "role": "Strategy Lead"},
            {"rank": 4, "company": "Acme", "role": "Strategy Lead"},
        ]
        violations = validate_state(state)
        assert any("duplicate company+role" in v.lower() for v in violations)

    def test_duplicate_company_role_case_insensitive(self):
        state = _valid_state()
        state["submitted"] = [
            {"rank": 1, "company": "Acme", "role": "Strategy Lead"},
            {"rank": 4, "company": "acme", "role": "strategy lead"},
        ]
        violations = validate_state(state)
        assert any("duplicate" in v.lower() for v in violations)


# ---------------------------------------------------------------------------
# 13-15. Regression protection
# ---------------------------------------------------------------------------

class TestRegressionProtection:
    def test_rank_decrease_blocks(self):
        previous = _valid_state()
        previous["last_processed_rank"] = 50

        new_state = _valid_state()
        new_state["last_processed_rank"] = 30

        violations = validate_state(new_state, previous_state=previous)
        assert any("decreased" in v for v in violations)

    def test_rank_same_passes(self):
        previous = _valid_state()
        previous["last_processed_rank"] = 10

        new_state = _valid_state()
        new_state["last_processed_rank"] = 10

        assert validate_state(new_state, previous_state=previous) == []

    def test_rank_increase_passes(self):
        previous = _valid_state()
        previous["last_processed_rank"] = 10

        new_state = deepcopy(_valid_state())
        new_state["last_processed_rank"] = 20

        assert validate_state(new_state, previous_state=previous) == []

    def test_missing_submitted_entry_blocks(self):
        previous = _valid_state()
        previous["submitted"] = [
            {"rank": 5, "company": "Acme", "role": "Strategy Lead"},
            {"rank": 7, "company": "BigCo", "role": "Ops Manager"},
        ]

        new_state = _valid_state()
        new_state["submitted"] = [
            {"rank": 5, "company": "Acme", "role": "Strategy Lead"},
            # BigCo / Ops Manager was dropped!
        ]

        violations = validate_state(new_state, previous_state=previous)
        assert any("BigCo" in v and "disappeared" in v for v in violations)

    def test_first_write_no_previous_file_passes(self):
        """When there's no previous state, regression checks are skipped."""
        state = _valid_state()
        assert validate_state(state, previous_state=None) == []


# ---------------------------------------------------------------------------
# Subprocess integration test
# ---------------------------------------------------------------------------

class TestSubprocessIntegration:
    """Pipe JSON to the script and check exit codes."""

    def _run_hook(self, state_content: str | dict, file_path: str = "/project/_session_state.json") -> subprocess.CompletedProcess:
        if isinstance(state_content, dict):
            state_content = json.dumps(state_content)
        payload = {
            "session_id": "test-123",
            "hook_event_name": "PreToolUse",
            "tool_name": "Write",
            "tool_input": {
                "file_path": file_path,
                "content": state_content,
            },
        }
        return subprocess.run(
            [sys.executable, "-m", "src.apply.session_guard"],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            cwd=str(PROJECT_ROOT),
        )

    def test_valid_state_exit_0(self):
        result = self._run_hook(_valid_state())
        assert result.returncode == 0, f"stderr: {result.stderr}"

    def test_invalid_state_exit_2(self):
        bad_state = _valid_state()
        del bad_state["last_processed_rank"]
        result = self._run_hook(bad_state)
        assert result.returncode == 2
        assert "last_processed_rank" in result.stderr

    def test_invalid_json_exit_2(self):
        result = self._run_hook("{not valid json!!")
        assert result.returncode == 2
        assert "Invalid JSON" in result.stderr

    def test_non_session_state_file_exit_0(self):
        """Writes to other files should be allowed through."""
        result = self._run_hook(
            '{"whatever": true}',
            file_path="/project/some_other_file.json",
        )
        assert result.returncode == 0

    def test_non_dict_json_exit_2(self):
        result = self._run_hook('"just a string"')
        assert result.returncode == 2
        assert "JSON object" in result.stderr
