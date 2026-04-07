"""Smoke tests for Workday discovery against live API."""

import pytest


@pytest.mark.smoke
class TestWorkdaySmoke:
    def test_check_known_board(self):
        """Verify we can reach a known Workday board and get a job count."""
        from src.discovery.workday import check_workday_board
        count = check_workday_board('https://dell.wd1.myworkdayjobs.com/External')
        assert count > 0

    def test_fetch_single_company(self):
        """Verify fetch_jobs returns jobs from a known board."""
        from src.discovery.workday import fetch_jobs
        jobs = fetch_jobs('https://dell.wd1.myworkdayjobs.com/External')
        assert isinstance(jobs, list)
        assert len(jobs) > 0
        for job in jobs:
            assert job['source'] == 'workday_api'
            assert 'title' in job
            assert 'apply_url' in job
