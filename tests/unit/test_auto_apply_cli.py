"""Unit tests for scripts.auto_apply CLI argument behavior."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from scripts import auto_apply


def _make_profile():
    return SimpleNamespace(
        full_name='Test User',
        email='test@example.com',
        resume_path=__file__,
        linkedin_url='https://linkedin.com/in/test',
    )


def _run_main_and_get_fetch_mock(cli_args):
    fake_db = MagicMock()
    fetch_mock = MagicMock(return_value=[])

    with patch.object(auto_apply, 'SupabaseClient', return_value=fake_db):
        with patch.object(auto_apply, 'load_profile', return_value=_make_profile()):
            with patch.object(auto_apply, 'fetch_eligible_jobs', fetch_mock):
                with patch.object(auto_apply.sys, 'argv', ['auto_apply.py', *cli_args]):
                    auto_apply.main()

    return fetch_mock


def test_min_judge_score_defaults_to_good_fit():
    """--min-judge-score defaults to good_fit."""
    fetch_mock = _run_main_and_get_fetch_mock([])
    kwargs = fetch_mock.call_args.kwargs
    assert kwargs['min_judge_verdict'] == 'good_fit'


def test_min_judge_score_accepts_strong_fit():
    """--min-judge-score strong_fit is accepted and forwarded."""
    fetch_mock = _run_main_and_get_fetch_mock(['--min-judge-score', 'strong_fit'])
    kwargs = fetch_mock.call_args.kwargs
    assert kwargs['min_judge_verdict'] == 'strong_fit'


def test_location_flag_splits_comma_separated_values():
    """--location parses into a trimmed list of location buckets."""
    fetch_mock = _run_main_and_get_fetch_mock(['--location', 'sf_ny, remote, austin'])
    kwargs = fetch_mock.call_args.kwargs
    assert kwargs['location_buckets'] == ['sf_ny', 'remote', 'austin']


def test_provider_defaults_to_greenhouse():
    """Default provider filter is greenhouse."""
    fetch_mock = _run_main_and_get_fetch_mock([])
    kwargs = fetch_mock.call_args.kwargs
    assert kwargs['provider_filter'] == 'greenhouse'


def test_location_buckets_none_when_location_not_provided():
    """location_buckets is None when --location is omitted."""
    fetch_mock = _run_main_and_get_fetch_mock([])
    kwargs = fetch_mock.call_args.kwargs
    assert kwargs['location_buckets'] is None


def test_new_flags_forwarded_to_fetch_eligible_jobs():
    """New v2 CLI flags are forwarded to fetch_eligible_jobs call."""
    fetch_mock = _run_main_and_get_fetch_mock([
        '--min-judge-score', 'strong_fit',
        '--location', 'sf_ny,remote',
    ])
    kwargs = fetch_mock.call_args.kwargs
    assert kwargs['min_judge_verdict'] == 'strong_fit'
    assert kwargs['location_buckets'] == ['sf_ny', 'remote']
