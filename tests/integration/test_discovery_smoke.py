"""Smoke tests for discovery modules (require network)."""

import pytest
from src.discovery import greenhouse, lever, ashby


@pytest.mark.smoke
class TestGreenhouseSmoke:
    def test_fetch_known_company(self):
        """Verify Greenhouse API returns data for known company."""
        # Using a company likely to have job postings
        jobs = greenhouse.fetch_jobs('stripe')
        assert isinstance(jobs, list)
        # May be empty if no openings, but should not error

    def test_fetch_nonexistent_returns_empty(self):
        """Verify 404 handling."""
        jobs = greenhouse.fetch_jobs('this-company-definitely-does-not-exist-12345')
        assert jobs == []


@pytest.mark.smoke
class TestLeverSmoke:
    def test_fetch_known_company(self):
        """Verify Lever API returns data for known company."""
        jobs = lever.fetch_jobs('notion')
        assert isinstance(jobs, list)

    def test_fetch_nonexistent_returns_empty(self):
        """Verify 404 handling."""
        jobs = lever.fetch_jobs('this-company-definitely-does-not-exist-12345')
        assert jobs == []


@pytest.mark.smoke
class TestAshbySmoke:
    def test_fetch_known_company(self):
        """Verify Ashby parsing works for known company."""
        jobs = ashby.fetch_jobs('ramp')
        assert isinstance(jobs, list)

    def test_fetch_nonexistent_returns_empty(self):
        """Verify 404 handling."""
        jobs = ashby.fetch_jobs('this-company-definitely-does-not-exist-12345')
        assert jobs == []
