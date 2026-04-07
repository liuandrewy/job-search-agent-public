"""Smoke tests for pipeline (require DB + network)."""

import pytest

# Mark all tests in this module as smoke tests
pytestmark = pytest.mark.smoke


class TestPipelineSafeFetch:
    """Tests for safe_fetch that don't require network."""

    def test_safe_fetch_handles_exception(self):
        """Verify safe_fetch doesn't raise on error."""
        from src.main import safe_fetch
        from unittest.mock import MagicMock

        def failing_fn():
            raise ValueError("Test error")

        mock_db = MagicMock()
        # Should return empty list, not raise
        result = safe_fetch('test', 'test_id', failing_fn, 'fake-run-id', mock_db)
        assert result == []
        # Should log the error
        mock_db.log_pipeline_error.assert_called_once()

    def test_safe_fetch_returns_results_on_success(self):
        """Verify safe_fetch returns function results on success."""
        from src.main import safe_fetch
        from unittest.mock import MagicMock

        test_jobs = [{'title': 'Job 1'}, {'title': 'Job 2'}]

        def success_fn():
            return test_jobs

        mock_db = MagicMock()
        result = safe_fetch('test', 'test_id', success_fn, 'fake-run-id', mock_db)
        assert result == test_jobs
        mock_db.log_pipeline_error.assert_not_called()


@pytest.mark.skip(reason="Requires full environment setup")
class TestPipelineSmoke:
    """Full pipeline smoke tests."""

    def test_pipeline_runs_in_dry_mode(self):
        """Pipeline should complete in DRY_RUN mode."""
        import os
        os.environ['DRY_RUN'] = 'true'

        from src.main import run_pipeline

        stats = run_pipeline()
        assert 'jobs_discovered' in stats
        assert 'jobs_after_dedup' in stats

    def test_pipeline_creates_run_record(self):
        """Pipeline should create a run record in database."""
        from src.main import run_pipeline
        from src.storage.supabase_client import SupabaseClient

        run_pipeline()

        db = SupabaseClient()
        recent_runs = db.get_recent_runs(limit=1)
        assert len(recent_runs) > 0
