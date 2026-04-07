"""Tests for the shared CookieManager base class."""

import json
import os
import tempfile
from unittest.mock import patch, MagicMock
from typing import Dict

import pytest

from src.utils.cookie_manager import CookieManager


class FakeCookieManager(CookieManager):
    """Concrete subclass for testing."""
    source_name = 'fake'
    cookie_file = '/nonexistent/fake-cookies.json'  # Default to nonexistent
    env_var = 'FAKE_COOKIES_JSON'
    validation_url = 'https://fake.example.com/test'

    def __init__(self, valid=True):
        self._valid = valid

    def validate_cookies(self, cookies: Dict[str, str]) -> bool:
        return self._valid

    def generate_chrome_prompt(self) -> str:
        return "Fake chrome prompt for testing."


def _clear_fake_env():
    """Remove the fake env var if set."""
    os.environ.pop('FAKE_COOKIES_JSON', None)


class TestLoadCookies:
    """Test the 3-tier cookie loading: env var -> DB -> file."""

    def test_load_from_env_var(self):
        mgr = FakeCookieManager()
        cookies_json = json.dumps({"session": "abc123"})
        with patch.dict(os.environ, {'FAKE_COOKIES_JSON': cookies_json}):
            result = mgr.load_cookies()
        assert result == {"session": "abc123"}

    def test_load_from_env_var_invalid_json_falls_through(self):
        mgr = FakeCookieManager()
        with patch.dict(os.environ, {'FAKE_COOKIES_JSON': 'not-json'}, clear=False):
            # Invalid env JSON should fall through to DB tier, then file tier
            with patch('src.utils.source_parameters.get_param', return_value=None):
                result = mgr.load_cookies()
        assert result is None

    def test_load_from_env_var_empty_dict(self):
        mgr = FakeCookieManager()
        with patch.dict(os.environ, {'FAKE_COOKIES_JSON': '{}'}):
            with patch('src.utils.source_parameters.get_param', return_value=None):
                result = mgr.load_cookies()
        assert result is None  # Empty dict is not valid

    def test_load_from_db(self):
        mgr = FakeCookieManager()
        _clear_fake_env()
        db_cookies = {"session": "from_db"}
        with patch('src.utils.source_parameters.get_param', return_value=db_cookies) as mock_param:
            result = mgr.load_cookies()
        assert result == {"session": "from_db"}
        mock_param.assert_called_once_with('fake', 'cookies_json', default=None)

    def test_load_from_file(self):
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
            json.dump({"session": "from_file"}, f)
            temp_path = f.name

        try:
            mgr = FakeCookieManager()
            mgr.cookie_file = temp_path
            _clear_fake_env()
            with patch('src.utils.source_parameters.get_param', return_value=None):
                result = mgr.load_cookies()
            assert result == {"session": "from_file"}
        finally:
            os.unlink(temp_path)

    def test_load_returns_none_when_nothing_available(self):
        mgr = FakeCookieManager()
        _clear_fake_env()
        with patch('src.utils.source_parameters.get_param', return_value=None):
            result = mgr.load_cookies()
        assert result is None

    def test_env_var_takes_priority_over_db(self):
        mgr = FakeCookieManager()
        env_cookies = json.dumps({"source": "env"})
        with patch.dict(os.environ, {'FAKE_COOKIES_JSON': env_cookies}):
            with patch('src.utils.source_parameters.get_param', return_value={"source": "db"}) as mock_param:
                result = mgr.load_cookies()
        # Env var wins, DB should not even be checked
        assert result == {"source": "env"}
        mock_param.assert_not_called()

    def test_db_takes_priority_over_file(self):
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
            json.dump({"source": "file"}, f)
            temp_path = f.name

        try:
            mgr = FakeCookieManager()
            mgr.cookie_file = temp_path
            _clear_fake_env()
            with patch('src.utils.source_parameters.get_param', return_value={"source": "db"}):
                result = mgr.load_cookies()
            assert result == {"source": "db"}
        finally:
            os.unlink(temp_path)


class TestSaveCookies:
    def test_save_and_load_roundtrip(self):
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
            temp_path = f.name

        try:
            mgr = FakeCookieManager()
            mgr.cookie_file = temp_path
            cookies = {"session": "test123", "token": "xyz"}
            mgr.save_cookies(cookies)

            with open(temp_path, 'r') as f:
                loaded = json.load(f)
            assert loaded == cookies
        finally:
            os.unlink(temp_path)


class TestInteractiveRefresh:
    def test_skip_aborts(self):
        mgr = FakeCookieManager()
        with patch('builtins.input', return_value='skip'):
            result = mgr.interactive_refresh()
        assert result is None

    def test_empty_input_aborts(self):
        mgr = FakeCookieManager()
        with patch('builtins.input', return_value=''):
            result = mgr.interactive_refresh()
        assert result is None

    def test_invalid_json_returns_none(self):
        mgr = FakeCookieManager()
        with patch('builtins.input', return_value='not-json'):
            result = mgr.interactive_refresh()
        assert result is None

    def test_valid_json_validates_and_saves(self):
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
            temp_path = f.name

        try:
            mgr = FakeCookieManager(valid=True)
            mgr.cookie_file = temp_path
            cookie_json = json.dumps({"session": "new_cookie"})
            with patch('builtins.input', return_value=cookie_json):
                result = mgr.interactive_refresh()
            assert result == {"session": "new_cookie"}
        finally:
            os.unlink(temp_path)

    def test_failed_validation_returns_none(self):
        mgr = FakeCookieManager(valid=False)
        cookie_json = json.dumps({"session": "bad"})
        with patch('builtins.input', return_value=cookie_json):
            result = mgr.interactive_refresh()
        assert result is None

    def test_eof_aborts(self):
        mgr = FakeCookieManager()
        with patch('builtins.input', side_effect=EOFError):
            result = mgr.interactive_refresh()
        assert result is None

    def test_keyboard_interrupt_aborts(self):
        mgr = FakeCookieManager()
        with patch('builtins.input', side_effect=KeyboardInterrupt):
            result = mgr.interactive_refresh()
        assert result is None


class TestGenerateChromePrompt:
    def test_returns_string(self):
        mgr = FakeCookieManager()
        prompt = mgr.generate_chrome_prompt()
        assert isinstance(prompt, str)
        assert len(prompt) > 0
