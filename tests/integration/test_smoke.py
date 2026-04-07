"""Smoke tests that require network/API access.

These tests are marked with @pytest.mark.smoke and should be skipped
in CI environments without proper credentials.

Run with: pytest tests/integration/test_smoke.py -v -m smoke
"""

import pytest

# Mark all tests in this module as smoke tests
pytestmark = pytest.mark.smoke


@pytest.mark.skip(reason="Requires SUPABASE credentials")
class TestSupabaseConnection:
    """Smoke tests for Supabase connectivity."""

    def test_can_connect_to_supabase(self):
        """Should be able to connect to Supabase."""
        from src.storage.supabase_client import get_client

        client = get_client()
        assert client is not None

    def test_can_query_companies(self):
        """Should be able to query companies table."""
        from src.storage.supabase_client import SupabaseClient

        client = SupabaseClient()
        companies = client.get_active_companies()
        assert isinstance(companies, list)


@pytest.mark.skip(reason="Requires LLM_API_KEY")
class TestLLMConnection:
    """Smoke tests for LLM API connectivity."""

    def test_can_connect_to_llm(self):
        """Should be able to connect to LLM API."""
        from src.llm.client import get_llm_client

        client = get_llm_client()
        assert client is not None

    def test_can_classify_job(self):
        """Should be able to classify a test job."""
        from src.llm.client import classify_job

        result = classify_job(
            title="Strategy & Operations Manager",
            company="Test Company",
            description_snippet="Looking for a strategy professional..."
        )

        assert 'category' in result
        assert result['category'] in ('high', 'medium', 'low', 'exclude')


@pytest.mark.skip(reason="Requires network access")
class TestATSAPIs:
    """Smoke tests for direct ATS API access."""

    def test_can_fetch_greenhouse_jobs(self):
        """Should be able to fetch jobs from Greenhouse API."""
        # Will be implemented by Agent 2
        pass

    def test_can_fetch_lever_jobs(self):
        """Should be able to fetch jobs from Lever API."""
        # Will be implemented by Agent 2
        pass

    def test_can_fetch_ashby_jobs(self):
        """Should be able to fetch jobs from Ashby API."""
        # Will be implemented by Agent 2
        pass
