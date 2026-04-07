"""Tests for ats_prober module."""

import json
from unittest.mock import patch, MagicMock

from src.utils.ats_prober import probe_company


def _mock_response(status_code=200, json_data=None, text=''):
    resp = MagicMock()
    resp.status_code = status_code
    resp.text = text
    if json_data is not None:
        resp.json.return_value = json_data
    return resp


class TestProbeCompany:

    @patch('src.utils.ats_prober.time.sleep')
    @patch('src.utils.ats_prober.requests.get')
    def test_greenhouse_match(self, mock_get, mock_sleep):
        """Greenhouse board with jobs should return a match."""
        jobs_resp = _mock_response(json_data={'jobs': [{'id': 1}, {'id': 2}]})
        board_resp = _mock_response(json_data={'name': 'CoreWeave'})
        mock_get.side_effect = [jobs_resp, board_resp]

        result = probe_company(['coreweave'])

        assert result is not None
        assert result['provider'] == 'greenhouse'
        assert result['token'] == 'coreweave'
        assert result['board_name'] == 'CoreWeave'
        assert result['job_count'] == 2

    @patch('src.utils.ats_prober.time.sleep')
    @patch('src.utils.ats_prober.requests.get')
    def test_lever_match(self, mock_get, mock_sleep):
        """Lever board with postings should return a match."""
        # Greenhouse returns 404, Lever returns postings
        gh_resp = _mock_response(status_code=404)
        lever_resp = _mock_response(json_data=[{'text': 'Engineer'}, {'text': 'PM'}])
        mock_get.side_effect = [gh_resp, lever_resp]

        result = probe_company(['findhelp'])

        assert result is not None
        assert result['provider'] == 'lever'
        assert result['token'] == 'findhelp'
        assert result['job_count'] == 2

    @patch('src.utils.ats_prober.time.sleep')
    @patch('src.utils.ats_prober.requests.get')
    def test_ashby_match(self, mock_get, mock_sleep):
        """Ashby board with jobPostings in HTML should return a match."""
        gh_resp = _mock_response(status_code=404)
        lever_resp = _mock_response(status_code=404)
        ashby_resp = _mock_response(text='<html>...jobPostings...</html>')
        mock_get.side_effect = [gh_resp, lever_resp, ashby_resp]

        result = probe_company(['somecompany'])

        assert result is not None
        assert result['provider'] == 'ashby'
        assert result['token'] == 'somecompany'

    @patch('src.utils.ats_prober.time.sleep')
    @patch('src.utils.ats_prober.requests.get')
    def test_no_match(self, mock_get, mock_sleep):
        """All 404s should return None."""
        mock_get.return_value = _mock_response(status_code=404)

        result = probe_company(['nonexistent'])
        assert result is None

    @patch('src.utils.ats_prober.time.sleep')
    @patch('src.utils.ats_prober.requests.get')
    def test_empty_board_skipped(self, mock_get, mock_sleep):
        """Greenhouse board with 0 jobs should not count as a match."""
        empty_gh = _mock_response(json_data={'jobs': []})
        mock_get.return_value = _mock_response(status_code=404)
        mock_get.side_effect = [
            empty_gh,               # greenhouse: 0 jobs
            _mock_response(status_code=404),  # lever: 404
            _mock_response(text='<html>no jobs here</html>'),  # ashby: no jobPostings
        ]

        result = probe_company(['emptyboard'])
        assert result is None

    @patch('src.utils.ats_prober.time.sleep')
    @patch('src.utils.ats_prober.requests.get')
    def test_stops_on_first_match(self, mock_get, mock_sleep):
        """Should stop probing after first greenhouse match, not try lever/ashby."""
        jobs_resp = _mock_response(json_data={'jobs': [{'id': 1}]})
        board_resp = _mock_response(json_data={'name': 'TestCo'})
        mock_get.side_effect = [jobs_resp, board_resp]

        result = probe_company(['testco'])

        assert result is not None
        assert result['provider'] == 'greenhouse'
        # Only 2 calls: greenhouse jobs + greenhouse board info
        assert mock_get.call_count == 2

    @patch('src.utils.ats_prober.time.sleep')
    @patch('src.utils.ats_prober.requests.get')
    def test_blocklisted_slug_skipped(self, mock_get, mock_sleep):
        """Slugs in SLUG_BLOCKLIST should be skipped entirely."""
        result = probe_company(['general', 'test'])
        assert result is None
        mock_get.assert_not_called()

    @patch('src.utils.ats_prober.time.sleep')
    @patch('src.utils.ats_prober.requests.get')
    def test_multiple_slugs_tries_next(self, mock_get, mock_sleep):
        """If first slug fails, should try the next one."""
        # First slug: all 404
        # Second slug: greenhouse match
        mock_get.side_effect = [
            _mock_response(status_code=404),  # slug1 greenhouse
            _mock_response(status_code=404),  # slug1 lever
            _mock_response(text='<html></html>'),  # slug1 ashby (no jobPostings)
            _mock_response(json_data={'jobs': [{'id': 1}]}),  # slug2 greenhouse
            _mock_response(json_data={'name': 'Found Co'}),   # slug2 board info
        ]

        result = probe_company(['badslug', 'goodslug'])

        assert result is not None
        assert result['token'] == 'goodslug'

    @patch('src.utils.ats_prober.time.sleep')
    @patch('src.utils.ats_prober.requests.get')
    def test_connection_error_skips(self, mock_get, mock_sleep):
        """Network errors should be caught and skipped."""
        import requests as req
        mock_get.side_effect = req.ConnectionError("DNS failed")

        result = probe_company(['badnetwork'])
        assert result is None

    def test_empty_slugs(self):
        result = probe_company([])
        assert result is None
