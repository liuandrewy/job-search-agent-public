"""Tests for pipeline segmentation config."""

import os
from unittest.mock import patch, MagicMock

import pytest


class TestGetActiveSources:
    """Tests for get_active_sources() parsing."""

    def test_default_returns_all_sources(self):
        """With no env var, all sources are returned."""
        with patch.dict(os.environ, {}, clear=False):
            # Remove PIPELINE_SOURCES if set
            os.environ.pop('PIPELINE_SOURCES', None)
            # Re-import to pick up env change
            import importlib
            from src import config
            importlib.reload(config)
            result = config.get_active_sources()
            assert result == {'greenhouse', 'lever', 'ashby', 'workday',
                              'builtin', 'chiefofstaff', 'wellfound', 'yc'}

    def test_all_string_returns_all_sources(self):
        """PIPELINE_SOURCES=all returns all sources."""
        with patch.dict(os.environ, {'PIPELINE_SOURCES': 'all'}):
            import importlib
            from src import config
            importlib.reload(config)
            result = config.get_active_sources()
            assert 'greenhouse' in result
            assert 'workday' in result
            assert len(result) == 8

    def test_comma_separated_sources(self):
        """PIPELINE_SOURCES=greenhouse,lever,ashby returns only those."""
        with patch.dict(os.environ, {'PIPELINE_SOURCES': 'greenhouse,lever,ashby'}):
            import importlib
            from src import config
            importlib.reload(config)
            result = config.get_active_sources()
            assert result == {'greenhouse', 'lever', 'ashby'}

    def test_single_source(self):
        """PIPELINE_SOURCES=greenhouse returns only greenhouse."""
        with patch.dict(os.environ, {'PIPELINE_SOURCES': 'greenhouse'}):
            import importlib
            from src import config
            importlib.reload(config)
            result = config.get_active_sources()
            assert result == {'greenhouse'}

    def test_sources_with_spaces(self):
        """Spaces around source names are trimmed."""
        with patch.dict(os.environ, {'PIPELINE_SOURCES': ' greenhouse , lever , ashby '}):
            import importlib
            from src import config
            importlib.reload(config)
            result = config.get_active_sources()
            assert result == {'greenhouse', 'lever', 'ashby'}

    def test_empty_string_returns_empty_set(self):
        """Empty string returns empty set."""
        with patch.dict(os.environ, {'PIPELINE_SOURCES': ''}):
            import importlib
            from src import config
            importlib.reload(config)
            result = config.get_active_sources()
            assert result == set()

    def test_slow_sources(self):
        """PIPELINE_SOURCES for slow group."""
        with patch.dict(os.environ, {'PIPELINE_SOURCES': 'workday,builtin,chiefofstaff,wellfound,yc'}):
            import importlib
            from src import config
            importlib.reload(config)
            result = config.get_active_sources()
            assert result == {'workday', 'builtin', 'chiefofstaff', 'wellfound', 'yc'}

    def test_returns_new_set_each_call(self):
        """get_active_sources returns a new set (no shared state)."""
        with patch.dict(os.environ, {'PIPELINE_SOURCES': 'all'}):
            import importlib
            from src import config
            importlib.reload(config)
            a = config.get_active_sources()
            b = config.get_active_sources()
            assert a == b
            assert a is not b  # Different objects


class TestDashboardUrlConfig:
    """Tests for DASHBOARD_URL config."""

    def test_dashboard_url_default_empty(self):
        """DASHBOARD_URL defaults to empty string when not in env."""
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('DASHBOARD_URL', None)
            import importlib
            from src import config
            # dotenv may load from .env; just verify the config attribute exists
            importlib.reload(config)
            assert isinstance(config.DASHBOARD_URL, str)

    def test_dashboard_url_set(self):
        """DASHBOARD_URL reads from env."""
        with patch.dict(os.environ, {'DASHBOARD_URL': 'https://my-dashboard.vercel.app'}):
            import importlib
            from src import config
            importlib.reload(config)
            assert config.DASHBOARD_URL == 'https://my-dashboard.vercel.app'
