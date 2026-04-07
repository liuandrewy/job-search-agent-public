"""Unit tests for URL-based enrichment functions (Greenhouse, Lever)
and the enrichment pipeline's URL-based routing logic."""
import pytest
from unittest.mock import patch, MagicMock
from src.discovery.greenhouse import enrich_greenhouse_descriptions
from src.discovery.lever import enrich_lever_descriptions
from src.utils.token_extractor import extract_token


# --- Greenhouse enrichment tests ---

class TestEnrichGreenhouseDescriptions:
    def test_empty_list_returns_zero(self):
        assert enrich_greenhouse_descriptions([]) == 0

    @patch('src.discovery.greenhouse.requests.get')
    def test_enriches_job_with_valid_url(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {'content': '<p>Full description</p>'}
        mock_get.return_value = mock_resp

        jobs = [{
            'canonical_url': 'https://boards.greenhouse.io/stripe/jobs/12345',
            '_ats_token': 'stripe',
            'apply_url': '',
        }]
        result = enrich_greenhouse_descriptions(jobs)
        assert result == 1
        assert jobs[0]['description_html'] == '<p>Full description</p>'
        assert 'Full description' in jobs[0]['description_snippet']

    @patch('src.discovery.greenhouse.requests.get')
    def test_skips_job_without_numeric_id(self, mock_get):
        jobs = [{
            'canonical_url': 'https://boards.greenhouse.io/stripe',
            '_ats_token': 'stripe',
            'apply_url': '',
        }]
        result = enrich_greenhouse_descriptions(jobs)
        assert result == 0
        mock_get.assert_not_called()

    @patch('src.discovery.greenhouse.requests.get')
    def test_handles_404_gracefully(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 404
        mock_get.return_value = mock_resp

        jobs = [{
            'canonical_url': 'https://boards.greenhouse.io/acme/jobs/99999',
            '_ats_token': 'acme',
            'apply_url': '',
        }]
        result = enrich_greenhouse_descriptions(jobs)
        assert result == 0
        assert 'description_html' not in jobs[0]

    @patch('src.discovery.greenhouse.requests.get')
    def test_handles_api_exception(self, mock_get):
        mock_get.side_effect = Exception("connection error")

        jobs = [{
            'canonical_url': 'https://boards.greenhouse.io/acme/jobs/12345',
            '_ats_token': 'acme',
            'apply_url': '',
        }]
        result = enrich_greenhouse_descriptions(jobs)
        assert result == 0

    @patch('src.discovery.greenhouse.requests.get')
    def test_uses_apply_url_when_canonical_missing(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {'content': '<p>Description</p>'}
        mock_get.return_value = mock_resp

        jobs = [{
            'canonical_url': None,
            'apply_url': 'https://boards.greenhouse.io/company/jobs/67890',
            '_ats_token': 'company',
        }]
        result = enrich_greenhouse_descriptions(jobs)
        assert result == 1

    @patch('src.discovery.greenhouse.requests.get')
    def test_falls_back_to_source_identifier(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {'content': '<p>Desc</p>'}
        mock_get.return_value = mock_resp

        jobs = [{
            'canonical_url': 'https://boards.greenhouse.io/myco/jobs/111',
            'source_identifier': 'myco',
            'apply_url': '',
        }]
        result = enrich_greenhouse_descriptions(jobs)
        assert result == 1

    @patch('src.discovery.greenhouse.requests.get')
    def test_skips_empty_content(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {'content': ''}
        mock_get.return_value = mock_resp

        jobs = [{
            'canonical_url': 'https://boards.greenhouse.io/acme/jobs/123',
            '_ats_token': 'acme',
            'apply_url': '',
        }]
        result = enrich_greenhouse_descriptions(jobs)
        assert result == 0

    @patch('src.discovery.greenhouse.requests.get')
    def test_enriches_doordash_custom_domain_url(self, mock_get):
        """Should extract job ID from DoorDash-style URL with slug before numeric ID."""
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {'content': '<p>DoorDash job description</p>'}
        mock_get.return_value = mock_resp

        jobs = [{
            'canonical_url': 'https://careersatdoordash.com/jobs/senior-associate-strategy/7613763/',
            '_ats_token': 'doordashusa',
            'apply_url': '',
        }]
        result = enrich_greenhouse_descriptions(jobs)
        assert result == 1
        assert jobs[0]['description_html'] == '<p>DoorDash job description</p>'
        # Verify the API was called with the correct job ID
        mock_get.assert_called_once()
        call_url = mock_get.call_args[0][0]
        assert '7613763' in call_url
        assert 'doordashusa' in call_url

    @patch('src.discovery.greenhouse.requests.get')
    def test_fallback_regex_extracts_trailing_job_id(self, mock_get):
        """Fallback regex should find numeric ID at end of URL path."""
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {'content': '<p>Description</p>'}
        mock_get.return_value = mock_resp

        jobs = [{
            'canonical_url': 'https://example.com/jobs/some-slug/9999999/',
            '_ats_token': 'sometoken',
            'apply_url': '',
        }]
        result = enrich_greenhouse_descriptions(jobs)
        assert result == 1
        call_url = mock_get.call_args[0][0]
        assert '9999999' in call_url

    @patch('src.discovery.greenhouse.requests.get')
    def test_fallback_regex_skips_short_numbers(self, mock_get):
        """Fallback regex requires at least 5 digits to avoid false matches."""
        jobs = [{
            'canonical_url': 'https://example.com/jobs/some-slug/123/',
            '_ats_token': 'sometoken',
            'apply_url': '',
        }]
        result = enrich_greenhouse_descriptions(jobs)
        assert result == 0
        mock_get.assert_not_called()


# --- Lever enrichment tests ---

class TestEnrichLeverDescriptions:
    def test_empty_list_returns_zero(self):
        assert enrich_lever_descriptions([]) == 0

    @patch('src.discovery.lever.requests.get')
    def test_enriches_job_with_valid_url(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            'description': '<p>Lever description</p>',
            'descriptionPlain': 'Lever description',
        }
        mock_get.return_value = mock_resp

        jobs = [{
            'canonical_url': 'https://jobs.lever.co/sprinterhealth/abc-123-def',
            '_ats_token': 'sprinterhealth',
            'apply_url': '',
        }]
        result = enrich_lever_descriptions(jobs)
        assert result == 1
        assert jobs[0]['description_html'] == '<p>Lever description</p>'

    @patch('src.discovery.lever.requests.get')
    def test_handles_404_gracefully(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 404
        mock_get.return_value = mock_resp

        jobs = [{
            'canonical_url': 'https://jobs.lever.co/acme/xyz-999',
            '_ats_token': 'acme',
            'apply_url': '',
        }]
        result = enrich_lever_descriptions(jobs)
        assert result == 0

    @patch('src.discovery.lever.requests.get')
    def test_skips_job_without_token(self, mock_get):
        jobs = [{
            'canonical_url': 'https://jobs.lever.co/company/abc-123',
            '_ats_token': '',
            'source_identifier': '',
            'apply_url': '',
        }]
        result = enrich_lever_descriptions(jobs)
        assert result == 0
        mock_get.assert_not_called()

    @patch('src.discovery.lever.requests.get')
    def test_skips_url_with_only_token(self, mock_get):
        """If last path segment equals the token, there's no job ID."""
        jobs = [{
            'canonical_url': 'https://jobs.lever.co/company',
            '_ats_token': 'company',
            'apply_url': '',
        }]
        result = enrich_lever_descriptions(jobs)
        assert result == 0
        mock_get.assert_not_called()

    @patch('src.discovery.lever.requests.get')
    def test_handles_api_exception(self, mock_get):
        mock_get.side_effect = Exception("timeout")

        jobs = [{
            'canonical_url': 'https://jobs.lever.co/acme/abc-123',
            '_ats_token': 'acme',
            'apply_url': '',
        }]
        result = enrich_lever_descriptions(jobs)
        assert result == 0

    @patch('src.discovery.lever.requests.get')
    def test_prefers_html_over_plain(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            'description': '<b>HTML</b>',
            'descriptionPlain': 'Plain text',
        }
        mock_get.return_value = mock_resp

        jobs = [{
            'canonical_url': 'https://jobs.lever.co/company/job-id',
            '_ats_token': 'company',
            'apply_url': '',
        }]
        result = enrich_lever_descriptions(jobs)
        assert result == 1
        assert jobs[0]['description_html'] == '<b>HTML</b>'


# --- URL-based routing tests ---

class TestURLBasedRouting:
    """Test that extract_token correctly routes jobs from any source to the right ATS."""

    def test_greenhouse_url_from_discovery_sprint(self):
        url = 'https://boards.greenhouse.io/stripe/jobs/12345'
        info = extract_token(url)
        assert info is not None
        assert info['provider'] == 'greenhouse'
        assert info['token'] == 'stripe'

    def test_lever_url_from_chiefofstaff_source(self):
        url = 'https://jobs.lever.co/sprinterhealth/abc-def-123'
        info = extract_token(url)
        assert info is not None
        assert info['provider'] == 'lever'
        assert info['token'] == 'sprinterhealth'

    def test_ashby_url_from_wellfound_source(self):
        url = 'https://jobs.ashbyhq.com/watershed/abc-123'
        info = extract_token(url)
        assert info is not None
        assert info['provider'] == 'ashby'
        assert info['token'] == 'watershed'

    def test_workday_url_not_enrichable(self):
        """Workday jobs can't be enriched standalone (need raw_payload)."""
        url = 'https://dell.wd1.myworkdayjobs.com/External/job/Round-Rock/VP_R123'
        info = extract_token(url)
        assert info is not None
        assert info['provider'] == 'workday'
        # Workday jobs should be routed but won't have an enricher — they're unroutable

    def test_unknown_url_returns_none(self):
        url = 'https://careers.google.com/jobs/12345'
        info = extract_token(url)
        assert info is None

    def test_builtin_url_returns_none(self):
        url = 'https://builtin.com/job/company/title/12345'
        info = extract_token(url)
        assert info is None

    def test_empty_url_returns_none(self):
        assert extract_token('') is None
        assert extract_token(None) is None

    def test_job_boards_greenhouse_variant(self):
        url = 'https://job-boards.greenhouse.io/cloudflare/jobs/67890'
        info = extract_token(url)
        assert info is not None
        assert info['provider'] == 'greenhouse'
        assert info['token'] == 'cloudflare'


class TestEnrichmentPipelineRouting:
    """Test the routing logic that would be used in run_enrichment_pipeline."""

    def _route_jobs(self, unenriched):
        """Simulate the routing logic from run_enrichment_pipeline."""
        for job in unenriched:
            url = job.get('canonical_url') or job.get('apply_url') or ''
            token_info = extract_token(url)
            if token_info:
                job['_ats_provider'] = token_info['provider']
                job['_ats_token'] = token_info['token']
            else:
                job['_ats_provider'] = job.get('source', 'unknown')
                job['_ats_token'] = ''

        greenhouse_jobs = [j for j in unenriched if j.get('_ats_provider') == 'greenhouse']
        lever_jobs = [j for j in unenriched if j.get('_ats_provider') == 'lever']
        ashby_jobs = [j for j in unenriched if j.get('_ats_provider') == 'ashby']
        builtin_jobs = [j for j in unenriched if j.get('source') == 'builtin']
        return greenhouse_jobs, lever_jobs, ashby_jobs, builtin_jobs

    def test_discovery_sprint_greenhouse_job_routed_correctly(self):
        """Jobs from discovery_sprint with Greenhouse URLs should be routed to Greenhouse."""
        jobs = [{
            'id': 'j1', 'source': 'discovery_sprint',
            'canonical_url': 'https://boards.greenhouse.io/stripe/jobs/12345',
            'apply_url': 'https://boards.greenhouse.io/stripe/jobs/12345',
        }]
        gh, lv, ash, bi = self._route_jobs(jobs)
        assert len(gh) == 1
        assert gh[0]['_ats_token'] == 'stripe'

    def test_chiefofstaff_lever_job_routed_correctly(self):
        """Jobs from chiefofstaff_network with Lever URLs should be routed to Lever."""
        jobs = [{
            'id': 'j2', 'source': 'chiefofstaff_network',
            'canonical_url': 'https://jobs.lever.co/company/abc-123',
            'apply_url': 'https://jobs.lever.co/company/abc-123',
        }]
        gh, lv, ash, bi = self._route_jobs(jobs)
        assert len(lv) == 1
        assert lv[0]['_ats_token'] == 'company'

    def test_wellfound_ashby_job_routed_correctly(self):
        """Jobs from wellfound with Ashby URLs should be routed to Ashby."""
        jobs = [{
            'id': 'j3', 'source': 'wellfound',
            'canonical_url': 'https://jobs.ashbyhq.com/watershed/uuid-abc',
            'apply_url': 'https://jobs.ashbyhq.com/watershed/uuid-abc',
        }]
        gh, lv, ash, bi = self._route_jobs(jobs)
        assert len(ash) == 1
        assert ash[0]['_ats_token'] == 'watershed'

    def test_builtin_jobs_routed_by_source(self):
        """BuiltIn jobs don't have ATS URLs but should be routed by source label."""
        jobs = [{
            'id': 'j4', 'source': 'builtin',
            'canonical_url': 'https://builtin.com/job/xyz',
            'apply_url': 'https://builtin.com/job/xyz',
        }]
        gh, lv, ash, bi = self._route_jobs(jobs)
        assert len(bi) == 1
        assert len(gh) == 0

    def test_mixed_sources_routed_correctly(self):
        """A batch of jobs from different sources all get routed properly."""
        jobs = [
            {'id': 'j1', 'source': 'discovery_sprint',
             'canonical_url': 'https://boards.greenhouse.io/stripe/jobs/111',
             'apply_url': ''},
            {'id': 'j2', 'source': 'chiefofstaff_network',
             'canonical_url': 'https://jobs.lever.co/acme/uuid',
             'apply_url': ''},
            {'id': 'j3', 'source': 'wellfound',
             'canonical_url': 'https://jobs.ashbyhq.com/notion/uuid',
             'apply_url': ''},
            {'id': 'j4', 'source': 'builtin',
             'canonical_url': 'https://builtin.com/job/x',
             'apply_url': ''},
            {'id': 'j5', 'source': 'discovery_sprint',
             'canonical_url': 'https://careers.google.com/jobs/999',
             'apply_url': ''},
        ]
        gh, lv, ash, bi = self._route_jobs(jobs)
        assert len(gh) == 1
        assert len(lv) == 1
        assert len(ash) == 1
        assert len(bi) == 1
        # j5 is unroutable (Google custom ATS)
        unrouted = [j for j in jobs
                    if j.get('_ats_provider') not in ('greenhouse', 'lever', 'ashby')
                    and j.get('source') != 'builtin']
        assert len(unrouted) == 1
        assert unrouted[0]['id'] == 'j5'

    def test_doordash_custom_domain_routes_to_greenhouse(self):
        """DoorDash jobs with custom domain should route to Greenhouse."""
        jobs = [{
            'id': 'dd1', 'source': 'discovery_sprint',
            'canonical_url': 'https://careersatdoordash.com/jobs/senior-associate-strategy/7613763/',
            'apply_url': 'https://careersatdoordash.com/jobs/senior-associate-strategy/7613763/',
        }]
        gh, lv, ash, bi = self._route_jobs(jobs)
        assert len(gh) == 1
        assert gh[0]['_ats_token'] == 'doordashusa'
        assert gh[0]['_ats_provider'] == 'greenhouse'

    def test_ashby_api_source_still_works(self):
        """Jobs with source=ashby_api should still route correctly via URL."""
        jobs = [{
            'id': 'j6', 'source': 'ashby_api',
            'canonical_url': 'https://jobs.ashbyhq.com/factory/uuid-xyz',
            'apply_url': 'https://jobs.ashbyhq.com/factory/uuid-xyz',
        }]
        gh, lv, ash, bi = self._route_jobs(jobs)
        assert len(ash) == 1
        assert ash[0]['_ats_token'] == 'factory'
