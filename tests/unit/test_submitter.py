"""Unit tests for src.apply.submitter."""

import json
import os
import tempfile
from unittest.mock import patch, MagicMock, mock_open

import pytest

from src.apply.submitter import submit_application, _submit_greenhouse, _submit_lever
from src.apply.profile import ApplicantProfile

# Use TEMP env var to avoid Windows permission issues with pytest tmp_path
_TEMP_DIR = os.environ.get('TEMP', tempfile.gettempdir())


@pytest.fixture
def profile():
    """Create a test profile with a temporary resume file."""
    fd, resume_path = tempfile.mkstemp(suffix='.pdf', prefix='test_resume_', dir=_TEMP_DIR)
    os.write(fd, b"%PDF-1.4 fake resume content")
    os.close(fd)
    yield ApplicantProfile(
        first_name='Andrew',
        last_name='Liu',
        email='test@example.com',
        phone='555-0100',
        linkedin_url='https://linkedin.com/in/testuser',
        current_company='TestCorp',
        resume_path=resume_path,
    )
    try:
        os.unlink(resume_path)
    except OSError:
        pass


# ── Greenhouse Tests ────────────────────────────────────────────────────

class TestGreenhouseSubmit:

    @patch('src.apply.submitter.requests.post')
    def test_success(self, mock_post, profile):
        """Successful Greenhouse submission returns success with confirmation."""
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {'id': 12345, 'candidate_id': 67890}
        mock_post.return_value = resp

        result = _submit_greenhouse('stripe', '99999', profile)
        assert result.success is True
        assert result.confirmation_id == '12345'
        assert result.status_code == 200

        # Verify request was made correctly
        mock_post.assert_called_once()
        call_kwargs = mock_post.call_args
        assert 'stripe' in call_kwargs[0][0] or 'stripe' in str(call_kwargs)
        assert '99999' in call_kwargs[0][0] or '99999' in str(call_kwargs)

    @patch('src.apply.submitter.requests.post')
    def test_auth_required_401(self, mock_post, profile):
        """401 → skip with auth_required error."""
        resp = MagicMock()
        resp.status_code = 401
        mock_post.return_value = resp

        result = _submit_greenhouse('private', '12345', profile)
        assert result.success is False
        assert 'auth_required' in result.error
        assert result.status_code == 401

    @patch('src.apply.submitter.requests.post')
    def test_auth_required_403(self, mock_post, profile):
        """403 → skip with auth_required error."""
        resp = MagicMock()
        resp.status_code = 403
        mock_post.return_value = resp

        result = _submit_greenhouse('private', '12345', profile)
        assert result.success is False
        assert 'auth_required' in result.error

    @patch('src.apply.submitter.requests.post')
    def test_422_validation_error(self, mock_post, profile):
        """422 → failure with error message."""
        resp = MagicMock()
        resp.status_code = 422
        resp.json.return_value = {'message': 'Email is required'}
        resp.text = '{"message": "Email is required"}'
        mock_post.return_value = resp

        result = _submit_greenhouse('acme', '12345', profile)
        assert result.success is False
        assert 'Email is required' in result.error

    @patch('src.apply.submitter.requests.post')
    def test_404(self, mock_post, profile):
        """404 → job not found."""
        resp = MagicMock()
        resp.status_code = 404
        mock_post.return_value = resp

        result = _submit_greenhouse('acme', 'bad_id', profile)
        assert result.success is False
        assert '404' in result.error

    def test_resume_not_found(self):
        """Missing resume file → clear error."""
        bad_profile = ApplicantProfile(
            first_name='Test', last_name='User', email='t@t.com',
            phone='', linkedin_url='', current_company='',
            resume_path='/nonexistent/resume.pdf',
        )
        result = _submit_greenhouse('acme', '12345', bad_profile)
        assert result.success is False
        assert 'Resume not found' in result.error

    @patch('src.apply.submitter.requests.post')
    def test_timeout(self, mock_post, profile):
        """Request timeout → error."""
        import requests
        mock_post.side_effect = requests.Timeout('timeout')

        result = _submit_greenhouse('acme', '12345', profile)
        assert result.success is False
        assert 'Timeout' in result.error

    @patch('src.apply.submitter.requests.post')
    def test_auto_answers_included(self, mock_post, profile):
        """Auto-answerable questions are included in submission."""
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {'id': 999}
        mock_post.return_value = resp

        auto_answers = {'question_12345': 'Job Board', 'question_67890': 'Yes'}
        result = _submit_greenhouse('stripe', '99999', profile, auto_answers)
        assert result.success is True

        # Verify auto-answer fields were sent
        call_kwargs = mock_post.call_args
        sent_data = call_kwargs.kwargs.get('data', {}) if call_kwargs.kwargs else call_kwargs[1].get('data', {})
        assert sent_data.get('question_12345') == 'Job Board'
        assert sent_data.get('question_67890') == 'Yes'


# ── Lever Tests ─────────────────────────────────────────────────────────

class TestLeverSubmit:

    @patch('src.apply.submitter.requests.post')
    def test_success(self, mock_post, profile):
        """Successful Lever submission (ok=true)."""
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {'ok': True, 'applicationId': 'lever-abc-123'}
        mock_post.return_value = resp

        result = _submit_lever('netflix', 'post-uuid', profile)
        assert result.success is True
        assert result.confirmation_id == 'lever-abc-123'

        # Verify /apply suffix in URL
        call_url = mock_post.call_args[0][0]
        assert call_url.endswith('/apply')
        assert 'netflix' in call_url
        assert 'post-uuid' in call_url

    @patch('src.apply.submitter.requests.post')
    def test_ok_false(self, mock_post, profile):
        """Lever returns 200 with ok=false → failure."""
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {'ok': False, 'error': 'Missing required fields'}
        mock_post.return_value = resp

        result = _submit_lever('acme', 'post-uuid', profile)
        assert result.success is False
        assert 'Missing required fields' in result.error

    @patch('src.apply.submitter.requests.post')
    def test_404(self, mock_post, profile):
        """404 → posting not found."""
        resp = MagicMock()
        resp.status_code = 404
        mock_post.return_value = resp

        result = _submit_lever('acme', 'bad-id', profile)
        assert result.success is False
        assert '404' in result.error


# ── Dispatch Tests ──────────────────────────────────────────────────────

class TestSubmitDispatch:

    def test_unsupported_provider(self, profile):
        """Unsupported provider → failure."""
        result = submit_application('workday', 'acme', '123', profile)
        assert result.success is False
        assert 'Unsupported' in result.error
