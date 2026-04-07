"""Unit tests for Wellfound discovery module."""

import json
import pytest
from unittest.mock import Mock, patch, MagicMock

from src.discovery.wellfound import (
    _extract_from_next_data,
    _extract_from_html,
    _parse_apollo_state,
    _transform_job_listing,
    _transform_apollo_job,
    _transform_jsonld_job,
    _strip_html,
    _get_nested,
    _fetch_search_page,
    run_wellfound_discovery,
    WellfoundBlockedError,
    SEARCH_PATHS,
)


# --- Sample data fixtures ---

SAMPLE_APOLLO_STATE = {
    "JobListing:1001": {
        "__typename": "JobListing",
        "id": "1001",
        "title": "Strategy & Operations Manager",
        "slug": "strategy-ops-manager",
        "description": "<p>Lead strategy initiatives at a fast-growing startup.</p>",
        "locationNames": ["Austin, TX"],
        "remote": False,
        "liveStartAt": "2026-01-15T00:00:00Z",
        "compensation": {
            "min": 120000,
            "max": 160000,
            "formattedString": "$120K - $160K"
        },
        "equity": {
            "formattedString": "0.05% - 0.15%"
        },
        "startup": {"__ref": "Startup:5001"}
    },
    "Startup:5001": {
        "__typename": "Startup",
        "id": "5001",
        "name": "RocketOps",
        "slug": "rocketops",
        "companySize": "SIZE_11_50",
        "stage": "Series A"
    },
    "JobListing:1002": {
        "__typename": "JobListing",
        "id": "1002",
        "title": "Chief of Staff",
        "slug": "chief-of-staff",
        "description": "Work directly with the CEO.",
        "locationNames": ["Remote"],
        "remote": True,
        "liveStartAt": "2026-01-20T00:00:00Z",
        "compensation": "$100K - $140K",
        "equity": "0.1% - 0.25%",
        "startup": {"__ref": "Startup:5002"}
    },
    "Startup:5002": {
        "__typename": "Startup",
        "id": "5002",
        "name": "FounderHQ",
        "slug": "founderhq",
        "companySize": "SIZE_1_10",
        "stage": "Seed"
    }
}


def _build_next_data_html(page_props: dict) -> str:
    """Build a minimal HTML page with __NEXT_DATA__ script tag."""
    data = {
        "props": {
            "pageProps": page_props
        }
    }
    return f'<html><body><script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script></body></html>'


class TestExtractFromNextData:
    def test_extracts_jobs_from_apollo_state(self):
        """Test parsing Apollo state with job listings and companies."""
        html = _build_next_data_html({"apolloState": {"data": SAMPLE_APOLLO_STATE}})
        jobs = _extract_from_next_data(html)

        assert jobs is not None
        assert len(jobs) == 2

        # Find the Strategy & Ops job
        strat_job = next(j for j in jobs if 'Strategy' in j['title'])
        assert strat_job['title'] == 'Strategy & Operations Manager'
        assert strat_job['company_name'] == 'RocketOps'
        assert strat_job['source'] == 'wellfound'
        assert strat_job['salary_min'] == 120000
        assert strat_job['salary_max'] == 160000
        assert strat_job['salary_text'] == '$120K - $160K'
        assert 'rocketops' in strat_job['apply_url']
        assert strat_job['raw_payload']['_wellfound_equity'] == '0.05% - 0.15%'
        assert strat_job['raw_payload']['_wellfound_company_stage'] == 'Series A'

    def test_extracts_remote_jobs(self):
        """Test remote flag is correctly set."""
        html = _build_next_data_html({"apolloState": {"data": SAMPLE_APOLLO_STATE}})
        jobs = _extract_from_next_data(html)

        cos_job = next(j for j in jobs if 'Chief of Staff' in j['title'])
        assert cos_job['is_remote'] is True
        assert cos_job['company_name'] == 'FounderHQ'

    def test_handles_string_compensation(self):
        """Test handling when compensation is a plain string."""
        html = _build_next_data_html({"apolloState": {"data": SAMPLE_APOLLO_STATE}})
        jobs = _extract_from_next_data(html)

        cos_job = next(j for j in jobs if 'Chief of Staff' in j['title'])
        assert cos_job['salary_text'] == '$100K - $140K'
        assert cos_job['salary_min'] is None  # String comp doesn't parse min/max

    def test_extracts_from_direct_job_listings(self):
        """Test extraction from pageProps.jobListings (non-Apollo format)."""
        page_props = {
            "jobListings": [
                {
                    "title": "BizOps Lead",
                    "slug": "bizops-lead",
                    "startup": {"name": "StartupX", "slug": "startupx", "companySize": "SIZE_51_200"},
                    "locationNames": ["Austin, TX"],
                    "remote": False,
                    "description": "Run business operations."
                }
            ]
        }
        html = _build_next_data_html(page_props)
        jobs = _extract_from_next_data(html)

        assert jobs is not None
        assert len(jobs) == 1
        assert jobs[0]['title'] == 'BizOps Lead'
        assert jobs[0]['company_name'] == 'StartupX'

    def test_extracts_from_seo_landing_page(self):
        """Test extraction from seoLandingPage.jobListings path."""
        page_props = {
            "seoLandingPage": {
                "jobListings": [
                    {
                        "title": "Operations Manager",
                        "slug": "ops-mgr",
                        "startup": {"name": "DataCorp", "slug": "datacorp"},
                        "locationNames": ["Remote"],
                        "remote": True,
                    }
                ]
            }
        }
        html = _build_next_data_html(page_props)
        jobs = _extract_from_next_data(html)

        assert jobs is not None
        assert len(jobs) == 1
        assert jobs[0]['title'] == 'Operations Manager'
        assert jobs[0]['is_remote'] is True

    def test_returns_none_when_no_next_data(self):
        """Test graceful handling when __NEXT_DATA__ is missing."""
        html = '<html><body><p>No data here</p></body></html>'
        result = _extract_from_next_data(html)
        assert result is None

    def test_returns_none_on_invalid_json(self):
        """Test graceful handling of malformed JSON."""
        html = '<html><body><script id="__NEXT_DATA__">not valid json{{{</script></body></html>'
        result = _extract_from_next_data(html)
        assert result is None

    def test_returns_none_when_no_job_data(self):
        """Test when __NEXT_DATA__ exists but has no job data."""
        html = _build_next_data_html({"someOtherData": True})
        result = _extract_from_next_data(html)
        assert result is None


class TestParseApolloState:
    def test_parses_job_listings_and_companies(self):
        """Test full Apollo state parsing with cross-references."""
        jobs = _parse_apollo_state(SAMPLE_APOLLO_STATE)
        assert len(jobs) == 2

        titles = {j['title'] for j in jobs}
        assert 'Strategy & Operations Manager' in titles
        assert 'Chief of Staff' in titles

    def test_handles_empty_state(self):
        """Test empty Apollo state returns empty list."""
        jobs = _parse_apollo_state({})
        assert jobs == []

    def test_handles_jobs_without_company_ref(self):
        """Test jobs where company reference is missing."""
        state = {
            "JobListing:999": {
                "__typename": "JobListing",
                "id": "999",
                "title": "Ops Analyst",
                "slug": "ops-analyst",
                "locationNames": "Austin, TX",
                "remote": False,
            }
        }
        jobs = _parse_apollo_state(state)
        assert len(jobs) == 1
        assert jobs[0]['title'] == 'Ops Analyst'
        assert jobs[0]['company_name'] == ''

    def test_ignores_non_job_entries(self):
        """Test that non-job Apollo entries are skipped."""
        state = {
            "User:123": {"__typename": "User", "name": "John"},
            "JobListing:1": {"__typename": "JobListing", "id": "1", "title": "Test Job", "slug": "test"},
            "SomeConfig:1": {"__typename": "SomeConfig", "value": True},
        }
        jobs = _parse_apollo_state(state)
        assert len(jobs) == 1

    def test_handles_inline_company(self):
        """Test jobs with inline company data (not a reference)."""
        state = {
            "JobListing:1": {
                "__typename": "JobListing",
                "id": "1",
                "title": "Founding Ops",
                "slug": "founding-ops",
                "startup": {"name": "InlineCo", "slug": "inlineco", "companySize": "SIZE_1_10"},
                "locationNames": ["Austin, TX"],
                "remote": False,
            }
        }
        jobs = _parse_apollo_state(state)
        assert len(jobs) == 1
        assert jobs[0]['company_name'] == 'InlineCo'
        assert 'inlineco' in jobs[0]['apply_url']


class TestTransformJobListing:
    def test_transforms_basic_listing(self):
        """Test basic job listing transformation."""
        listing = {
            "title": "Strategy Manager",
            "slug": "strat-mgr-123",
            "startup": {"name": "AcmeCo", "slug": "acmeco", "stage": "Series B"},
            "locationNames": ["Austin, TX"],
            "remote": False,
            "description": "Exciting role in strategy.",
            "compensation": {"min": 100000, "max": 150000, "formattedString": "$100K - $150K"},
            "equity": {"formattedString": "0.01% - 0.05%"},
            "liveStartAt": "2026-01-10",
        }
        result = _transform_job_listing(listing)

        assert result['source'] == 'wellfound'
        assert result['title'] == 'Strategy Manager'
        assert result['company_name'] == 'AcmeCo'
        assert result['location'] == 'Austin, TX'
        assert result['apply_url'] == 'https://wellfound.com/company/acmeco/jobs/strat-mgr-123'
        assert result['salary_min'] == 100000
        assert result['salary_max'] == 150000
        assert result['salary_text'] == '$100K - $150K'
        assert result['is_remote'] is False
        assert result['raw_payload']['_wellfound_equity'] == '0.01% - 0.05%'
        assert result['raw_payload']['_wellfound_company_stage'] == 'Series B'

    def test_handles_missing_optional_fields(self):
        """Test that missing optional fields use defaults."""
        listing = {
            "title": "Ops Lead",
            "slug": "ops-lead",
        }
        result = _transform_job_listing(listing)

        assert result['title'] == 'Ops Lead'
        assert result['company_name'] == ''
        assert result['location'] == ''
        assert result['salary_min'] is None
        assert result['salary_max'] is None
        assert result['is_remote'] is False
        assert result['raw_payload']['_wellfound_equity'] is None

    def test_handles_location_as_list(self):
        """Test location handling when it's a list."""
        listing = {
            "title": "Test Job",
            "slug": "test",
            "locationNames": ["Austin, TX", "San Francisco, CA"],
        }
        result = _transform_job_listing(listing)
        assert 'Austin' in result['location']
        assert 'San Francisco' in result['location']

    def test_remote_appended_to_location(self):
        """Test that remote flag appends '(Remote)' to location."""
        listing = {
            "title": "Remote Ops",
            "slug": "remote-ops",
            "locationNames": ["United States"],
            "remote": True,
        }
        result = _transform_job_listing(listing)
        assert 'Remote' in result['location']
        assert result['is_remote'] is True


class TestTransformJsonLd:
    def test_transforms_jsonld_job_posting(self):
        """Test JSON-LD JobPosting transformation."""
        ld_data = {
            "@type": "JobPosting",
            "title": "Strategy Director",
            "hiringOrganization": {"name": "BigCo"},
            "jobLocation": {
                "address": {
                    "addressLocality": "Austin",
                    "addressRegion": "TX"
                }
            },
            "url": "https://wellfound.com/jobs/12345",
            "description": "<p>Lead strategic initiatives.</p>",
            "datePosted": "2026-01-15",
        }
        result = _transform_jsonld_job(ld_data)

        assert result is not None
        assert result['title'] == 'Strategy Director'
        assert result['company_name'] == 'BigCo'
        assert 'Austin' in result['location']
        assert result['apply_url'] == 'https://wellfound.com/jobs/12345'
        assert result['posted_at'] == '2026-01-15'

    def test_returns_none_for_empty_title(self):
        """Test that jobs without title return None."""
        result = _transform_jsonld_job({"@type": "JobPosting"})
        assert result is None


class TestExtractFromHtml:
    def test_extracts_from_jsonld(self):
        """Test extraction from JSON-LD script tags."""
        html = '''
        <html><body>
        <script type="application/ld+json">
        {"@type": "JobPosting", "title": "Operations Lead",
         "hiringOrganization": {"name": "TestCo"},
         "url": "https://wellfound.com/jobs/999"}
        </script>
        </body></html>
        '''
        jobs = _extract_from_html(html)
        assert len(jobs) == 1
        assert jobs[0]['title'] == 'Operations Lead'

    def test_returns_empty_for_no_jobs(self):
        """Test empty result when no job data found in HTML."""
        html = '<html><body><p>Nothing here</p></body></html>'
        jobs = _extract_from_html(html)
        assert jobs == []

    def test_handles_malformed_html(self):
        """Test graceful handling of broken HTML."""
        html = '<html><body><div unclosed'
        jobs = _extract_from_html(html)
        assert isinstance(jobs, list)


class TestFetchSearchPage:
    @patch('src.discovery.wellfound.requests.Session')
    def test_raises_on_403(self, mock_session_cls):
        """Test that 403 raises WellfoundBlockedError."""
        session = MagicMock()
        mock_response = Mock()
        mock_response.status_code = 403
        session.get.return_value = mock_response

        with pytest.raises(WellfoundBlockedError):
            _fetch_search_page(session, 'https://wellfound.com/role/l/test/austin')

    @patch('src.discovery.wellfound.requests.Session')
    def test_returns_empty_on_404(self, mock_session_cls):
        """Test that 404 returns empty list."""
        session = MagicMock()
        mock_response = Mock()
        mock_response.status_code = 404
        session.get.return_value = mock_response

        result = _fetch_search_page(session, 'https://wellfound.com/role/l/nonexistent/austin')
        assert result == []


class TestRunWellfoundDiscovery:
    @patch('src.discovery.wellfound.time.sleep')
    @patch('src.discovery.wellfound.requests.Session')
    def test_deduplicates_across_search_paths(self, mock_session_cls, mock_sleep):
        """Test that duplicate jobs from different paths are deduplicated."""
        # Build a response that returns the same job from multiple paths
        page_props = {
            "jobListings": [
                {
                    "title": "Strategy Manager",
                    "slug": "strat-mgr",
                    "startup": {"name": "TestCo", "slug": "testco"},
                    "locationNames": ["Austin, TX"],
                    "remote": False,
                }
            ]
        }
        html = _build_next_data_html(page_props)

        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.text = html
        mock_response.raise_for_status = Mock()

        session = MagicMock()
        session.get.return_value = mock_response
        mock_session_cls.return_value = session

        with patch('src.discovery.wellfound.SupabaseClient', create=True) as mock_db_cls:
            mock_db_cls.return_value = MagicMock()
            jobs = run_wellfound_discovery('test-run-id')

        # Should only have 1 job despite multiple search paths hitting same URL
        assert len(jobs) == 1
        assert jobs[0]['title'] == 'Strategy Manager'

    @patch('src.discovery.wellfound.time.sleep')
    @patch('src.discovery.wellfound.requests.Session')
    def test_stops_on_403_block(self, mock_session_cls, mock_sleep):
        """Test that 403 stops all further requests."""
        mock_response = Mock()
        mock_response.status_code = 403

        session = MagicMock()
        session.get.return_value = mock_response
        mock_session_cls.return_value = session

        with patch('src.discovery.wellfound.SupabaseClient', create=True) as mock_db_cls:
            mock_db_cls.return_value = MagicMock()
            jobs = run_wellfound_discovery('test-run-id')

        assert jobs == []
        # Should have only tried once before stopping
        assert session.get.call_count == 1

    @patch('src.discovery.wellfound.time.sleep')
    @patch('src.discovery.wellfound.requests.Session')
    def test_continues_on_non_403_error(self, mock_session_cls, mock_sleep):
        """Test that non-403 errors don't stop the whole run."""
        session = MagicMock()
        session.get.side_effect = ConnectionError("DNS failed")
        mock_session_cls.return_value = session

        with patch('src.discovery.wellfound.SupabaseClient', create=True) as mock_db_cls:
            mock_db_cls.return_value = MagicMock()
            jobs = run_wellfound_discovery('test-run-id')

        assert jobs == []
        # Should have tried all paths
        assert session.get.call_count == len(SEARCH_PATHS)


class TestHelpers:
    def test_strip_html_removes_tags(self):
        """Test HTML tag stripping."""
        assert _strip_html('<p>Hello <b>world</b></p>') == 'Hello world'

    def test_strip_html_handles_empty(self):
        """Test empty input."""
        assert _strip_html('') == ''
        assert _strip_html(None) == ''

    def test_get_nested_traverses_dict(self):
        """Test nested dict traversal."""
        data = {'a': {'b': {'c': 'value'}}}
        assert _get_nested(data, ['a', 'b', 'c']) == 'value'

    def test_get_nested_returns_none_on_missing(self):
        """Test None returned for missing keys."""
        data = {'a': {'b': 1}}
        assert _get_nested(data, ['a', 'c', 'd']) is None

    def test_get_nested_handles_non_dict(self):
        """Test graceful handling when intermediate value isn't a dict."""
        data = {'a': 'string_value'}
        assert _get_nested(data, ['a', 'b']) is None
