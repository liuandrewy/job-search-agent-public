"""Unit tests for token extractor module."""

import pytest
from src.utils.token_extractor import extract_token, get_company_from_url


class TestExtractToken:
    """Tests for the extract_token function."""

    def test_extracts_greenhouse_boards_token(self):
        """Should extract token from boards.greenhouse.io URLs."""
        url = 'https://boards.greenhouse.io/stripe/jobs/123456'
        result = extract_token(url)

        assert result is not None
        assert result['provider'] == 'greenhouse'
        assert result['token'] == 'stripe'

    def test_extracts_greenhouse_job_boards_token(self):
        """Should extract token from job-boards.greenhouse.io URLs."""
        url = 'https://job-boards.greenhouse.io/figma/jobs/789'
        result = extract_token(url)

        assert result is not None
        assert result['provider'] == 'greenhouse'
        assert result['token'] == 'figma'

    def test_extracts_greenhouse_job_boards_eu_token(self):
        """Should extract token from job-boards.eu.greenhouse.io URLs."""
        url = 'https://job-boards.eu.greenhouse.io/figma/jobs/789'
        result = extract_token(url)

        assert result is not None
        assert result['provider'] == 'greenhouse'
        assert result['token'] == 'figma'

    def test_extracts_lever_token(self):
        """Should extract token from jobs.lever.co URLs."""
        url = 'https://jobs.lever.co/netflix/abc-123-def'
        result = extract_token(url)

        assert result is not None
        assert result['provider'] == 'lever'
        assert result['token'] == 'netflix'

    def test_extracts_ashby_token(self):
        """Should extract token from jobs.ashbyhq.com URLs."""
        url = 'https://jobs.ashbyhq.com/notion/12345'
        result = extract_token(url)

        assert result is not None
        assert result['provider'] == 'ashby'
        assert result['token'] == 'notion'

    def test_returns_none_for_unknown_ats(self):
        """Should return None for non-ATS URLs."""
        urls = [
            'https://careers.google.com/jobs/123',
            'https://linkedin.com/jobs/view/456',
            'https://indeed.com/viewjob?jk=abc',
            'https://acme.com/careers/strategy-manager',
        ]

        for url in urls:
            assert extract_token(url) is None

    def test_returns_none_for_numeric_token(self):
        """Should return None when token is purely numeric (likely a job ID)."""
        # This URL structure suggests the first path segment is a job ID, not a company token
        url = 'https://boards.greenhouse.io/12345/jobs/67890'
        result = extract_token(url)

        assert result is None

    def test_handles_token_with_hyphens(self):
        """Should handle company tokens with hyphens."""
        url = 'https://boards.greenhouse.io/my-company-name/jobs/123'
        result = extract_token(url)

        assert result is not None
        assert result['token'] == 'my-company-name'

    def test_handles_token_with_underscores(self):
        """Should handle company tokens with underscores."""
        url = 'https://jobs.lever.co/my_company/abc123'
        result = extract_token(url)

        assert result is not None
        assert result['token'] == 'my_company'

    def test_handles_url_with_query_params(self):
        """Should extract token regardless of query parameters."""
        url = 'https://boards.greenhouse.io/stripe/jobs/123?gh_jid=456&utm_source=linkedin'
        result = extract_token(url)

        assert result is not None
        assert result['token'] == 'stripe'

    def test_handles_https_and_http(self):
        """Should work with both http and https URLs."""
        http_url = 'http://boards.greenhouse.io/acme/jobs/123'
        https_url = 'https://boards.greenhouse.io/acme/jobs/123'

        http_result = extract_token(http_url)
        https_result = extract_token(https_url)

        assert http_result == https_result
        assert http_result['token'] == 'acme'

    def test_handles_empty_url(self):
        """Should handle empty or None URLs gracefully."""
        assert extract_token('') is None
        assert extract_token(None) is None

    def test_handles_url_without_path(self):
        """Should handle URLs with minimal path."""
        url = 'https://jobs.ashbyhq.com/anthropic'
        result = extract_token(url)

        assert result is not None
        assert result['provider'] == 'ashby'
        assert result['token'] == 'anthropic'

    def test_case_insensitive_domain(self):
        """Should handle domains with different cases."""
        url = 'https://BOARDS.GREENHOUSE.IO/Stripe/jobs/123'
        result = extract_token(url)

        assert result is not None
        assert result['provider'] == 'greenhouse'

    def test_rejects_short_tokens(self):
        """Should reject tokens that are too short."""
        url = 'https://boards.greenhouse.io/a/jobs/123'
        result = extract_token(url)

        assert result is None

    # --- Custom domain mapping tests ---

    def test_extracts_doordash_careersatdoordash(self):
        """Should map careersatdoordash.com to greenhouse/doordashusa."""
        url = 'https://careersatdoordash.com/jobs/senior-associate-strategy/7613763/'
        result = extract_token(url)

        assert result is not None
        assert result['provider'] == 'greenhouse'
        assert result['token'] == 'doordashusa'

    def test_extracts_doordash_careers_domain(self):
        """Should map careers.doordash.com to greenhouse/doordashusa."""
        url = 'https://careers.doordash.com/jobs/some-role/1234567/'
        result = extract_token(url)

        assert result is not None
        assert result['provider'] == 'greenhouse'
        assert result['token'] == 'doordashusa'

    def test_custom_domain_with_www_prefix(self):
        """Should strip www. prefix when checking custom domain map."""
        url = 'https://www.careersatdoordash.com/jobs/role/7613763/'
        result = extract_token(url)

        assert result is not None
        assert result['provider'] == 'greenhouse'
        assert result['token'] == 'doordashusa'

    def test_custom_domain_returns_copy(self):
        """Should return a copy, not the original dict from the map."""
        result1 = extract_token('https://careersatdoordash.com/jobs/a/123456/')
        result2 = extract_token('https://careersatdoordash.com/jobs/b/789012/')
        # Mutating one should not affect the other
        result1['extra'] = 'test'
        assert 'extra' not in result2

    def test_extracts_airbnb_careers_domain(self):
        """Should map careers.airbnb.com to greenhouse/airbnb."""
        url = 'https://careers.airbnb.com/positions/7583013'
        result = extract_token(url)

        assert result is not None
        assert result['provider'] == 'greenhouse'
        assert result['token'] == 'airbnb'


    # --- New ATS provider tests ---

    def test_extracts_workable_token(self):
        """Should extract token from apply.workable.com URLs."""
        url = 'https://apply.workable.com/acme-corp/j/ABC123/'
        result = extract_token(url)
        assert result is not None
        assert result['provider'] == 'workable'
        assert result['token'] == 'acme-corp'

    def test_extracts_workable_token_no_path(self):
        url = 'https://apply.workable.com/retool'
        result = extract_token(url)
        assert result is not None
        assert result['provider'] == 'workable'
        assert result['token'] == 'retool'

    def test_extracts_gem_token(self):
        """Should extract token from jobs.gem.com URLs."""
        url = 'https://jobs.gem.com/retool/am9icG9zdDpJ8TCGYh93XAC00AkK4gXz'
        result = extract_token(url)
        assert result is not None
        assert result['provider'] == 'gem'
        assert result['token'] == 'retool'

    def test_extracts_gem_token_no_path(self):
        url = 'https://jobs.gem.com/bluesky'
        result = extract_token(url)
        assert result is not None
        assert result['provider'] == 'gem'
        assert result['token'] == 'bluesky'

    def test_extracts_recruitee_token(self):
        """Should extract token from subdomain of recruitee.com URLs."""
        url = 'https://acme-corp.recruitee.com/o/senior-designer'
        result = extract_token(url)
        assert result is not None
        assert result['provider'] == 'recruitee'
        assert result['token'] == 'acme-corp'

    def test_extracts_pinpoint_token(self):
        """Should extract token from subdomain of pinpointhq.com URLs."""
        url = 'https://acme-corp.pinpointhq.com/postings/senior-manager'
        result = extract_token(url)
        assert result is not None
        assert result['provider'] == 'pinpoint'
        assert result['token'] == 'acme-corp'


class TestGetCompanyFromUrl:
    """Tests for the get_company_from_url function."""

    def test_finds_matching_company(self, sample_companies):
        """Should find company matching URL."""
        url = 'https://boards.greenhouse.io/stripe/jobs/123'
        company = get_company_from_url(url, sample_companies)

        assert company is not None
        assert company['name'] == 'Stripe'

    def test_returns_none_for_unknown_company(self, sample_companies):
        """Should return None for unknown company URLs."""
        url = 'https://boards.greenhouse.io/unknownco/jobs/123'
        company = get_company_from_url(url, sample_companies)

        assert company is None

    def test_returns_none_for_non_ats_url(self, sample_companies):
        """Should return None for non-ATS URLs."""
        url = 'https://stripe.com/careers/strategy-lead'
        company = get_company_from_url(url, sample_companies)

        assert company is None

    def test_matches_correct_provider(self, sample_companies):
        """Should match the correct provider for ambiguous tokens."""
        # Notion uses Lever, not Greenhouse
        lever_url = 'https://jobs.lever.co/notion/abc123'
        company = get_company_from_url(lever_url, sample_companies)

        assert company is not None
        assert company['ats_provider'] == 'lever'

    def test_handles_empty_company_list(self):
        """Should handle empty company list."""
        url = 'https://boards.greenhouse.io/stripe/jobs/123'
        company = get_company_from_url(url, [])

        assert company is None
