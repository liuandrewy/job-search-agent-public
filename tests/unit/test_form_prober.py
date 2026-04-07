"""Unit tests for src.apply.form_prober."""

import json
from unittest.mock import patch, MagicMock

import pytest

from src.apply.form_prober import (
    probe_form, _probe_greenhouse, _probe_lever,
    _get_auto_answer, _NO_MATCH, FormProbeResult,
)


# ── Greenhouse Tests ────────────────────────────────────────────────────

class TestGreenhouseProbe:
    """Tests for Greenhouse form probing."""

    def _mock_response(self, data, status_code=200):
        resp = MagicMock()
        resp.status_code = status_code
        resp.json.return_value = data
        resp.text = json.dumps(data)
        resp.raise_for_status = MagicMock()
        if status_code >= 400:
            resp.raise_for_status.side_effect = Exception(f'HTTP {status_code}')
        return resp

    @patch('src.apply.form_prober.requests.get')
    def test_simple_standard_fields_only(self, mock_get):
        """Form with only standard fields → simple."""
        mock_get.return_value = self._mock_response({
            'questions': [
                {'label': 'First Name', 'required': True, 'fields': [{'type': 'short_text', 'name': 'first_name'}]},
                {'label': 'Last Name', 'required': True, 'fields': [{'type': 'short_text', 'name': 'last_name'}]},
                {'label': 'Email', 'required': True, 'fields': [{'type': 'short_text', 'name': 'email'}]},
                {'label': 'Phone', 'required': False, 'fields': [{'type': 'short_text', 'name': 'phone'}]},
                {'label': 'Resume', 'required': True, 'fields': [{'type': 'file', 'name': 'resume'}]},
                {'label': 'LinkedIn Profile', 'required': False, 'fields': [{'type': 'short_text', 'name': 'linkedin'}]},
            ]
        })
        result = _probe_greenhouse('stripe', '12345')
        assert result.complexity == 'simple'
        assert not result.has_cover_letter
        assert not result.has_free_response

    @patch('src.apply.form_prober.requests.get')
    def test_optional_cover_letter_is_complex(self, mock_get):
        """Form with OPTIONAL cover letter → complex (v2 behavior)."""
        mock_get.return_value = self._mock_response({
            'questions': [
                {'label': 'First Name', 'required': True, 'fields': [{'type': 'short_text'}]},
                {'label': 'Resume', 'required': True, 'fields': [{'type': 'file'}]},
                {'label': 'Cover Letter', 'required': False, 'fields': [{'type': 'file', 'name': 'cover_letter'}]},
            ]
        })
        result = _probe_greenhouse('acme', '99999')
        assert result.complexity == 'complex'
        assert result.has_cover_letter

    @patch('src.apply.form_prober.requests.get')
    def test_optional_cover_letter_returns_early_before_other_blockers(self, mock_get):
        """Cover letter detection short-circuits before later long_text blockers."""
        mock_get.return_value = self._mock_response({
            'questions': [
                {'label': 'First Name', 'required': True, 'fields': [{'type': 'short_text'}]},
                {'label': 'Cover Letter', 'required': False, 'fields': [{'type': 'file', 'name': 'cover_letter'}]},
                {'label': 'Why do you want this role?', 'required': True,
                 'fields': [{'type': 'long_text', 'name': 'q_why'}]},
            ]
        })
        result = _probe_greenhouse('acme', '99999')
        assert result.complexity == 'complex'
        assert result.has_cover_letter
        assert result.has_free_response is False

    @patch('src.apply.form_prober.requests.get')
    def test_cover_letter_detection_is_case_insensitive(self, mock_get):
        """Cover letter matching should work regardless of label casing."""
        mock_get.return_value = self._mock_response({
            'questions': [
                {'label': 'First Name', 'required': True, 'fields': [{'type': 'short_text'}]},
                {'label': 'COVER LETTER', 'required': False, 'fields': [{'type': 'file', 'name': 'cover_letter'}]},
            ]
        })
        result = _probe_greenhouse('acme', '99999')
        assert result.complexity == 'complex'
        assert result.has_cover_letter

    @patch('src.apply.form_prober.requests.get')
    def test_required_cover_letter_is_complex(self, mock_get):
        """Form with REQUIRED cover letter → complex."""
        mock_get.return_value = self._mock_response({
            'questions': [
                {'label': 'First Name', 'required': True, 'fields': [{'type': 'short_text'}]},
                {'label': 'Cover Letter', 'required': True, 'fields': [{'type': 'file', 'name': 'cover_letter'}]},
            ]
        })
        result = _probe_greenhouse('acme', '99999')
        assert result.complexity == 'complex'
        assert result.has_cover_letter

    @patch('src.apply.form_prober.requests.get')
    def test_complex_required_long_text(self, mock_get):
        """Form with required long_text field → complex."""
        mock_get.return_value = self._mock_response({
            'questions': [
                {'label': 'First Name', 'required': True, 'fields': [{'type': 'short_text'}]},
                {'label': 'Why do you want to work here?', 'required': True,
                 'fields': [{'type': 'long_text', 'name': 'q_why'}]},
            ]
        })
        result = _probe_greenhouse('acme', '99999')
        assert result.complexity == 'complex'
        assert result.has_free_response

    @patch('src.apply.form_prober.requests.get')
    def test_simple_with_auto_answerable(self, mock_get):
        """Form with auto-answerable questions → still simple."""
        mock_get.return_value = self._mock_response({
            'questions': [
                {'label': 'First Name', 'required': True, 'fields': [{'type': 'short_text'}]},
                {'label': 'Resume', 'required': True, 'fields': [{'type': 'file'}]},
                {'label': 'How did you hear about us?', 'required': True,
                 'fields': [{'type': 'multi_select', 'name': 'q_source'}]},
                {'label': 'Are you authorized to work in the US?', 'required': True,
                 'fields': [{'type': 'multi_select', 'name': 'q_auth'}]},
            ]
        })
        result = _probe_greenhouse('stripe', '12345')
        assert result.complexity == 'simple'
        assert 'q_source' in result.auto_answerable
        assert result.auto_answerable['q_source'] == 'Job Board'
        assert result.auto_answerable['q_auth'] == 'Yes'

    @patch('src.apply.form_prober.requests.get')
    def test_simple_with_optional_eeo(self, mock_get):
        """Form with optional EEO/demographic questions → simple."""
        mock_get.return_value = self._mock_response({
            'questions': [
                {'label': 'First Name', 'required': True, 'fields': [{'type': 'short_text'}]},
                {'label': 'Resume', 'required': True, 'fields': [{'type': 'file'}]},
                {'label': 'Gender', 'required': False,
                 'fields': [{'type': 'multi_select', 'name': 'q_gender'}]},
                {'label': 'Race/Ethnicity', 'required': False,
                 'fields': [{'type': 'multi_select', 'name': 'q_race'}]},
            ]
        })
        result = _probe_greenhouse('acme', '12345')
        assert result.complexity == 'simple'

    @patch('src.apply.form_prober.requests.get')
    def test_404_returns_error(self, mock_get):
        """404 response → error."""
        mock_get.return_value = self._mock_response({}, status_code=404)
        result = _probe_greenhouse('badtoken', '12345')
        assert result.complexity == 'error'
        assert '404' in result.error

    @patch('src.apply.form_prober.requests.get')
    def test_401_returns_error(self, mock_get):
        """401 response → error with auth message."""
        mock_get.return_value = self._mock_response({}, status_code=401)
        result = _probe_greenhouse('private', '12345')
        assert result.complexity == 'error'
        assert 'Auth required' in result.error

    @patch('src.apply.form_prober.requests.get')
    def test_no_questions_returns_unknown(self, mock_get):
        """Empty questions array → unknown."""
        mock_get.return_value = self._mock_response({'title': 'Some Job', 'questions': []})
        result = _probe_greenhouse('acme', '12345')
        assert result.complexity == 'unknown'

    @patch('src.apply.form_prober.requests.get')
    def test_timeout_returns_error(self, mock_get):
        """Request timeout → error."""
        import requests
        mock_get.side_effect = requests.Timeout('timeout')
        result = _probe_greenhouse('acme', '12345')
        assert result.complexity == 'error'
        assert 'Timeout' in result.error


# ── Lever Tests ─────────────────────────────────────────────────────────

class TestLeverProbe:
    """Tests for Lever form probing."""

    @patch('src.apply.form_prober.requests.get')
    def test_standard_form_is_simple(self, mock_get):
        """Standard Lever form with no custom questions → simple."""
        resp = MagicMock()
        resp.status_code = 200
        resp.text = '''
        <html>
        <form>
            <input name="name" required>
            <input name="email" required>
            <input name="phone">
            <input type="file" name="resume">
        </form>
        </html>
        '''
        resp.raise_for_status = MagicMock()
        mock_get.return_value = resp
        result = _probe_lever('netflix', 'abc-123-def')
        assert result.complexity == 'simple'

    @patch('src.apply.form_prober.requests.get')
    def test_required_cover_letter_is_complex(self, mock_get):
        """Lever form with REQUIRED cover letter → complex."""
        resp = MagicMock()
        resp.status_code = 200
        resp.text = '''
        <html>
        <form>
            <input name="name" required>
            <input type="file" required name="cover_letter" data-label="Cover Letter">
        </form>
        </html>
        '''
        resp.raise_for_status = MagicMock()
        mock_get.return_value = resp
        result = _probe_lever('acme', 'abc-123')
        assert result.complexity == 'complex'
        assert result.has_cover_letter

    @patch('src.apply.form_prober.requests.get')
    def test_optional_cover_letter_is_simple(self, mock_get):
        """Lever form with optional cover letter mention → still simple."""
        resp = MagicMock()
        resp.status_code = 200
        resp.text = '''
        <html>
        <form>
            <input name="name" required>
            <input type="file" name="resume" required>
            <label>Cover Letter (optional)</label>
            <input type="file" name="cover_letter">
        </form>
        </html>
        '''
        resp.raise_for_status = MagicMock()
        mock_get.return_value = resp
        result = _probe_lever('acme', 'abc-123')
        assert result.complexity == 'simple'

    @patch('src.apply.form_prober.requests.get')
    def test_required_textarea_is_complex(self, mock_get):
        """Lever form with required textarea → complex."""
        resp = MagicMock()
        resp.status_code = 200
        resp.text = '''
        <html>
        <form>
            <input name="name" required>
            <textarea required name="custom_q"></textarea>
        </form>
        </html>
        '''
        resp.raise_for_status = MagicMock()
        mock_get.return_value = resp
        result = _probe_lever('acme', 'abc-123')
        assert result.complexity == 'complex'
        assert result.has_free_response

    @patch('src.apply.form_prober.requests.get')
    def test_404_returns_error(self, mock_get):
        """404 response → error."""
        resp = MagicMock()
        resp.status_code = 404
        mock_get.return_value = resp
        result = _probe_lever('bad', 'bad-id')
        assert result.complexity == 'error'


# ── Auto-Answer Tests ───────────────────────────────────────────────────

class TestAutoAnswer:
    """Tests for auto-answerable question matching."""

    def test_how_did_you_hear(self):
        assert _get_auto_answer('How did you hear about this role?') == 'Job Board'

    def test_work_authorization(self):
        assert _get_auto_answer('Are you authorized to work in the U.S.?') == 'Yes'

    def test_sponsorship(self):
        assert _get_auto_answer('Will you require visa sponsorship?') == 'No'

    def test_gender_returns_none(self):
        assert _get_auto_answer('Gender') is None

    def test_unrecognized_returns_no_match(self):
        result = _get_auto_answer('What is your favorite color?')
        assert result is _NO_MATCH


# ── Dispatch Tests ──────────────────────────────────────────────────────

class TestProbeDispatch:
    """Tests for the probe_form dispatch function."""

    def test_unsupported_provider(self):
        result = probe_form('workday', 'acme', '123')
        assert result.complexity == 'unknown'
        assert 'Unsupported' in result.error
