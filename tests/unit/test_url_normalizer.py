"""Unit tests for URL normalizer module."""

from src.utils.url_normalizer import normalize_url, extract_domain, is_ats_url


class TestNormalizeUrl:
    """Tests for the normalize_url function."""

    def test_strips_utm_params(self):
        """Should remove UTM tracking parameters."""
        url = 'https://boards.greenhouse.io/acme/jobs/123?utm_source=google&utm_medium=cpc&utm_campaign=jobs'
        result = normalize_url(url)
        assert result == 'https://boards.greenhouse.io/acme/jobs/123'

    def test_strips_gh_jid(self):
        """Should remove Greenhouse gh_jid parameter."""
        url = 'https://boards.greenhouse.io/acme/jobs/123?gh_jid=456'
        result = normalize_url(url)
        assert result == 'https://boards.greenhouse.io/acme/jobs/123'

    def test_strips_lever_source(self):
        """Should remove Lever source tracking parameters."""
        url = 'https://jobs.lever.co/acme/abc123?lever-source=LinkedIn&lever-origin=applied'
        result = normalize_url(url)
        assert result == 'https://jobs.lever.co/acme/abc123'

    def test_normalizes_protocol_to_https(self):
        """Should convert http to https."""
        url = 'http://boards.greenhouse.io/acme/jobs/123'
        result = normalize_url(url)
        assert result.startswith('https://')
        assert 'http://' not in result

    def test_preserves_path(self):
        """Should preserve non-canonical Greenhouse paths."""
        url = 'https://boards.greenhouse.io/acme/jobs/123/apply'
        result = normalize_url(url)
        assert '/acme/jobs/123/apply' in result

    def test_handles_no_params(self):
        """Should handle URLs without query parameters."""
        url = 'https://boards.greenhouse.io/acme/jobs/123'
        result = normalize_url(url)
        assert result == 'https://boards.greenhouse.io/acme/jobs/123'

    def test_strips_ref_param(self):
        """Should remove ref tracking parameter."""
        url = 'https://boards.greenhouse.io/acme/jobs/123?ref=linkedin'
        result = normalize_url(url)
        assert result == 'https://boards.greenhouse.io/acme/jobs/123'

    def test_strips_source_param(self):
        """Should remove source tracking parameter."""
        url = 'https://jobs.ashbyhq.com/acme/123?source=indeed'
        result = normalize_url(url)
        assert result == 'https://jobs.ashbyhq.com/acme/123'

    def test_preserves_non_tracking_params(self):
        """Should preserve non-tracking query parameters."""
        url = 'https://boards.greenhouse.io/acme/jobs/123?location=austin'
        result = normalize_url(url)
        assert 'location=austin' in result

    def test_removes_trailing_slash(self):
        """Should remove trailing slashes from path."""
        url = 'https://boards.greenhouse.io/acme/jobs/123/'
        result = normalize_url(url)
        assert result == 'https://boards.greenhouse.io/acme/jobs/123'

    def test_lowercases_domain(self):
        """Should lowercase the domain."""
        url = 'https://Boards.Greenhouse.IO/acme/jobs/123'
        result = normalize_url(url)
        assert 'boards.greenhouse.io' in result.lower()

    def test_handles_empty_url(self):
        """Should handle empty URLs gracefully."""
        assert normalize_url('') == ''
        assert normalize_url(None) is None

    def test_multiple_tracking_params(self):
        """Should strip multiple tracking parameters at once."""
        url = 'https://boards.greenhouse.io/acme/jobs/123?utm_source=google&gh_jid=456&ref=indeed&fbclid=abc'
        result = normalize_url(url)
        assert result == 'https://boards.greenhouse.io/acme/jobs/123'

    def test_greenhouse_alias_host_is_canonicalized(self):
        """job-boards.greenhouse.io should normalize to boards.greenhouse.io."""
        url = 'https://job-boards.greenhouse.io/Acme/jobs/123?gh_jid=123'
        result = normalize_url(url)
        assert result == 'https://boards.greenhouse.io/acme/jobs/123'

    def test_greenhouse_eu_alias_host_is_canonicalized(self):
        """job-boards.eu.greenhouse.io should normalize to boards.greenhouse.io."""
        url = 'https://job-boards.eu.greenhouse.io/Acme/jobs/123?gh_jid=123'
        result = normalize_url(url)
        assert result == 'https://boards.greenhouse.io/acme/jobs/123'

    def test_custom_doordash_url_is_canonicalized(self):
        """DoorDash branded Greenhouse URLs should map to board canonical URLs."""
        url = 'https://careersatdoordash.com/jobs/senior-manager-strategic-growth---strategy-operations/6702001/'
        result = normalize_url(url)
        assert result == 'https://boards.greenhouse.io/doordashusa/jobs/6702001'

    def test_custom_airbnb_url_is_canonicalized(self):
        """Airbnb branded Greenhouse positions URLs should map to board canonical URLs."""
        url = 'https://careers.airbnb.com/positions/7583013/'
        result = normalize_url(url)
        assert result == 'https://boards.greenhouse.io/airbnb/jobs/7583013'

    def test_ashby_path_case_is_canonicalized(self):
        """Ashby token/job IDs should normalize to lowercase path."""
        url = 'https://jobs.ashbyhq.com/EliseAI/6666B438-B752-4B08-A102-5989C551380A'
        result = normalize_url(url)
        assert result == 'https://jobs.ashbyhq.com/eliseai/6666b438-b752-4b08-a102-5989c551380a'


class TestExtractDomain:
    """Tests for the extract_domain function."""

    def test_extracts_greenhouse_domain(self):
        """Should extract Greenhouse domain."""
        url = 'https://boards.greenhouse.io/acme/jobs/123'
        assert extract_domain(url) == 'boards.greenhouse.io'

    def test_extracts_lever_domain(self):
        """Should extract Lever domain."""
        url = 'https://jobs.lever.co/acme/abc123'
        assert extract_domain(url) == 'jobs.lever.co'

    def test_extracts_ashby_domain(self):
        """Should extract Ashby domain."""
        url = 'https://jobs.ashbyhq.com/acme'
        assert extract_domain(url) == 'jobs.ashbyhq.com'

    def test_lowercases_domain(self):
        """Should return lowercase domain."""
        url = 'https://BOARDS.GREENHOUSE.IO/acme'
        assert extract_domain(url) == 'boards.greenhouse.io'

    def test_removes_www_prefix(self):
        """Should strip www. prefix for consistent host matching."""
        url = 'https://www.boards.greenhouse.io/acme/jobs/123'
        assert extract_domain(url) == 'boards.greenhouse.io'


class TestIsAtsUrl:
    """Tests for the is_ats_url function."""

    def test_identifies_greenhouse_boards(self):
        """Should identify boards.greenhouse.io URLs."""
        assert is_ats_url('https://boards.greenhouse.io/acme/jobs/123') is True

    def test_identifies_greenhouse_job_boards(self):
        """Should identify job-boards.greenhouse.io URLs."""
        assert is_ats_url('https://job-boards.greenhouse.io/acme/jobs/123') is True

    def test_identifies_greenhouse_eu_job_boards(self):
        """Should identify job-boards.eu.greenhouse.io URLs."""
        assert is_ats_url('https://job-boards.eu.greenhouse.io/acme/jobs/123') is True

    def test_identifies_lever(self):
        """Should identify jobs.lever.co URLs."""
        assert is_ats_url('https://jobs.lever.co/acme/abc123') is True

    def test_identifies_ashby(self):
        """Should identify jobs.ashbyhq.com URLs."""
        assert is_ats_url('https://jobs.ashbyhq.com/acme') is True

    def test_rejects_non_ats_urls(self):
        """Should reject non-ATS URLs."""
        assert is_ats_url('https://acme.com/careers') is False
        assert is_ats_url('https://linkedin.com/jobs/123') is False
        assert is_ats_url('https://indeed.com/viewjob') is False
