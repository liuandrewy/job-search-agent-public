"""Integration tests for the Path B orchestrator in dry-run mode.

These test the orchestrator's ability to:
1. Load a queue from DB (mocked)
2. Run pre-filter on each job
3. Log outcomes correctly
4. Write session state correctly
5. Handle resume from saved state
6. Handle compaction at threshold
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from src.apply.orchestrator import _run_inner, COMPACTION_THRESHOLD


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _fake_job(
    title: str = 'Strategy & Operations Lead',
    company_name: str = 'Acme Corp',
    company_id: str = 'uuid-acme-001',
    source: str = 'greenhouse_api',
    ats_provider: str = 'greenhouse',
    location: str = 'Austin, TX',
    location_bucket: str = 'austin',
    coverage: float = 80,
    salary_min: int = 180_000,
    salary_max: int = 220_000,
    description_full: str = 'Lead strategy and operations.',
    **extra,
) -> dict:
    """Return a job dict that looks like fetch_eligible_jobs output."""
    base = {
        'id': f'uuid-job-{company_name.lower().replace(" ", "-")}',
        'title': title,
        'company_name': company_name,
        'company_id': company_id,
        'canonical_url': f'https://boards.greenhouse.io/{company_name.lower()}/jobs/123',
        'outbound_url': None,
        'source': source,
        'external_id': '123',
        'last_seen_at': '2026-04-01T00:00:00Z',
        'location': location,
        'description_full': description_full,
        'salary_min': salary_min,
        'salary_max': salary_max,
        '_ats_provider': ats_provider,
        '_ats_token': company_name.lower(),
        '_ats_job_id': '123',
        '_coverage': coverage,
        '_location_bucket': location_bucket,
        '_judge_verdict': '',
        '_judge_adj_coverage': None,
    }
    base.update(extra)
    return base


def _make_args(**overrides) -> argparse.Namespace:
    """Create a fake argparse.Namespace matching what orchestrator expects."""
    defaults = {
        'execute': False,
        'resume': False,
        'limit': 50,
        'location': ['austin', 'remote', 'sf', 'ny', 'chi_atl'],
        'dry_run': True,
        'dry_submit': False,
    }
    defaults.update(overrides)
    return argparse.Namespace(**defaults)


@pytest.fixture
def work_dir():
    """Create a temp directory for session state and log files."""
    d = tempfile.mkdtemp(prefix='orch_test_')
    yield Path(d)
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture
def patch_io(work_dir, monkeypatch):
    """Patch all logger_io file paths to temp directory and return paths."""
    state_path = work_dir / '_session_state.json'
    apply_log = work_dir / 'auto_apply_log.md'
    skip_log = work_dir / 'auto_apply_skip_log.md'

    # Create empty log files
    apply_log.write_text('# Apply Log\n', encoding='utf-8')
    skip_log.write_text('# Skip Log\n', encoding='utf-8')

    monkeypatch.setattr(
        'src.apply.logger_io.DEFAULT_SESSION_STATE_PATH', state_path
    )
    monkeypatch.setattr(
        'src.apply.logger_io.APPLY_LOG_PATH', apply_log
    )
    monkeypatch.setattr(
        'src.apply.logger_io.SKIP_LOG_PATH', skip_log
    )

    return {
        'state_path': state_path,
        'apply_log': apply_log,
        'skip_log': skip_log,
    }


# ---------------------------------------------------------------------------
# 1. Dry-run processes full queue
# ---------------------------------------------------------------------------


class TestDryRunProcessesQueue:
    def test_three_jobs_all_logged(self, patch_io):
        """3 fake jobs (greenhouse, discovery_sprint, ashby) all process in dry-run."""
        queue = [
            _fake_job(company_name='AlphaInc', source='greenhouse_api',
                      ats_provider='greenhouse', company_id='uuid-alpha'),
            _fake_job(company_name='BetaCo', source='discovery_sprint',
                      ats_provider='lever', company_id='uuid-beta'),
            _fake_job(company_name='GammaCorp', source='ashby_api',
                      ats_provider='ashby', company_id='uuid-gamma'),
        ]

        mock_fetch = MagicMock(return_value=queue)
        mock_applied = MagicMock(return_value=set())
        mock_db = MagicMock()

        state: dict = {}

        async def run_test():
            with patch('src.apply.job_selector.fetch_eligible_jobs', mock_fetch), \
                 patch('src.apply.job_selector._fetch_applied_company_ids', mock_applied), \
                 patch('src.storage.supabase_client.SupabaseClient', return_value=mock_db):
                args = _make_args(limit=50)
                await _run_inner(args, state, lambda: False)

        asyncio.run(run_test())

        # Verify session state was written
        state_path = patch_io['state_path']
        assert state_path.exists()
        saved = json.loads(state_path.read_text(encoding='utf-8'))

        # All 3 jobs should be logged as skipped (dry-run passes prefilter -> skipped)
        total_logged = (
            len(saved.get('submitted', []))
            + len(saved.get('hidden', []))
            + len(saved.get('skipped', []))
            + len(saved.get('manual_pile', []))
        )
        assert total_logged == 3, f'Expected 3 logged entries, got {total_logged}: {saved}'
        assert saved['last_processed_rank'] == 3

        # Verify apply log has 3 entries
        apply_content = patch_io['apply_log'].read_text(encoding='utf-8')
        assert apply_content.count('AlphaInc') == 1
        assert apply_content.count('BetaCo') == 1
        assert apply_content.count('GammaCorp') == 1


# ---------------------------------------------------------------------------
# 2. Prefilter hides talent pool
# ---------------------------------------------------------------------------


class TestPrefilterHidesTalentPool:
    def test_general_interest_hidden(self, patch_io):
        queue = [
            _fake_job(title='General Interest', company_name='TalentPoolCo',
                      company_id='uuid-tp'),
        ]

        mock_fetch = MagicMock(return_value=queue)
        mock_applied = MagicMock(return_value=set())
        mock_db = MagicMock()

        state: dict = {}

        async def run_test():
            with patch('src.apply.job_selector.fetch_eligible_jobs', mock_fetch), \
                 patch('src.apply.job_selector._fetch_applied_company_ids', mock_applied), \
                 patch('src.storage.supabase_client.SupabaseClient', return_value=mock_db):
                args = _make_args()
                await _run_inner(args, state, lambda: False)

        asyncio.run(run_test())

        state_path = patch_io['state_path']
        saved = json.loads(state_path.read_text(encoding='utf-8'))
        assert len(saved.get('hidden', [])) == 1
        assert 'Talent pool' in saved['hidden'][0]['reason']


# ---------------------------------------------------------------------------
# 3. Prefilter routes unsupported ATS to manual
# ---------------------------------------------------------------------------


class TestPrefilterRoutesUnsupportedATS:
    def test_workday_manual_pile(self, patch_io):
        queue = [
            _fake_job(company_name='WorkdayCo', ats_provider='workday',
                      company_id='uuid-wd'),
        ]

        mock_fetch = MagicMock(return_value=queue)
        mock_applied = MagicMock(return_value=set())
        mock_db = MagicMock()

        state: dict = {}

        async def run_test():
            with patch('src.apply.job_selector.fetch_eligible_jobs', mock_fetch), \
                 patch('src.apply.job_selector._fetch_applied_company_ids', mock_applied), \
                 patch('src.storage.supabase_client.SupabaseClient', return_value=mock_db):
                args = _make_args()
                await _run_inner(args, state, lambda: False)

        asyncio.run(run_test())

        state_path = patch_io['state_path']
        saved = json.loads(state_path.read_text(encoding='utf-8'))
        assert len(saved.get('manual_pile', [])) == 1
        assert 'workday' in saved['manual_pile'][0]['reason'].lower()


# ---------------------------------------------------------------------------
# 4. Prefilter salary below floor
# ---------------------------------------------------------------------------


class TestPrefilterSalaryBelowFloor:
    def test_austin_below_floor_hidden(self, patch_io):
        queue = [
            _fake_job(company_name='CheapCo', salary_max=150_000,
                      location_bucket='austin', company_id='uuid-cheap'),
        ]

        mock_fetch = MagicMock(return_value=queue)
        mock_applied = MagicMock(return_value=set())
        mock_db = MagicMock()

        state: dict = {}

        async def run_test():
            with patch('src.apply.job_selector.fetch_eligible_jobs', mock_fetch), \
                 patch('src.apply.job_selector._fetch_applied_company_ids', mock_applied), \
                 patch('src.storage.supabase_client.SupabaseClient', return_value=mock_db):
                args = _make_args()
                await _run_inner(args, state, lambda: False)

        asyncio.run(run_test())

        state_path = patch_io['state_path']
        saved = json.loads(state_path.read_text(encoding='utf-8'))
        assert len(saved.get('hidden', [])) == 1
        assert '180,000' in saved['hidden'][0]['reason']


# ---------------------------------------------------------------------------
# 5. Resume continues from rank
# ---------------------------------------------------------------------------


class TestResumeContinuesFromRank:
    def test_resume_starts_from_rank_3(self, patch_io):
        """Create session state with last_processed_rank=2, resume should start at 3."""
        # Write initial session state
        initial_state = {
            'session_date': '2026-04-03',
            'queue_source': 'test',
            'last_processed_rank': 2,
            'submitted': [],
            'hidden': [],
            'manual_pile': [],
            'skipped': [
                {'rank': 1, 'company': 'SkippedA', 'reason': 'Dry-run mode (pre-filter passed)'},
                {'rank': 2, 'company': 'SkippedB', 'reason': 'Dry-run mode (pre-filter passed)'},
            ],
        }
        state_path = patch_io['state_path']
        state_path.write_text(json.dumps(initial_state), encoding='utf-8')

        queue = [
            _fake_job(company_name='First', company_id='uuid-first'),
            _fake_job(company_name='Second', company_id='uuid-second'),
            _fake_job(company_name='Third', company_id='uuid-third'),
            _fake_job(company_name='Fourth', company_id='uuid-fourth'),
        ]

        mock_fetch = MagicMock(return_value=queue)
        mock_applied = MagicMock(return_value=set())
        mock_db = MagicMock()

        async def run_test():
            with patch('src.apply.job_selector.fetch_eligible_jobs', mock_fetch), \
                 patch('src.apply.job_selector._fetch_applied_company_ids', mock_applied), \
                 patch('src.storage.supabase_client.SupabaseClient', return_value=mock_db):
                args = _make_args(resume=True)
                state: dict = {}
                await _run_inner(args, state, lambda: False)
                return state

        state = asyncio.run(run_test())

        saved = json.loads(state_path.read_text(encoding='utf-8'))

        # Should have processed jobs at rank 3 and 4 (skipping 1, 2)
        # The resumed state should preserve previous entries plus new ones
        assert saved['last_processed_rank'] >= 3

        # Ranks 1 and 2 from initial state should still be present
        all_entries = (
            saved.get('submitted', [])
            + saved.get('hidden', [])
            + saved.get('skipped', [])
            + saved.get('manual_pile', [])
        )
        companies = {e.get('company') for e in all_entries}
        # Third and Fourth should be in the results (rank 3 and 4)
        assert 'Third' in companies, f'Third not found in {companies}'
        assert 'Fourth' in companies, f'Fourth not found in {companies}'


# ---------------------------------------------------------------------------
# 6. Compaction at threshold
# ---------------------------------------------------------------------------


class TestCompactionAtThreshold:
    def test_compaction_stops_at_threshold(self, patch_io, monkeypatch):
        """With COMPACTION_THRESHOLD=3, only 3 jobs should be processed."""
        monkeypatch.setattr('src.apply.orchestrator.COMPACTION_THRESHOLD', 3)

        queue = [
            _fake_job(company_name=f'Company{i}', company_id=f'uuid-c{i}')
            for i in range(5)
        ]

        mock_fetch = MagicMock(return_value=queue)
        mock_applied = MagicMock(return_value=set())
        mock_db = MagicMock()

        state: dict = {}

        async def run_test():
            with patch('src.apply.job_selector.fetch_eligible_jobs', mock_fetch), \
                 patch('src.apply.job_selector._fetch_applied_company_ids', mock_applied), \
                 patch('src.storage.supabase_client.SupabaseClient', return_value=mock_db):
                args = _make_args(limit=50)
                await _run_inner(args, state, lambda: False)

        asyncio.run(run_test())

        state_path = patch_io['state_path']
        saved = json.loads(state_path.read_text(encoding='utf-8'))

        total_logged = (
            len(saved.get('submitted', []))
            + len(saved.get('hidden', []))
            + len(saved.get('skipped', []))
            + len(saved.get('manual_pile', []))
        )
        assert total_logged == 3, f'Expected 3 (compaction threshold), got {total_logged}'
        assert saved['last_processed_rank'] == 3
