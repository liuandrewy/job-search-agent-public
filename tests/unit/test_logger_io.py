"""Tests for src.apply.logger_io — session state and log file I/O."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path

import pytest

from src.apply.logger_io import (
    load_session_state,
    write_session_state,
    update_session_state,
    append_apply_log,
    append_skip_log,
    append_validator_log,
    append_free_response_log,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _valid_state() -> dict:
    """Return a minimal well-formed session state."""
    return {
        'session_date': '2026-04-03',
        'queue_source': 'test',
        'last_processed_rank': 5,
        'submitted': [
            {'rank': 1, 'company': 'Acme', 'role': 'Strategy Lead'},
        ],
        'hidden': [
            {'rank': 2, 'company': 'BadCorp', 'reason': 'Domain mismatch -- wrong function'},
        ],
        'manual_pile': [],
        'skipped': [],
    }


def _job(**overrides) -> dict:
    base = {
        'title': 'Chief of Staff',
        'company_name': 'TestCo',
        'company_id': 'uuid-test-1',
        'location': 'Austin, TX',
        '_location_bucket': 'austin',
        '_coverage': 75,
        'salary_min': 180_000,
        'salary_max': 220_000,
        '_ats_provider': 'greenhouse',
        '_rank': 3,
    }
    base.update(overrides)
    return base


@pytest.fixture
def work_dir():
    """Create a temp directory that works on Windows (avoids tmp_path PermissionError)."""
    d = tempfile.mkdtemp(prefix='logger_io_test_')
    yield Path(d)
    shutil.rmtree(d, ignore_errors=True)


# ---------------------------------------------------------------------------
# 1. Session state I/O
# ---------------------------------------------------------------------------


class TestLoadSessionState:
    def test_load_existing_file(self, work_dir):
        state = _valid_state()
        p = work_dir / '_session_state.json'
        p.write_text(json.dumps(state), encoding='utf-8')
        loaded = load_session_state(str(p))
        assert loaded['last_processed_rank'] == 5
        assert len(loaded['submitted']) == 1

    def test_load_missing_file(self, work_dir):
        p = work_dir / 'nonexistent.json'
        loaded = load_session_state(str(p))
        assert loaded == {}

    def test_load_invalid_json(self, work_dir):
        p = work_dir / '_session_state.json'
        p.write_text('{invalid json}', encoding='utf-8')
        loaded = load_session_state(str(p))
        assert loaded == {}


class TestWriteSessionState:
    def test_write_valid_state(self, work_dir):
        state = _valid_state()
        p = work_dir / '_session_state.json'
        write_session_state(state, str(p))
        loaded = json.loads(p.read_text(encoding='utf-8'))
        assert loaded['last_processed_rank'] == 5

    def test_write_invalid_state_raises(self, work_dir):
        state = {'no_required_fields': True}
        p = work_dir / '_session_state.json'
        with pytest.raises(ValueError, match='validation failed'):
            write_session_state(state, str(p))

    def test_missing_array_raises(self, work_dir):
        state = _valid_state()
        del state['submitted']
        p = work_dir / '_session_state.json'
        with pytest.raises(ValueError, match='submitted'):
            write_session_state(state, str(p))

    def test_non_numeric_rank_raises(self, work_dir):
        state = _valid_state()
        state['last_processed_rank'] = 'five'
        p = work_dir / '_session_state.json'
        with pytest.raises(ValueError, match='numeric'):
            write_session_state(state, str(p))

    def test_short_hide_reason_raises(self, work_dir):
        state = _valid_state()
        state['hidden'] = [{'rank': 2, 'company': 'X', 'reason': 'bad'}]
        p = work_dir / '_session_state.json'
        with pytest.raises(ValueError, match='characters'):
            write_session_state(state, str(p))

    def test_dead_link_without_evidence_raises(self, work_dir):
        state = _valid_state()
        state['hidden'] = [
            {'rank': 2, 'company': 'X', 'reason': 'Dead link - page returned 404'}
        ]
        p = work_dir / '_session_state.json'
        with pytest.raises(ValueError, match='evidence'):
            write_session_state(state, str(p))

    def test_dead_link_with_evidence_passes(self, work_dir):
        state = _valid_state()
        state['hidden'] = [
            {'rank': 2, 'company': 'X', 'reason': 'Dead link - verified gone, not re-posted on LinkedIn'}
        ]
        p = work_dir / '_session_state.json'
        write_session_state(state, str(p))
        assert p.exists()

    def test_regression_rank_decrease_raises(self, work_dir):
        # Write initial state
        state = _valid_state()
        p = work_dir / '_session_state.json'
        write_session_state(state, str(p))

        # Try to write state with lower rank
        state2 = _valid_state()
        state2['last_processed_rank'] = 3
        with pytest.raises(ValueError, match='decreased'):
            write_session_state(state2, str(p))

    def test_regression_submitted_disappears_raises(self, work_dir):
        # Write initial state
        state = _valid_state()
        p = work_dir / '_session_state.json'
        write_session_state(state, str(p))

        # Try to write state with submitted entry removed
        state2 = _valid_state()
        state2['submitted'] = []
        state2['last_processed_rank'] = 10
        with pytest.raises(ValueError, match='disappeared'):
            write_session_state(state2, str(p))


# ---------------------------------------------------------------------------
# 2. update_session_state
# ---------------------------------------------------------------------------


class TestUpdateSessionState:
    def test_submitted_entry(self):
        state = _valid_state()
        job = _job()
        update_session_state(state, job, 'submitted', '', 6)
        assert state['last_processed_rank'] == 6
        assert len(state['submitted']) == 2
        assert state['submitted'][-1]['company'] == 'TestCo'
        assert state['submitted'][-1]['role'] == 'Chief of Staff'

    def test_hidden_entry(self):
        state = _valid_state()
        job = _job()
        update_session_state(state, job, 'hidden', 'Salary below floor', 6)
        assert len(state['hidden']) == 2
        assert state['hidden'][-1]['reason'] == 'Salary below floor'

    def test_skipped_entry(self):
        state = _valid_state()
        job = _job()
        update_session_state(state, job, 'skipped', 'Blocked company', 6)
        assert len(state['skipped']) == 1

    def test_manual_entry(self):
        state = _valid_state()
        job = _job()
        update_session_state(state, job, 'manual', 'Unsupported ATS', 6)
        assert len(state['manual_pile']) == 1
        assert state['manual_pile'][0]['reason'] == 'Unsupported ATS'

    def test_rank_only_increases(self):
        state = _valid_state()
        state['last_processed_rank'] = 10
        update_session_state(state, _job(), 'skipped', 'test', 8)
        assert state['last_processed_rank'] == 10  # should NOT decrease

    def test_salary_in_submitted(self):
        state = _valid_state()
        job = _job(salary_max=220_000)
        update_session_state(state, job, 'submitted', '', 6)
        assert state['submitted'][-1]['salary'] == '$220,000'

    def test_no_salary_in_submitted(self):
        state = _valid_state()
        job = _job(salary_max=None)
        update_session_state(state, job, 'submitted', '', 6)
        assert state['submitted'][-1]['salary'] == 'Not posted'


# ---------------------------------------------------------------------------
# 3. Apply log append
# ---------------------------------------------------------------------------


class TestAppendApplyLog:
    def test_append_creates_row(self, work_dir, monkeypatch):
        log = work_dir / 'auto_apply_log.md'
        log.write_text('# Apply Log\n', encoding='utf-8')
        monkeypatch.setattr(
            'src.apply.logger_io.APPLY_LOG_PATH', log
        )

        job = _job()
        append_apply_log(job, 'submitted', 'Clean form')

        content = log.read_text(encoding='utf-8')
        assert '| TestCo |' in content
        assert '| Chief of Staff |' in content
        assert '| Submitted |' in content
        assert '| Yes |' in content

    def test_hidden_outcome_crm_no(self, work_dir, monkeypatch):
        log = work_dir / 'auto_apply_log.md'
        log.write_text('', encoding='utf-8')
        monkeypatch.setattr(
            'src.apply.logger_io.APPLY_LOG_PATH', log
        )

        append_apply_log(_job(), 'hidden', 'Salary below floor')
        content = log.read_text(encoding='utf-8')
        assert '| No |' in content


# ---------------------------------------------------------------------------
# 4. Skip log append
# ---------------------------------------------------------------------------


class TestAppendSkipLog:
    def test_salary_rule_label(self, work_dir, monkeypatch):
        log = work_dir / 'skip_log.md'
        log.write_text('', encoding='utf-8')
        monkeypatch.setattr(
            'src.apply.logger_io.SKIP_LOG_PATH', log
        )

        append_skip_log(_job(), 'hidden', 'Salary $160K below $180K floor')
        content = log.read_text(encoding='utf-8')
        assert '| Salary |' in content

    def test_title_prefilter_rule_label(self, work_dir, monkeypatch):
        log = work_dir / 'skip_log.md'
        log.write_text('', encoding='utf-8')
        monkeypatch.setattr(
            'src.apply.logger_io.SKIP_LOG_PATH', log
        )

        append_skip_log(_job(), 'hidden', 'FP&A title (auto-hide)')
        content = log.read_text(encoding='utf-8')
        assert '| Title pre-filter |' in content

    def test_domain_mismatch_rule_label(self, work_dir, monkeypatch):
        log = work_dir / 'skip_log.md'
        log.write_text('', encoding='utf-8')
        monkeypatch.setattr(
            'src.apply.logger_io.SKIP_LOG_PATH', log
        )

        append_skip_log(_job(), 'hidden', 'Domain mismatch: ERP/NetSuite')
        content = log.read_text(encoding='utf-8')
        assert '| Domain mismatch |' in content


# ---------------------------------------------------------------------------
# 5. Validator log append
# ---------------------------------------------------------------------------


class TestAppendValidatorLog:
    def test_pass_format(self, work_dir, monkeypatch):
        log = work_dir / 'validator_log.md'
        log.write_text('# Validator Log\n', encoding='utf-8')
        monkeypatch.setattr(
            'src.apply.logger_io.VALIDATOR_LOG_PATH', log
        )

        append_validator_log(
            _job(),
            {'passed': True, 'fields_checked': 8, 'issues': []},
        )
        content = log.read_text(encoding='utf-8')
        assert '### TestCo' in content
        assert 'PASS' in content
        assert '8 fields' in content

    def test_block_with_issues(self, work_dir, monkeypatch):
        log = work_dir / 'validator_log.md'
        log.write_text('', encoding='utf-8')
        monkeypatch.setattr(
            'src.apply.logger_io.VALIDATOR_LOG_PATH', log
        )

        append_validator_log(
            _job(),
            {
                'passed': False,
                'fields_checked': 5,
                'issues': [
                    {'category': 'identity', 'message': 'Wrong name'},
                    {'category': 'zip', 'message': 'Wrong zip'},
                ],
            },
        )
        content = log.read_text(encoding='utf-8')
        assert 'BLOCK' in content
        assert 'Wrong name' in content
        assert 'Wrong zip' in content


# ---------------------------------------------------------------------------
# 6. Free-response log append
# ---------------------------------------------------------------------------


class TestAppendFreeResponseLog:
    def test_essay_qa_format(self, work_dir, monkeypatch):
        log = work_dir / 'free_response_log.md'
        log.write_text('# Free Response Log\n', encoding='utf-8')
        monkeypatch.setattr(
            'src.apply.logger_io.FREE_RESPONSE_LOG_PATH', log
        )

        essay_qa = [
            {
                'question': 'Why do you want to work here?',
                'required': True,
                'status': 'Answered',
                'source': 'LLM draft',
                'answer': 'Because the mission resonates.',
            },
        ]
        job = _job()
        job['_outcome'] = 'submitted'

        append_free_response_log(job, essay_qa)

        content = log.read_text(encoding='utf-8')
        assert '## TestCo' in content
        assert '**"Why do you want to work here?"**' in content
        assert '(required)' in content
        assert 'Because the mission resonates.' in content

    def test_empty_essay_qa_no_write(self, work_dir, monkeypatch):
        log = work_dir / 'free_response_log.md'
        log.write_text('# Log\n', encoding='utf-8')
        monkeypatch.setattr(
            'src.apply.logger_io.FREE_RESPONSE_LOG_PATH', log
        )

        append_free_response_log(_job(), [])
        content = log.read_text(encoding='utf-8')
        assert content == '# Log\n'  # Unchanged

    def test_none_essay_qa_no_write(self, work_dir, monkeypatch):
        log = work_dir / 'free_response_log.md'
        log.write_text('# Log\n', encoding='utf-8')
        monkeypatch.setattr(
            'src.apply.logger_io.FREE_RESPONSE_LOG_PATH', log
        )

        append_free_response_log(_job(), None)
        content = log.read_text(encoding='utf-8')
        assert content == '# Log\n'
