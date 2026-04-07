"""Unit tests for token health monitoring."""

import pytest
from unittest.mock import MagicMock, patch
from scripts.audit_tokens import fuzzy_match_score, _build_message


class TestFuzzyMatchScore:
    """Tests for the fuzzy name matching used in token audits."""

    def test_exact_match(self):
        assert fuzzy_match_score("Stripe", "Stripe") == 1.0

    def test_case_insensitive(self):
        assert fuzzy_match_score("stripe", "STRIPE") == 1.0

    def test_substring_match(self):
        """GoMotive contains Motive."""
        score = fuzzy_match_score("Motive", "GoMotive")
        assert score >= 0.9

    def test_substring_match_reverse(self):
        """Motive is contained in Motive Technologies."""
        score = fuzzy_match_score("Motive Technologies", "Motive")
        assert score >= 0.9

    def test_clear_mismatch(self):
        """Completely different companies should score low."""
        score = fuzzy_match_score("Motive", "XYZ Marketing Agency")
        assert score < 0.4

    def test_similar_names(self):
        """Similar but not identical names."""
        score = fuzzy_match_score("DataDog", "Datadog")
        assert score >= 0.9  # Only case difference

    def test_whitespace_handling(self):
        score = fuzzy_match_score("  Stripe  ", "Stripe")
        assert score == 1.0

    def test_partial_overlap(self):
        """Names with some shared tokens."""
        score = fuzzy_match_score("Meta Platforms", "Meta")
        assert score >= 0.9  # Substring

    def test_no_overlap(self):
        score = fuzzy_match_score("Apple", "Zebra")
        assert score < 0.4

    def test_empty_string(self):
        score = fuzzy_match_score("", "Stripe")
        assert score >= 0.0  # Should not crash


class TestBuildMessage:
    def test_dead_token_message(self):
        result = {
            'issue': 'token_dead',
            'token': 'acme',
            'company_name': 'Acme Corp',
            'board_name': None,
            'match_score': 0,
        }
        msg = _build_message(result)
        assert 'acme' in msg
        assert '404' in msg

    def test_mismatch_message(self):
        result = {
            'issue': 'token_mismatch',
            'token': 'motive',
            'company_name': 'Motive',
            'board_name': 'XYZ Agency',
            'match_score': 0.12,
        }
        msg = _build_message(result)
        assert 'XYZ Agency' in msg
        assert 'Motive' in msg
        assert '0.12' in msg


class TestUpdateTokenHealth:
    """Tests for the pipeline's _update_token_health function."""

    def test_maps_filtered_jobs_to_companies(self):
        """Filtered jobs should be mapped back to company IDs via company_token."""
        from src.main import _update_token_health

        companies = [
            {'id': 'c1', 'ats_provider': 'greenhouse', 'ats_token': 'stripe'},
            {'id': 'c2', 'ats_provider': 'greenhouse', 'ats_token': 'figma'},
            {'id': 'c3', 'ats_provider': 'lever', 'ats_token': 'spotify'},
        ]
        filtered_jobs = [
            {'company_token': 'stripe', 'title': 'Ops Manager'},
            {'company_token': 'stripe', 'title': 'Strategy Analyst'},
        ]

        db = MagicMock()
        db.update_zero_result_streaks = MagicMock(return_value=0)

        _update_token_health(companies, filtered_jobs, 'run-123', db)

        db.update_zero_result_streaks.assert_called_once()
        args = db.update_zero_result_streaks.call_args[0]
        companies_with_results = args[0]
        companies_scraped = args[1]

        # Only stripe had filtered jobs
        assert 'c1' in companies_with_results
        assert 'c2' not in companies_with_results
        # All 3 were scraped
        assert companies_scraped == {'c1', 'c2', 'c3'}

    def test_handles_empty_filtered_jobs(self):
        """All companies get zero-result if no jobs pass filter."""
        from src.main import _update_token_health

        companies = [
            {'id': 'c1', 'ats_provider': 'greenhouse', 'ats_token': 'acme'},
        ]
        filtered_jobs = []

        db = MagicMock()
        db.update_zero_result_streaks = MagicMock(return_value=0)

        _update_token_health(companies, filtered_jobs, 'run-123', db)

        args = db.update_zero_result_streaks.call_args[0]
        assert len(args[0]) == 0  # No companies with results
        assert len(args[1]) == 1  # One company scraped

    def test_skips_non_ats_sources(self):
        """BuiltIn, Indeed etc. don't have company tokens to track."""
        from src.main import _update_token_health

        companies = [
            {'id': 'c1', 'ats_provider': 'greenhouse', 'ats_token': 'stripe'},
        ]
        filtered_jobs = [
            {'company_token': None, 'title': 'Ops Manager', 'source': 'builtin'},
        ]

        db = MagicMock()
        db.update_zero_result_streaks = MagicMock(return_value=0)

        _update_token_health(companies, filtered_jobs, 'run-123', db)

        args = db.update_zero_result_streaks.call_args[0]
        # No company matched (builtin job has no token)
        assert len(args[0]) == 0

    def test_exception_is_non_fatal(self):
        """Token health errors should not crash the pipeline."""
        from src.main import _update_token_health

        db = MagicMock()
        db.update_zero_result_streaks = MagicMock(side_effect=Exception("DB error"))

        # Should not raise
        _update_token_health(
            [{'id': 'c1', 'ats_provider': 'greenhouse', 'ats_token': 'x'}],
            [],
            'run-123',
            db
        )
