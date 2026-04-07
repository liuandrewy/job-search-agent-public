"""Smoke tests for BuiltIn Austin discovery (require network)."""

import pytest

from src.discovery.builtin import fetch_jobs


@pytest.mark.smoke
class TestBuiltInSmoke:
    def test_fetch_single_page(self):
        """Live fetch of 1 page from BuiltIn Austin."""
        jobs = fetch_jobs(max_pages=1)

        assert isinstance(jobs, list)
        # BuiltIn Austin should have jobs
        assert len(jobs) > 0
        # Verify schema
        for job in jobs:
            assert 'title' in job
            assert 'source' in job
            assert job['source'] == 'builtin'
