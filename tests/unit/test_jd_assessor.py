"""Unit tests for src.apply.jd_assessor."""

from unittest.mock import patch

import pytest

from src.apply.jd_assessor import (
    SALARY_FLOORS,
    _parse_salary_max,
    assess_jd,
)


# ---------------------------------------------------------------------------
# _parse_salary_max helper
# ---------------------------------------------------------------------------

class TestParseSalaryMax:

    def test_range_k_format(self):
        assert _parse_salary_max("$150K-$200K") == 200_000

    def test_range_full_numbers(self):
        assert _parse_salary_max("$150,000-$200,000") == 200_000

    def test_single_value_k(self):
        assert _parse_salary_max("$180K") == 180_000

    def test_single_value_full(self):
        assert _parse_salary_max("$175,000") == 175_000

    def test_lowercase_k(self):
        assert _parse_salary_max("$120k-$160k") == 160_000

    def test_none_input(self):
        assert _parse_salary_max(None) is None

    def test_empty_string(self):
        assert _parse_salary_max("") is None

    def test_no_dollar_amounts(self):
        assert _parse_salary_max("competitive salary") is None

    def test_small_number_treated_as_thousands(self):
        # "$200" should be interpreted as $200K
        assert _parse_salary_max("$200") == 200_000


# ---------------------------------------------------------------------------
# assess_jd tests (mocking call_llm)
# ---------------------------------------------------------------------------

class TestAssessJd:

    @patch("src.apply.jd_assessor.call_llm")
    def test_proceed_passthrough(self, mock_call):
        """LLM says PROCEED, no salary — passes through."""
        mock_call.return_value = {
            "decision": "PROCEED",
            "reason": "Strategy role, good fit",
            "salary_from_jd": None,
        }
        result = assess_jd(
            title="Director of Strategy",
            company="Acme Corp",
            location="Austin, TX",
            jd_text="Strategy and operations role...",
            salary_info=None,
            coverage=75.0,
            location_bucket="austin",
        )
        assert result["decision"] == "PROCEED"
        assert result["reason"] == "Strategy role, good fit"

    @patch("src.apply.jd_assessor.call_llm")
    def test_hide_passthrough(self, mock_call):
        """LLM says HIDE — passes through."""
        mock_call.return_value = {
            "decision": "HIDE",
            "reason": "Clinical domain expertise required",
            "salary_from_jd": None,
        }
        result = assess_jd(
            title="Clinical Ops Manager",
            company="HealthCo",
            location="Remote",
            jd_text="Clinical operations...",
            salary_info=None,
            coverage=40.0,
            location_bucket="remote",
        )
        assert result["decision"] == "HIDE"

    @patch("src.apply.jd_assessor.call_llm")
    def test_manual_passthrough(self, mock_call):
        """LLM says MANUAL — passes through."""
        mock_call.return_value = {
            "decision": "MANUAL",
            "reason": "Cover letter required",
            "salary_from_jd": None,
        }
        result = assess_jd(
            title="BizOps Lead",
            company="TechCo",
            location="NYC",
            jd_text="...",
            salary_info=None,
            coverage=80.0,
            location_bucket="ny",
        )
        assert result["decision"] == "MANUAL"

    @patch("src.apply.jd_assessor.call_llm")
    def test_salary_override_austin(self, mock_call):
        """LLM says PROCEED but salary below Austin floor → HIDE."""
        mock_call.return_value = {
            "decision": "PROCEED",
            "reason": "Good strategy fit",
            "salary_from_jd": "$120K-$160K",
        }
        result = assess_jd(
            title="Strategy Manager",
            company="StartupCo",
            location="Austin, TX",
            jd_text="...",
            salary_info=None,
            coverage=70.0,
            location_bucket="austin",
        )
        assert result["decision"] == "HIDE"
        assert "Salary override" in result["reason"]
        assert "160,000" in result["reason"]
        assert "180,000" in result["reason"]

    @patch("src.apply.jd_assessor.call_llm")
    def test_salary_override_sf(self, mock_call):
        """LLM says PROCEED but salary below SF floor → HIDE."""
        mock_call.return_value = {
            "decision": "PROCEED",
            "reason": "BizOps role fits",
            "salary_from_jd": "$170K-$190K",
        }
        result = assess_jd(
            title="BizOps Manager",
            company="SFCo",
            location="San Francisco",
            jd_text="...",
            salary_info=None,
            coverage=65.0,
            location_bucket="sf",
        )
        assert result["decision"] == "HIDE"
        assert "200,000" in result["reason"]

    @patch("src.apply.jd_assessor.call_llm")
    def test_salary_above_floor_keeps_proceed(self, mock_call):
        """Salary above floor — decision stays PROCEED."""
        mock_call.return_value = {
            "decision": "PROCEED",
            "reason": "Great fit",
            "salary_from_jd": "$200K-$250K",
        }
        result = assess_jd(
            title="Director of Ops",
            company="BigCo",
            location="Austin, TX",
            jd_text="...",
            salary_info=None,
            coverage=80.0,
            location_bucket="austin",
        )
        assert result["decision"] == "PROCEED"

    @patch("src.apply.jd_assessor.call_llm")
    def test_invalid_decision_defaults_to_manual(self, mock_call):
        """Unknown decision string → normalized to MANUAL."""
        mock_call.return_value = {
            "decision": "MAYBE",
            "reason": "Ambiguous",
            "salary_from_jd": None,
        }
        result = assess_jd(
            title="Some Role",
            company="Co",
            location="Remote",
            jd_text="...",
            salary_info=None,
            coverage=50.0,
            location_bucket="remote",
        )
        assert result["decision"] == "MANUAL"

    @patch("src.apply.jd_assessor.call_llm")
    def test_malformed_response_missing_decision(self, mock_call):
        """Response missing decision key → defaults to MANUAL."""
        mock_call.return_value = {
            "reason": "No decision field",
            "salary_from_jd": None,
        }
        result = assess_jd(
            title="Ops Lead",
            company="Co",
            location="Remote",
            jd_text="...",
            salary_info=None,
            coverage=60.0,
            location_bucket="remote",
        )
        assert result["decision"] == "MANUAL"

    @patch("src.apply.jd_assessor.call_llm")
    def test_llm_error_propagates(self, mock_call):
        """call_llm raises ValueError → should propagate."""
        mock_call.side_effect = ValueError("LLM call failed after 2 attempts")
        with pytest.raises(ValueError, match="LLM call failed"):
            assess_jd(
                title="Test",
                company="Co",
                location="Remote",
                jd_text="...",
                salary_info=None,
                coverage=50.0,
                location_bucket="remote",
            )

    def test_salary_floors_have_expected_keys(self):
        """Verify all expected location buckets are defined."""
        expected = {"austin", "remote", "sf", "ny", "seattle", "chi_atl"}
        assert set(SALARY_FLOORS.keys()) == expected

    @patch("src.apply.jd_assessor.call_llm")
    def test_jd_text_truncated(self, mock_call):
        """Long JD text should be truncated to 8000 chars in the API call."""
        mock_call.return_value = {
            "decision": "PROCEED",
            "reason": "ok",
            "salary_from_jd": None,
        }
        long_jd = "x" * 20_000
        assess_jd(
            title="Test",
            company="Co",
            location="Remote",
            jd_text=long_jd,
            salary_info=None,
            coverage=50.0,
            location_bucket="remote",
        )
        # Verify the user_message passed to call_llm doesn't contain the full 20K
        user_msg = mock_call.call_args.kwargs.get("user_message") or mock_call.call_args[1].get("user_message") or mock_call.call_args[0][1]
        assert len(user_msg) < 10_000  # 8000 JD + headers
