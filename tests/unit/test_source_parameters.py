"""Unit tests for source_parameters reader module."""

import time
from unittest.mock import patch, MagicMock

import pytest

from src.utils.source_parameters import get_param, clear_cache


@pytest.fixture(autouse=True)
def reset_cache():
    """Clear cache before and after each test."""
    clear_cache()
    yield
    clear_cache()


class TestGetParam:
    """Tests for get_param() function."""

    @patch('src.utils.source_parameters._fetch_source_params')
    def test_returns_default_when_db_unavailable(self, mock_fetch):
        """get_param returns default when DB fetch raises an exception."""
        mock_fetch.side_effect = Exception("Connection refused")
        result = get_param('builtin', 'max_pages', default=10)
        assert result == 10

    @patch('src.utils.source_parameters._fetch_source_params')
    def test_returns_default_when_key_not_found(self, mock_fetch):
        """get_param returns default when key doesn't exist in cached data."""
        # Simulate a successful fetch that returns no data for this key
        from src.utils.source_parameters import _cache
        _cache['builtin'] = {
            'data': {'enabled': True},
            'fetched_at': time.time(),
        }
        result = get_param('builtin', 'nonexistent_key', default='fallback')
        assert result == 'fallback'

    @patch('src.utils.source_parameters._fetch_source_params')
    def test_returns_cached_value(self, mock_fetch):
        """get_param returns value from cache without re-fetching."""
        from src.utils.source_parameters import _cache
        _cache['builtin'] = {
            'data': {'max_pages': 5},
            'fetched_at': time.time(),
        }
        result = get_param('builtin', 'max_pages', default=10)
        assert result == 5
        # Should NOT have called fetch since cache is fresh
        mock_fetch.assert_not_called()

    @patch('src.utils.source_parameters._fetch_source_params')
    def test_caching_second_call_no_requery(self, mock_fetch):
        """Second call for same source doesn't re-query the database."""
        from src.utils.source_parameters import _cache
        _cache['builtin'] = {
            'data': {'max_pages': 5, 'enabled': True},
            'fetched_at': time.time(),
        }

        # First call
        result1 = get_param('builtin', 'max_pages', default=10)
        # Second call - same source, different key
        result2 = get_param('builtin', 'enabled', default=False)

        assert result1 == 5
        assert result2 is True
        # Fetch should not be called since cache is populated
        mock_fetch.assert_not_called()

    @patch('src.utils.source_parameters._fetch_source_params')
    def test_ttl_expiry_triggers_refetch(self, mock_fetch):
        """Expired cache triggers a re-fetch from the database."""
        from src.utils.source_parameters import _cache, _CACHE_TTL

        # Set cache with expired timestamp
        _cache['builtin'] = {
            'data': {'max_pages': 5},
            'fetched_at': time.time() - _CACHE_TTL - 1,
        }

        # This should trigger a re-fetch since cache is expired
        get_param('builtin', 'max_pages', default=10)
        mock_fetch.assert_called_once_with('builtin')

    def test_clear_cache_forces_refetch(self):
        """clear_cache() empties the cache so next call must fetch."""
        from src.utils.source_parameters import _cache

        _cache['builtin'] = {
            'data': {'max_pages': 5},
            'fetched_at': time.time(),
        }
        assert 'builtin' in _cache

        clear_cache()
        assert 'builtin' not in _cache

    @patch('src.utils.source_parameters._fetch_source_params')
    def test_returns_none_default_when_no_default_specified(self, mock_fetch):
        """get_param returns None when no default is specified and key not found."""
        from src.utils.source_parameters import _cache
        _cache['builtin'] = {
            'data': {},
            'fetched_at': time.time(),
        }
        result = get_param('builtin', 'missing_key')
        assert result is None

    @patch('src.utils.source_parameters._fetch_source_params')
    def test_different_sources_cached_independently(self, mock_fetch):
        """Different sources have independent cache entries."""
        from src.utils.source_parameters import _cache
        _cache['builtin'] = {
            'data': {'max_pages': 5},
            'fetched_at': time.time(),
        }
        _cache['indeed'] = {
            'data': {'max_pages': 2},
            'fetched_at': time.time(),
        }

        assert get_param('builtin', 'max_pages', default=0) == 5
        assert get_param('indeed', 'max_pages', default=0) == 2
        mock_fetch.assert_not_called()


class TestFetchSourceParams:
    """Tests for _fetch_source_params() internal function."""

    @patch('src.utils.source_parameters.SupabaseClient', create=True)
    def test_fetch_populates_cache(self, mock_client_cls):
        """Successful fetch populates cache with correct data."""
        # We need to patch the import inside the function
        with patch('src.storage.supabase_client.SupabaseClient') as mock_cls:
            mock_db = MagicMock()
            mock_cls.return_value = mock_db
            mock_db.client.table.return_value.select.return_value.eq.return_value.execute.return_value = MagicMock(
                data=[
                    {'parameter_key': 'max_pages', 'parameter_value': 5},
                    {'parameter_key': 'enabled', 'parameter_value': True},
                ]
            )

            from src.utils.source_parameters import _fetch_source_params, _cache
            _fetch_source_params('builtin')

            assert 'builtin' in _cache
            assert _cache['builtin']['data']['max_pages'] == 5
            assert _cache['builtin']['data']['enabled'] is True

    def test_fetch_handles_import_error_gracefully(self):
        """If SupabaseClient import fails, cache gets empty data (no crash)."""
        with patch('src.utils.source_parameters.SupabaseClient', side_effect=ImportError("no module"), create=True):
            # The function catches all exceptions
            from src.utils.source_parameters import _fetch_source_params
            # Should not raise
            _fetch_source_params('nonexistent_source')
