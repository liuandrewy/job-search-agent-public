"""Unit tests for processing modules."""

import pytest
from src.processing import deduplication, filters, scoring


class TestDeduplication:
    def test_deduplicate_by_canonical_url(self):
        """Same URL = same job."""
        jobs = [
            {'apply_url': 'https://boards.greenhouse.io/company/jobs/123?utm_source=linkedin', 'title': 'PM', 'source': 'indeed'},
            {'apply_url': 'https://boards.greenhouse.io/company/jobs/123?gh_jid=456', 'title': 'PM', 'source': 'greenhouse_api'},
        ]
        result = deduplication.deduplicate_jobs(jobs)
        assert len(result) == 1
        # Should keep greenhouse_api as it has higher authority
        assert result[0]['source'] == 'greenhouse_api'

    def test_different_urls_not_deduped(self):
        """Different URLs = different jobs."""
        jobs = [
            {'apply_url': 'https://boards.greenhouse.io/company/jobs/123', 'title': 'PM', 'source': 'builtin'},
            {'apply_url': 'https://boards.greenhouse.io/company/jobs/456', 'title': 'PM', 'source': 'builtin'},
        ]
        result = deduplication.deduplicate_jobs(jobs)
        assert len(result) == 2

    def test_source_authority_ranking(self):
        """Direct API > aggregator."""
        assert deduplication.get_source_authority('greenhouse_api') > \
               deduplication.get_source_authority('indeed')
        assert deduplication.get_source_authority('lever_api') > \
               deduplication.get_source_authority('builtin')
        assert deduplication.get_source_authority('ashby_api') == \
               deduplication.get_source_authority('greenhouse_api')

    def test_merge_job_records_keeps_higher_authority(self):
        """Merge keeps higher authority source."""
        existing = {'title': 'PM', 'source': 'indeed', 'location': 'Austin'}
        new = {'title': 'Product Manager', 'source': 'greenhouse_api', 'location': ''}

        merged = deduplication.merge_job_records(existing, new)
        assert merged['source'] == 'greenhouse_api'  # Higher authority
        assert merged['title'] == 'Product Manager'  # From higher authority
        assert merged['location'] == 'Austin'  # Filled from lower authority

    def test_deduplicate_empty_list(self):
        """Empty list returns empty list."""
        assert deduplication.deduplicate_jobs([]) == []

    def test_deduplicate_adds_canonical_url(self):
        """Deduplication adds canonical_url field."""
        jobs = [
            {'apply_url': 'https://boards.greenhouse.io/co/jobs/123?utm_source=test', 'title': 'PM', 'source': 'builtin'},
        ]
        result = deduplication.deduplicate_jobs(jobs)
        assert len(result) == 1
        assert 'canonical_url' in result[0]
        # Should have tracking params stripped
        assert 'utm_source' not in result[0]['canonical_url']


class TestFilters:
    def test_austin_is_valid_location(self):
        assert filters.is_valid_location("Austin, TX") == True

    def test_austin_texas_is_valid_location(self):
        assert filters.is_valid_location("Austin, Texas") == True

    def test_remote_is_valid_location(self):
        assert filters.is_valid_location("Remote") == True
        assert filters.is_valid_location("Remote, USA") == True
        assert filters.is_valid_location("Anywhere") == True

    def test_usa_alone_is_invalid_location(self):
        # "USA", "United States" alone should NOT pass - too permissive
        assert filters.is_valid_location("USA") == False
        assert filters.is_valid_location("United States") == False
        assert filters.is_valid_location("New York, NY, USA") == False
        assert filters.is_valid_location("San Francisco, CA • United States") == False
        assert filters.is_valid_location("New York, New York, United States") == False

    def test_remote_non_us_is_invalid(self):
        # Remote jobs restricted to non-US countries should fail
        assert filters.is_valid_location("Remote - Canada") == False
        assert filters.is_valid_location("Remote - UK") == False
        assert filters.is_valid_location("Remote - Germany") == False
        assert filters.is_valid_location("Remote (EMEA)") == False
        assert filters.is_valid_location("Remote - India") == False
        assert filters.is_valid_location("Anywhere in Europe") == False

    def test_austin_texas_variants(self):
        # All Austin/Texas variants should pass
        assert filters.is_valid_location("Austin, TX") == True
        assert filters.is_valid_location("Austin, Texas, United States") == True
        assert filters.is_valid_location("TX") == True
        assert filters.is_valid_location("Dallas, TX") == True  # TX match

    def test_new_york_is_invalid_location(self):
        assert filters.is_valid_location("New York, NY") == False

    def test_san_francisco_is_invalid_location(self):
        assert filters.is_valid_location("San Francisco, CA") == False

    def test_empty_location_is_invalid(self):
        assert filters.is_valid_location("") == False
        assert filters.is_valid_location(None) == False

    def test_devops_has_excluded_substring(self):
        assert filters.has_excluded_substring("Senior DevOps Engineer") == True

    def test_strategy_not_excluded(self):
        assert filters.has_excluded_substring("Strategy & Operations Manager") == False

    def test_filter_by_location_keeps_valid(self):
        jobs = [
            {'location': 'Austin, TX', 'title': 'PM'},
            {'location': 'New York, NY', 'title': 'PM'},
            {'location': 'Remote', 'title': 'PM'},
            {'location': 'Chicago, IL', 'title': 'PM'},
        ]
        result = filters.filter_by_location(jobs)
        # Austin (austin), New York (sf_ny), Remote (remote) pass; Chicago excluded
        assert len(result) == 3

    def test_filter_by_location_filters_empty_location(self):
        """Jobs without location are filtered out."""
        jobs = [
            {'location': '', 'title': 'PM'},
            {'location': None, 'title': 'PM'},
            {'location': 'Austin, TX', 'title': 'PM'},
        ]
        result = filters.filter_by_location(jobs)
        assert len(result) == 1
        assert result[0]['location'] == 'Austin, TX'

    def test_filter_by_title_exclusion_removes_bad_titles(self):
        jobs = [
            {'title': 'Strategy Manager', 'location': 'Austin'},
            {'title': 'DevOps Engineer', 'location': 'Austin'},
            {'title': 'Chief of Staff', 'location': 'Austin'},
        ]
        result = filters.filter_by_title_exclusion(jobs)
        assert len(result) == 2
        titles = [j['title'] for j in result]
        assert 'DevOps Engineer' not in titles


class TestMainSafeFetch:
    def test_safe_fetch_handles_exception(self):
        """Verify safe_fetch doesn't raise on error."""
        from src.main import safe_fetch
        from unittest.mock import MagicMock

        def failing_fn():
            raise ValueError("Test error")

        mock_db = MagicMock()
        result = safe_fetch('test', 'test_id', failing_fn, 'fake-run-id', mock_db)
        assert result == []
        # Verify error was logged
        mock_db.log_pipeline_error.assert_called_once()

    def test_safe_fetch_returns_results(self):
        """Verify safe_fetch returns function results."""
        from src.main import safe_fetch
        from unittest.mock import MagicMock

        def success_fn():
            return [{'title': 'Job 1'}, {'title': 'Job 2'}]

        mock_db = MagicMock()
        result = safe_fetch('test', 'test_id', success_fn, 'fake-run-id', mock_db)
        assert len(result) == 2
        mock_db.log_pipeline_error.assert_not_called()

    def test_safe_fetch_handles_none_result(self):
        """Verify safe_fetch handles None result."""
        from src.main import safe_fetch
        from unittest.mock import MagicMock

        def none_fn():
            return None

        mock_db = MagicMock()
        result = safe_fetch('test', 'test_id', none_fn, 'fake-run-id', mock_db)
        assert result == []

def test_deduplicate_greenhouse_alias_variants():
    """Greenhouse branded/custom URLs should collapse to one canonical job."""
    jobs = [
        {
            'apply_url': 'https://careersatdoordash.com/jobs/senior-manager-strategic-growth---strategy-operations/6702001/',
            'title': 'Senior Manager, Strategic Growth - Strategy & Operations',
            'source': 'builtin',
        },
        {
            'apply_url': 'https://job-boards.greenhouse.io/doordashusa/jobs/6702001?gh_jid=6702001',
            'title': 'Senior Manager, Strategic Growth - Strategy & Operations',
            'source': 'greenhouse_api',
        },
    ]
    result = deduplication.deduplicate_jobs(jobs)
    assert len(result) == 1
    assert result[0]['source'] == 'greenhouse_api'
    assert result[0]['canonical_url'] == 'https://boards.greenhouse.io/doordashusa/jobs/6702001'


def test_deduplicate_greenhouse_eu_alias_variants():
    """job-boards.eu.greenhouse.io should dedupe to boards.greenhouse.io canonical URL."""
    jobs = [
        {
            'apply_url': 'https://job-boards.eu.greenhouse.io/doordashusa/jobs/6702001?gh_jid=6702001',
            'title': 'Senior Manager, Strategic Growth - Strategy & Operations',
            'source': 'greenhouse_api',
        },
        {
            'apply_url': 'https://boards.greenhouse.io/doordashusa/jobs/6702001',
            'title': 'Senior Manager, Strategic Growth - Strategy & Operations',
            'source': 'builtin',
        },
    ]
    result = deduplication.deduplicate_jobs(jobs)
    assert len(result) == 1
    assert result[0]['source'] == 'greenhouse_api'
    assert result[0]['canonical_url'] == 'https://boards.greenhouse.io/doordashusa/jobs/6702001'


def test_deduplicate_ashby_case_variants():
    """Ashby URL path case differences should dedupe to a single canonical URL."""
    jobs = [
        {
            'apply_url': 'https://jobs.ashbyhq.com/EliseAI/6666B438-B752-4B08-A102-5989C551380A',
            'title': 'Chief of Staff to the CEO',
            'source': 'builtin',
        },
        {
            'apply_url': 'https://jobs.ashbyhq.com/eliseai/6666b438-b752-4b08-a102-5989c551380a?source=linkedin',
            'title': 'Chief of Staff to the CEO',
            'source': 'ashby_api',
        },
    ]
    result = deduplication.deduplicate_jobs(jobs)
    assert len(result) == 1
    assert result[0]['source'] == 'ashby_api'
    assert result[0]['canonical_url'] == 'https://jobs.ashbyhq.com/eliseai/6666b438-b752-4b08-a102-5989c551380a'
