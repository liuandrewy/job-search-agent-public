"""Unit tests for YC company discovery module."""

import pytest
from unittest.mock import Mock, patch, MagicMock

from src.discovery.yc_companies import (
    get_algolia_api_key,
    search_yc_companies,
    search_yc_companies_batch,
    filter_relevant_companies,
    remove_known_companies,
    discover_company_ats,
    probe_companies_parallel,
    discover_careers_url,
    scrape_careers_page_for_ats,
    should_run_yc_discovery,
    run_yc_discovery,
)


class TestAlgoliaApiKey:
    def test_get_algolia_api_key_decodes_correctly(self):
        key = get_algolia_api_key()
        assert len(key) >= 32


# ─── Single-query Algolia (backward compat) ─────────────────────────────────

class TestSearchYcCompanies:
    @patch('src.discovery.yc_companies.requests.post')
    def test_search_returns_companies(self, mock_post):
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            'hits': [
                {'name': 'TestCo', 'website': 'https://testco.com', 'isHiring': True},
                {'name': 'AnotherCo', 'website': 'https://another.com', 'isHiring': False}
            ]
        }
        mock_response.raise_for_status = Mock()
        mock_post.return_value = mock_response

        results = search_yc_companies(location_filter='Austin')
        assert len(results) == 2
        assert results[0]['name'] == 'TestCo'
        mock_post.assert_called_once()

    @patch('src.discovery.yc_companies.requests.post')
    def test_search_handles_empty_results(self, mock_post):
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = {'hits': []}
        mock_response.raise_for_status = Mock()
        mock_post.return_value = mock_response

        results = search_yc_companies()
        assert results == []

    @patch('src.discovery.yc_companies.requests.post')
    def test_search_handles_request_error(self, mock_post):
        import requests
        mock_post.side_effect = requests.RequestException("Connection failed")
        results = search_yc_companies()
        assert results == []


# ─── Batch Algolia search ────────────────────────────────────────────────────

class TestSearchYcCompaniesBatch:
    @patch('src.discovery.yc_companies.requests.post')
    def test_batch_deduplicates(self, mock_post):
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            'results': [
                {'hits': [{'name': 'Overlap', 'isHiring': True}, {'name': 'OnlyA', 'isHiring': True}]},
                {'hits': [{'name': 'Overlap', 'isHiring': True}, {'name': 'OnlyB', 'isHiring': False}]},
            ]
        }
        mock_response.raise_for_status = Mock()
        mock_post.return_value = mock_response

        companies = search_yc_companies_batch(
            location_queries=['Austin'], industry_queries=['SaaS']
        )
        assert len(companies) == 3
        names = [c['name'] for c in companies]
        assert names.count('Overlap') == 1

    @patch('src.discovery.yc_companies.requests.post')
    def test_batch_single_http_call(self, mock_post):
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = {'results': [{'hits': []}]}
        mock_response.raise_for_status = Mock()
        mock_post.return_value = mock_response

        search_yc_companies_batch(
            location_queries=['Austin', 'Texas', 'Remote'],
            industry_queries=['SaaS', 'AI', 'Fintech', 'Enterprise'],
        )
        # All 7 queries in a single POST
        assert mock_post.call_count == 1
        payload = mock_post.call_args[1]['json']
        assert len(payload['requests']) == 7

    @patch('src.discovery.yc_companies.requests.post')
    def test_batch_handles_error(self, mock_post):
        import requests
        mock_post.side_effect = requests.Timeout()
        result = search_yc_companies_batch()
        assert result == []

    @patch('src.discovery.yc_companies.requests.post')
    def test_batch_handles_empty(self, mock_post):
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = {'results': []}
        mock_response.raise_for_status = Mock()
        mock_post.return_value = mock_response

        result = search_yc_companies_batch()
        assert result == []


# ─── Filtering ───────────────────────────────────────────────────────────────

class TestFilterRelevantCompanies:
    def test_filters_by_location_austin(self):
        companies = [
            {'name': 'AustinCo', 'location': 'Austin, TX', 'isHiring': True},
            {'name': 'NYCo', 'location': 'New York', 'isHiring': True}
        ]
        filtered = filter_relevant_companies(companies)
        assert len(filtered) == 1
        assert filtered[0]['name'] == 'AustinCo'

    def test_filters_by_location_remote(self):
        companies = [
            {'name': 'RemoteCo', 'regions': ['Remote'], 'isHiring': True},
            {'name': 'OfficeCo', 'regions': ['San Francisco'], 'isHiring': True}
        ]
        filtered = filter_relevant_companies(companies)
        assert len(filtered) == 1
        assert filtered[0]['name'] == 'RemoteCo'

    def test_filters_by_industry_saas(self):
        companies = [
            {'name': 'SaaSCo', 'industries': ['B2B', 'SaaS'], 'location': 'SF', 'isHiring': True},
            {'name': 'HardwareCo', 'industries': ['Hardware'], 'location': 'SF', 'isHiring': True}
        ]
        filtered = filter_relevant_companies(companies)
        assert len(filtered) == 1
        assert filtered[0]['name'] == 'SaaSCo'

    def test_filters_by_industry_ai(self):
        companies = [
            {'name': 'AICo', 'subindustry': 'Artificial Intelligence', 'isHiring': True},
            {'name': 'FashionCo', 'subindustry': 'Fashion', 'isHiring': True}
        ]
        filtered = filter_relevant_companies(companies)
        assert len(filtered) == 1
        assert filtered[0]['name'] == 'AICo'

    def test_excludes_not_hiring(self):
        companies = [
            {'name': 'HiringCo', 'location': 'Austin', 'isHiring': True},
            {'name': 'NotHiringCo', 'location': 'Austin', 'isHiring': False}
        ]
        filtered = filter_relevant_companies(companies)
        assert len(filtered) == 1
        assert filtered[0]['name'] == 'HiringCo'

    def test_handles_empty_list(self):
        assert filter_relevant_companies([]) == []

    def test_handles_missing_fields(self):
        companies = [
            {'name': 'MinimalCo', 'isHiring': True},
            {'name': 'TexasCo', 'location': 'Texas', 'isHiring': True}
        ]
        filtered = filter_relevant_companies(companies)
        assert len(filtered) == 1
        assert filtered[0]['name'] == 'TexasCo'


# ─── Remove known companies ─────────────────────────────────────────────────

class TestRemoveKnownCompanies:
    def test_removes_by_name(self):
        companies = [
            {'name': 'Known Co'},
            {'name': 'New Co'},
        ]
        result = remove_known_companies(companies, {'known co'}, set())
        assert len(result) == 1
        assert result[0]['name'] == 'New Co'

    def test_removes_by_slug(self):
        companies = [
            {'name': 'Stripe'},  # slug 'stripe' is in existing tokens
            {'name': 'BrandNew'},
        ]
        result = remove_known_companies(companies, set(), {'stripe'})
        assert len(result) == 1
        assert result[0]['name'] == 'BrandNew'

    def test_keeps_all_unknown(self):
        companies = [{'name': 'A'}, {'name': 'B'}]
        result = remove_known_companies(companies, set(), set())
        assert len(result) == 2

    def test_empty_input(self):
        result = remove_known_companies([], {'test'}, {'test'})
        assert result == []


# ─── ATS probing (v2: uses ats_prober instead of careers crawling) ───────────

class TestDiscoverCompanyAts:
    @patch('src.discovery.yc_companies.probe_company')
    def test_finds_greenhouse(self, mock_probe):
        mock_probe.return_value = {
            'provider': 'greenhouse', 'token': 'testco',
            'board_name': 'TestCo', 'job_count': 10,
        }
        company = {'name': 'TestCo'}
        result = discover_company_ats(company)

        assert result is not None
        assert result['ats_provider'] == 'greenhouse'
        assert result['ats_token'] == 'testco'
        assert result['name'] == 'TestCo'
        assert result['source'] == 'yc_discovered'

    @patch('src.discovery.yc_companies.probe_company')
    def test_returns_none_when_no_ats(self, mock_probe):
        mock_probe.return_value = None
        result = discover_company_ats({'name': 'NoBoardCo'})
        assert result is None

    def test_returns_none_without_name(self):
        result = discover_company_ats({})
        assert result is None

    @patch('src.discovery.yc_companies.generate_slugs')
    def test_returns_none_without_slugs(self, mock_slugs):
        mock_slugs.return_value = []
        result = discover_company_ats({'name': '---'})
        assert result is None

    @patch('src.discovery.yc_companies.probe_company')
    def test_uses_board_name(self, mock_probe):
        mock_probe.return_value = {
            'provider': 'lever', 'token': 'tripactions',
            'board_name': 'Navan (formerly TripActions)', 'job_count': 5,
        }
        result = discover_company_ats({'name': 'Navan'})
        assert result['name'] == 'Navan (formerly TripActions)'


# ─── Parallel probing ────────────────────────────────────────────────────────

class TestProbeCompaniesParallel:
    @patch('src.discovery.yc_companies.discover_company_ats')
    def test_parallel_probing(self, mock_discover):
        mock_discover.side_effect = [
            {'name': 'A', 'ats_provider': 'greenhouse', 'ats_token': 'a'},
            None,
            {'name': 'C', 'ats_provider': 'lever', 'ats_token': 'c'},
        ]
        companies = [{'name': 'A'}, {'name': 'B'}, {'name': 'C'}]
        result = probe_companies_parallel(companies, max_workers=2)
        assert len(result) == 2
        names = {r['name'] for r in result}
        assert names == {'A', 'C'}

    def test_empty_input(self):
        assert probe_companies_parallel([]) == []

    @patch('src.discovery.yc_companies.discover_company_ats')
    def test_handles_exceptions(self, mock_discover):
        mock_discover.side_effect = RuntimeError("boom")
        result = probe_companies_parallel([{'name': 'Bad'}])
        assert result == []


# ─── Legacy careers page discovery (backward compat) ────────────────────────

class TestDiscoverCareersUrl:
    @patch('src.discovery.yc_companies.requests.head')
    def test_finds_careers_page(self, mock_head):
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.url = 'https://example.com/careers'
        mock_head.return_value = mock_response
        result = discover_careers_url('https://example.com')
        assert result == 'https://example.com/careers'

    @patch('src.discovery.yc_companies.requests.head')
    def test_finds_ats_redirect(self, mock_head):
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.url = 'https://boards.greenhouse.io/example/jobs'
        mock_head.return_value = mock_response
        result = discover_careers_url('https://example.com')
        assert result == 'https://boards.greenhouse.io/example/jobs'

    @patch('src.discovery.yc_companies.requests.head')
    def test_handles_no_careers_page(self, mock_head):
        mock_response = Mock()
        mock_response.status_code = 404
        mock_head.return_value = mock_response
        result = discover_careers_url('https://example.com')
        assert result is None

    def test_handles_empty_website(self):
        assert discover_careers_url('') is None
        assert discover_careers_url(None) is None


class TestScrapeCareersPageForAts:
    @patch('src.discovery.yc_companies.requests.get')
    def test_finds_greenhouse_link(self, mock_get):
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.text = '<html><body><a href="https://boards.greenhouse.io/testcompany/jobs">View Jobs</a></body></html>'
        mock_response.raise_for_status = Mock()
        mock_get.return_value = mock_response

        result = scrape_careers_page_for_ats('https://example.com/careers')
        assert result is not None
        assert result['provider'] == 'greenhouse'
        assert result['token'] == 'testcompany'

    @patch('src.discovery.yc_companies.requests.get')
    def test_finds_lever_link(self, mock_get):
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.text = '<html><body><a href="https://jobs.lever.co/mycompany">Careers</a></body></html>'
        mock_response.raise_for_status = Mock()
        mock_get.return_value = mock_response

        result = scrape_careers_page_for_ats('https://example.com/careers')
        assert result is not None
        assert result['provider'] == 'lever'

    @patch('src.discovery.yc_companies.requests.get')
    def test_finds_ashby_link(self, mock_get):
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.text = '<html><body><a href="https://jobs.ashbyhq.com/coolstartup">Open Roles</a></body></html>'
        mock_response.raise_for_status = Mock()
        mock_get.return_value = mock_response

        result = scrape_careers_page_for_ats('https://example.com/careers')
        assert result is not None
        assert result['provider'] == 'ashby'

    @patch('src.discovery.yc_companies.requests.get')
    def test_finds_ats_in_iframe(self, mock_get):
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.text = '<html><body><iframe src="https://boards.greenhouse.io/embed/iframeco"></iframe></body></html>'
        mock_response.raise_for_status = Mock()
        mock_get.return_value = mock_response

        result = scrape_careers_page_for_ats('https://example.com/careers')
        assert result is not None
        assert result['provider'] == 'greenhouse'

    @patch('src.discovery.yc_companies.requests.get')
    def test_returns_none_when_no_ats(self, mock_get):
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.text = '<html><body><a href="/about">About Us</a></body></html>'
        mock_response.raise_for_status = Mock()
        mock_get.return_value = mock_response

        result = scrape_careers_page_for_ats('https://example.com/careers')
        assert result is None

    def test_handles_empty_url(self):
        assert scrape_careers_page_for_ats('') is None
        assert scrape_careers_page_for_ats(None) is None


# ─── Should run ──────────────────────────────────────────────────────────────

class TestShouldRunYcDiscovery:
    @patch('src.discovery.yc_companies.YC_DISCOVERY_ENABLED', False)
    def test_returns_false_when_disabled(self):
        result = should_run_yc_discovery(Mock())
        assert result is False

    @patch('src.discovery.yc_companies.YC_DISCOVERY_ENABLED', True)
    def test_returns_true_when_enabled(self):
        result = should_run_yc_discovery(Mock())
        assert result is True


# ─── run_yc_discovery integration ────────────────────────────────────────────

class TestRunYcDiscovery:
    @patch('src.discovery.yc_companies.should_run_yc_discovery')
    def test_skips_when_disabled(self, mock_should_run):
        mock_should_run.return_value = False
        stats = run_yc_discovery('test-run-id')
        assert stats['yc_skipped'] is True
        assert stats['yc_companies_new'] == 0

    @patch('src.discovery.yc_companies.upsert_yc_company')
    @patch('src.discovery.yc_companies.probe_companies_parallel')
    @patch('src.discovery.yc_companies.remove_known_companies')
    @patch('src.discovery.yc_companies.filter_relevant_companies')
    @patch('src.discovery.yc_companies.search_yc_companies_batch')
    @patch('src.discovery.yc_companies.should_run_yc_discovery')
    def test_full_v2_flow(
        self, mock_should_run, mock_batch, mock_filter,
        mock_remove, mock_probe, mock_upsert,
    ):
        mock_should_run.return_value = True
        mock_batch.return_value = [
            {'name': 'TestCo', 'isHiring': True},
            {'name': 'Known', 'isHiring': True},
        ]
        mock_filter.return_value = [
            {'name': 'TestCo', 'isHiring': True},
            {'name': 'Known', 'isHiring': True},
        ]
        mock_remove.return_value = [{'name': 'TestCo', 'isHiring': True}]
        mock_probe.return_value = [{
            'name': 'TestCo', 'ats_provider': 'greenhouse',
            'ats_token': 'testco', 'is_active': True,
        }]
        mock_upsert.return_value = {'id': 'new-id'}

        mock_db = MagicMock()
        mock_db.get_active_companies.return_value = [
            {'name': 'Known', 'ats_provider': 'lever', 'ats_token': 'known'},
        ]

        stats = run_yc_discovery('test-run-id', db=mock_db)

        assert stats['yc_companies_searched'] == 2
        assert stats['yc_companies_relevant'] == 2
        assert stats['yc_companies_checked'] == 1  # 1 unknown after remove
        assert stats['yc_companies_with_ats'] == 1
        assert stats['yc_companies_new'] == 1
        mock_upsert.assert_called_once()

    @patch('src.discovery.yc_companies.search_yc_companies_batch')
    @patch('src.discovery.yc_companies.should_run_yc_discovery')
    def test_handles_empty_algolia(self, mock_should_run, mock_batch):
        mock_should_run.return_value = True
        mock_batch.return_value = []

        stats = run_yc_discovery('test-run-id')
        assert stats['yc_companies_searched'] == 0
        assert stats['yc_companies_new'] == 0

    @patch('src.discovery.yc_companies.search_yc_companies_batch')
    @patch('src.discovery.yc_companies.should_run_yc_discovery')
    def test_handles_algolia_crash(self, mock_should_run, mock_batch):
        mock_should_run.return_value = True
        mock_batch.side_effect = RuntimeError("Algolia exploded")

        mock_db = MagicMock()
        stats = run_yc_discovery('test-run-id', db=mock_db)

        # Should not crash, should log error
        assert stats['yc_companies_new'] == 0
        mock_db.log_pipeline_error.assert_called_once()

    @patch('src.discovery.yc_companies.filter_relevant_companies')
    @patch('src.discovery.yc_companies.search_yc_companies_batch')
    @patch('src.discovery.yc_companies.should_run_yc_discovery')
    def test_skips_probing_when_all_known(self, mock_should_run, mock_batch, mock_filter):
        mock_should_run.return_value = True
        mock_batch.return_value = [{'name': 'Known', 'isHiring': True}]
        mock_filter.return_value = [{'name': 'Known', 'isHiring': True}]

        mock_db = MagicMock()
        mock_db.get_active_companies.return_value = [
            {'name': 'Known', 'ats_provider': 'greenhouse', 'ats_token': 'known'},
        ]

        stats = run_yc_discovery('test-run-id', db=mock_db)

        assert stats['yc_companies_checked'] == 0
        assert stats['yc_companies_new'] == 0

    @patch('src.discovery.yc_companies.upsert_yc_company')
    @patch('src.discovery.yc_companies.probe_companies_parallel')
    @patch('src.discovery.yc_companies.remove_known_companies')
    @patch('src.discovery.yc_companies.filter_relevant_companies')
    @patch('src.discovery.yc_companies.search_yc_companies_batch')
    @patch('src.discovery.yc_companies.should_run_yc_discovery')
    def test_dedupes_discovered_against_existing(
        self, mock_should_run, mock_batch, mock_filter,
        mock_remove, mock_probe, mock_upsert,
    ):
        """If probing finds a token we already have under a different name, skip it."""
        mock_should_run.return_value = True
        mock_batch.return_value = [{'name': 'NewName'}]
        mock_filter.return_value = [{'name': 'NewName'}]
        mock_remove.return_value = [{'name': 'NewName'}]
        mock_probe.return_value = [{
            'name': 'NewName', 'ats_provider': 'greenhouse',
            'ats_token': 'already-tracked',
        }]

        mock_db = MagicMock()
        mock_db.get_active_companies.return_value = [
            {'name': 'OldName', 'ats_provider': 'greenhouse', 'ats_token': 'already-tracked'},
        ]

        stats = run_yc_discovery('test-run-id', db=mock_db)

        assert stats['yc_companies_with_ats'] == 1
        assert stats['yc_companies_new'] == 0  # Skipped because token already exists
        mock_upsert.assert_not_called()
