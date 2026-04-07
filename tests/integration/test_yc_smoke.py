"""Smoke tests for YC company discovery (require network)."""

import pytest
from src.discovery.yc_companies import (
    search_yc_companies,
    filter_relevant_companies,
    discover_careers_url,
    get_algolia_api_key
)


@pytest.mark.smoke
class TestYcDiscoverySmoke:
    """Smoke tests that verify YC discovery works against live endpoints."""

    def test_algolia_api_key_valid_format(self):
        """Verify Algolia API key is valid format."""
        key = get_algolia_api_key()
        assert len(key) == 64
        assert key.isalnum()

    def test_search_returns_companies(self):
        """Verify Algolia search returns company data."""
        companies = search_yc_companies(location_filter='Austin', max_results=10)

        # Should return a list (may be empty if no Austin companies)
        assert isinstance(companies, list)

        # If we got results, verify structure
        if companies:
            company = companies[0]
            assert 'name' in company
            # Website may not always be present
            assert isinstance(company.get('name'), str)

    def test_search_with_industry_filter(self):
        """Verify industry filter works."""
        companies = search_yc_companies(industry_filter='SaaS', max_results=10)

        assert isinstance(companies, list)

        # SaaS is a common industry, should have results
        if not companies:
            pytest.skip("No SaaS companies returned - may be API issue")

        assert len(companies) > 0

    def test_filter_relevant_companies_integration(self):
        """Test filtering with real search results."""
        # First search for companies
        companies = search_yc_companies(industry_filter='AI', max_results=20)

        if not companies:
            pytest.skip("No companies returned from search")

        # Filter should handle real data without errors
        relevant = filter_relevant_companies(companies)
        assert isinstance(relevant, list)

    def test_discover_careers_url_known_company(self):
        """Test careers URL discovery for a known YC company."""
        # Using a well-known company that should have a careers page
        # Note: This may fail if the company changes their site
        careers_url = discover_careers_url('https://stripe.com')

        # May or may not find it, but should not error
        if careers_url:
            assert careers_url.startswith('http')
            assert 'stripe' in careers_url.lower() or 'greenhouse' in careers_url.lower()

    def test_discover_careers_url_handles_invalid(self):
        """Test careers URL discovery handles invalid domains."""
        # Non-existent domain should return None gracefully
        result = discover_careers_url('https://this-domain-does-not-exist-12345.com')
        assert result is None


@pytest.mark.smoke
class TestYcAlgoliaIntegration:
    """Integration tests for Algolia API access."""

    def test_algolia_endpoint_accessible(self):
        """Verify Algolia endpoint is accessible."""
        import requests

        api_key = get_algolia_api_key()
        url = 'https://45BWZJ1SGC-dsn.algolia.net/1/indexes/YCCompany_production/query'

        headers = {
            'X-Algolia-API-Key': api_key,
            'X-Algolia-Application-Id': '45BWZJ1SGC',
            'Content-Type': 'application/json'
        }

        payload = {
            'query': '',
            'hitsPerPage': 1
        }

        response = requests.post(url, headers=headers, json=payload, timeout=10)

        # Should get 200 or 403 (if key invalid), not connection error
        assert response.status_code in [200, 400, 403]

        if response.status_code == 200:
            data = response.json()
            assert 'hits' in data

    def test_search_remote_companies(self):
        """Verify we can find remote-friendly companies."""
        companies = search_yc_companies(location_filter='Remote', max_results=20)

        assert isinstance(companies, list)

        # Should find at least some remote companies
        # (may fail if YC changes their data structure)
        if companies:
            # Check that we got company-like objects
            for company in companies[:3]:
                assert 'name' in company or 'slug' in company
