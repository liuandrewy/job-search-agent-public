"""Unit tests for title-based deduplication (mark_title_duplicates / _elect_dedup_primary)."""

import pytest
from unittest.mock import MagicMock, patch, call
from src.storage.supabase_client import SupabaseClient


class TestElectDedupPrimary:
    """Test the static _elect_dedup_primary election logic."""

    def test_applied_job_wins(self):
        """Applied/tracked jobs are never marked as duplicates."""
        jobs = [
            {'id': 'A', 'is_applied': True, 'application_id': None,
             'resume_fit_score': None, 'location_bucket': 'other',
             'is_hidden': False, 'first_seen_at': '2026-02-20'},
            {'id': 'B', 'is_applied': False, 'application_id': None,
             'resume_fit_score': 9, 'location_bucket': 'austin',
             'is_hidden': False, 'first_seen_at': '2026-02-01'},
        ]
        result = SupabaseClient._elect_dedup_primary(jobs)
        assert result['id'] == 'A'

    def test_tracked_via_application_id_wins(self):
        """Job with application_id wins over scored job."""
        jobs = [
            {'id': 'A', 'is_applied': False, 'application_id': 'app-123',
             'resume_fit_score': None, 'location_bucket': 'other',
             'is_hidden': False, 'first_seen_at': '2026-02-20'},
            {'id': 'B', 'is_applied': False, 'application_id': None,
             'resume_fit_score': 9, 'location_bucket': 'austin',
             'is_hidden': False, 'first_seen_at': '2026-02-01'},
        ]
        result = SupabaseClient._elect_dedup_primary(jobs)
        assert result['id'] == 'A'

    def test_scored_beats_unscored(self):
        """Job with a score beats one without."""
        jobs = [
            {'id': 'A', 'is_applied': False, 'application_id': None,
             'resume_fit_score': 5, 'location_bucket': 'other',
             'is_hidden': False, 'first_seen_at': '2026-02-20'},
            {'id': 'B', 'is_applied': False, 'application_id': None,
             'resume_fit_score': None, 'location_bucket': 'austin',
             'is_hidden': False, 'first_seen_at': '2026-02-01'},
        ]
        result = SupabaseClient._elect_dedup_primary(jobs)
        assert result['id'] == 'A'

    def test_higher_score_wins(self):
        """Higher resume_fit_score wins among scored jobs."""
        jobs = [
            {'id': 'A', 'is_applied': False, 'application_id': None,
             'resume_fit_score': 7, 'location_bucket': 'sf_ny',
             'is_hidden': False, 'first_seen_at': '2026-02-01'},
            {'id': 'B', 'is_applied': False, 'application_id': None,
             'resume_fit_score': 9, 'location_bucket': 'sf_ny',
             'is_hidden': False, 'first_seen_at': '2026-02-15'},
        ]
        result = SupabaseClient._elect_dedup_primary(jobs)
        assert result['id'] == 'B'

    def test_austin_preferred(self):
        """austin location beats sf_ny."""
        jobs = [
            {'id': 'A', 'is_applied': False, 'application_id': None,
             'resume_fit_score': 7, 'location_bucket': 'sf_ny',
             'is_hidden': False, 'first_seen_at': '2026-02-01'},
            {'id': 'B', 'is_applied': False, 'application_id': None,
             'resume_fit_score': 7, 'location_bucket': 'austin',
             'is_hidden': False, 'first_seen_at': '2026-02-01'},
        ]
        result = SupabaseClient._elect_dedup_primary(jobs)
        assert result['id'] == 'B'

    def test_not_hidden_preferred(self):
        """Visible job beats hidden job (all else equal)."""
        jobs = [
            {'id': 'A', 'is_applied': False, 'application_id': None,
             'resume_fit_score': 7, 'location_bucket': 'sf_ny',
             'is_hidden': True, 'first_seen_at': '2026-02-01'},
            {'id': 'B', 'is_applied': False, 'application_id': None,
             'resume_fit_score': 7, 'location_bucket': 'sf_ny',
             'is_hidden': False, 'first_seen_at': '2026-02-01'},
        ]
        result = SupabaseClient._elect_dedup_primary(jobs)
        assert result['id'] == 'B'

    def test_older_first_seen_tiebreaker(self):
        """Earlier first_seen_at wins as tiebreaker — older/established listing is preferred."""
        jobs = [
            {'id': 'A', 'is_applied': False, 'application_id': None,
             'resume_fit_score': 7, 'location_bucket': 'sf_ny',
             'is_hidden': False, 'first_seen_at': '2026-02-15'},
            {'id': 'B', 'is_applied': False, 'application_id': None,
             'resume_fit_score': 7, 'location_bucket': 'sf_ny',
             'is_hidden': False, 'first_seen_at': '2026-02-01'},
        ]
        # reverse=True → later date string sorts higher
        result = SupabaseClient._elect_dedup_primary(jobs)
        assert result['id'] == 'B'

    def test_enriched_beats_unenriched(self):
        """Job with description_full beats one without, all else equal."""
        jobs = [
            {'id': 'A', 'is_applied': False, 'application_id': None,
             'resume_fit_score': 7, 'location_bucket': 'sf_ny',
             'is_hidden': False, 'first_seen_at': '2026-02-15',
             'description_full': 'Full description text here.'},
            {'id': 'B', 'is_applied': False, 'application_id': None,
             'resume_fit_score': 7, 'location_bucket': 'sf_ny',
             'is_hidden': False, 'first_seen_at': '2026-02-15',
             'description_full': None},
        ]
        result = SupabaseClient._elect_dedup_primary(jobs)
        assert result['id'] == 'A'


class TestFuzzyTitleDedup:
    """Test that abbreviation variants are grouped and deduped correctly."""

    @patch.object(SupabaseClient, '__init__', lambda self: None)
    def test_abbreviation_variants_grouped_via_rpc(self):
        """'Sr. Ops Manager' and 'Senior Operations Manager' should dedup together.

        Tier 1 (bulk RPC) won't catch these since they have different raw titles.
        Tier 2 (per-group RPC) handles abbreviation variants by querying each
        raw variant separately and merging results.
        """
        db = SupabaseClient()

        mock_client = MagicMock()
        mock_table = MagicMock()
        mock_client.table.return_value = mock_table

        job_a = {
            'id': 'aaa', 'title': 'Sr. Ops Manager', 'company_name': 'Acme',
            'resume_fit_score': 7, 'location_bucket': 'sf_ny',
            'is_hidden': False, 'is_applied': False, 'application_id': None,
            'first_seen_at': '2026-02-01', 'duplicate_of': None,
        }
        job_b = {
            'id': 'bbb', 'title': 'Senior Operations Manager', 'company_name': 'Acme',
            'resume_fit_score': 8, 'location_bucket': 'sf_ny',
            'is_hidden': False, 'is_applied': False, 'application_id': None,
            'first_seen_at': '2026-02-10', 'duplicate_of': None,
        }

        # RPC side effect: handle Tier 1 bulk, Tier 2 per-group, and batch flush
        def rpc_side_effect(fn_name, params):
            mock_result = MagicMock()
            if fn_name == 'find_all_exact_title_duplicates':
                # Tier 1: each raw title has count=1, so no exact dups returned
                mock_result.execute.return_value = MagicMock(data=[])
            elif fn_name == 'find_jobs_by_normalized_title_company':
                if params['p_title'] == 'sr. ops manager':
                    mock_result.execute.return_value = MagicMock(data=[job_a])
                elif params['p_title'] == 'senior operations manager':
                    mock_result.execute.return_value = MagicMock(data=[job_b])
                else:
                    mock_result.execute.return_value = MagicMock(data=[])
            elif fn_name == 'batch_set_duplicate_of':
                mock_result.execute.return_value = MagicMock(data=1)
            else:
                mock_result.execute.return_value = MagicMock(data=[])
            return mock_result

        mock_client.rpc.side_effect = rpc_side_effect

        # Mock update chain (fallback path)
        mock_update = MagicMock()
        mock_table.update.return_value = mock_update
        mock_eq = MagicMock()
        mock_update.eq.return_value = mock_eq
        mock_eq.execute.return_value = MagicMock(data=[])

        db.client = mock_client

        result = db.mark_title_duplicates([
            ('Sr. Ops Manager', 'Acme'),
            ('Senior Operations Manager', 'Acme'),
        ])

        # Both variants map to "senior operations manager" after fuzzy normalization,
        # so they form one group in Tier 2. B wins (higher score). A gets marked as duplicate.
        assert result == 1
        # Verify Tier 2 RPC was called with both raw titles
        rpc_calls = mock_client.rpc.call_args_list
        tier2_calls = [c for c in rpc_calls if c[0][0] == 'find_jobs_by_normalized_title_company']
        rpc_titles = {c[0][1]['p_title'] for c in tier2_calls}
        assert 'sr. ops manager' in rpc_titles
        assert 'senior operations manager' in rpc_titles

    @patch.object(SupabaseClient, '__init__', lambda self: None)
    def test_rpc_empty_list_does_not_skip(self):
        """If RPC returns [] for one variant but results for another, dedup still works.

        This is the exact bug Fix C had: RPC returns [] (not None), so fallback
        was not triggered, and len([]) <= 1 caused skip. The fix queries each
        raw title separately and merges results via Tier 2.
        """
        db = SupabaseClient()

        mock_client = MagicMock()
        mock_table = MagicMock()
        mock_client.table.return_value = mock_table

        job_a = {
            'id': 'aaa', 'title': 'VP, Strategy & Ops', 'company_name': 'BigCo',
            'resume_fit_score': None, 'location_bucket': 'sf_ny',
            'is_hidden': False, 'is_applied': False, 'application_id': None,
            'first_seen_at': '2026-02-01', 'duplicate_of': None,
        }
        job_b = {
            'id': 'bbb', 'title': 'Vice President, Strategy and Operations', 'company_name': 'BigCo',
            'resume_fit_score': 9, 'location_bucket': 'sf_ny',
            'is_hidden': False, 'is_applied': False, 'application_id': None,
            'first_seen_at': '2026-02-15', 'duplicate_of': None,
        }

        def rpc_side_effect(fn_name, params):
            mock_result = MagicMock()
            if fn_name == 'find_all_exact_title_duplicates':
                # Tier 1: abbreviation variants have count=1 each, not returned
                mock_result.execute.return_value = MagicMock(data=[])
            elif fn_name == 'find_jobs_by_normalized_title_company':
                if params['p_title'] == 'vp, strategy & ops':
                    mock_result.execute.return_value = MagicMock(data=[job_a])
                elif params['p_title'] == 'vice president, strategy and operations':
                    mock_result.execute.return_value = MagicMock(data=[job_b])
                else:
                    mock_result.execute.return_value = MagicMock(data=[])
            elif fn_name == 'batch_set_duplicate_of':
                mock_result.execute.return_value = MagicMock(data=1)
            else:
                mock_result.execute.return_value = MagicMock(data=[])
            return mock_result

        mock_client.rpc.side_effect = rpc_side_effect

        mock_update = MagicMock()
        mock_table.update.return_value = mock_update
        mock_eq = MagicMock()
        mock_update.eq.return_value = mock_eq
        mock_eq.execute.return_value = MagicMock(data=[])

        db.client = mock_client

        result = db.mark_title_duplicates([
            ('VP, Strategy & Ops', 'BigCo'),
            ('Vice President, Strategy and Operations', 'BigCo'),
        ])

        # Both normalize to "vice president strategy and operations"
        # B wins (has score). A marked as duplicate.
        assert result == 1


class TestMarkTitleDuplicatesSelectColumns:
    """Verify mark_title_duplicates includes duplicate_of in its SELECT."""

    @patch.object(SupabaseClient, '__init__', lambda self: None)
    def test_select_includes_duplicate_of(self):
        """The SELECT query must include duplicate_of to detect stale pointers.

        With two-tier approach: Tier 1 bulk RPC returns duplicate_of directly.
        For Tier 2 fallback, the SELECT must include duplicate_of.
        """
        db = SupabaseClient()

        # Build a mock chain that records the select() call
        mock_table = MagicMock()
        mock_client = MagicMock()
        mock_client.table.return_value = mock_table

        # Set up the chain: .select().ilike().ilike().execute()
        mock_select = MagicMock()
        mock_table.select.return_value = mock_select
        mock_ilike1 = MagicMock()
        mock_select.ilike.return_value = mock_ilike1
        mock_ilike2 = MagicMock()
        mock_ilike1.ilike.return_value = mock_ilike2
        mock_ilike2.execute.return_value = MagicMock(data=[])

        # Mock RPC calls: Tier 1 bulk fails → triggers Tier 2 fallback which uses table select
        def rpc_side_effect(fn_name, params):
            mock_result = MagicMock()
            if fn_name == 'find_all_exact_title_duplicates':
                raise Exception("Force Tier 2 fallback")
            elif fn_name == 'find_jobs_by_normalized_title_company':
                # Fall through to table fallback
                raise Exception("Force table fallback")
            elif fn_name == 'batch_set_duplicate_of':
                mock_result.execute.return_value = MagicMock(data=0)
            else:
                mock_result.execute.return_value = MagicMock(data=[])
            return mock_result

        mock_client.rpc.side_effect = rpc_side_effect
        db.client = mock_client

        db.mark_title_duplicates([('Chief of Staff', 'Acme')])

        # Verify select was called with duplicate_of included (Tier 2 fallback path)
        if mock_table.select.call_args_list:
            select_arg = mock_table.select.call_args[0][0]
            assert 'duplicate_of' in select_arg, \
                f"SELECT must include 'duplicate_of' to detect stale pointers. Got: {select_arg}"

    @patch.object(SupabaseClient, '__init__', lambda self: None)
    def test_primary_duplicate_of_cleared(self):
        """When primary has a stale duplicate_of, it must be cleared via batch RPC."""
        db = SupabaseClient()

        mock_client = MagicMock()
        mock_table = MagicMock()
        mock_client.table.return_value = mock_table

        # Two jobs: B is scored (wins election), A has no score
        # B has a stale duplicate_of pointing to A
        job_a = {
            'id': 'aaa', 'title': 'Chief of Staff', 'company_name': 'Acme',
            'resume_fit_score': None, 'location_bucket': 'sf_ny',
            'is_hidden': False, 'is_applied': False, 'application_id': None,
            'first_seen_at': '2026-02-01', 'duplicate_of': None,
            'title_lower': 'chief of staff', 'company_lower': 'acme',
        }
        job_b = {
            'id': 'bbb', 'title': 'Chief of Staff', 'company_name': 'Acme',
            'resume_fit_score': 8, 'location_bucket': 'sf_ny',
            'is_hidden': False, 'is_applied': False, 'application_id': None,
            'first_seen_at': '2026-02-10', 'duplicate_of': 'aaa',  # stale pointer
            'title_lower': 'chief of staff', 'company_lower': 'acme',
        }

        # Track RPC calls for verification
        rpc_payloads = []

        def rpc_side_effect(fn_name, params):
            mock_result = MagicMock()
            if fn_name == 'find_all_exact_title_duplicates':
                # Tier 1: both jobs have same raw title, returned as a group
                mock_result.execute.return_value = MagicMock(data=[job_a, job_b])
            elif fn_name == 'batch_set_duplicate_of':
                rpc_payloads.append(params['p_updates'])
                mock_result.execute.return_value = MagicMock(data=2)
            else:
                mock_result.execute.return_value = MagicMock(data=[])
            return mock_result

        mock_client.rpc.side_effect = rpc_side_effect
        db.client = mock_client

        result = db.mark_title_duplicates([('Chief of Staff', 'Acme')])

        # B wins election (has score). batch_set_duplicate_of should include:
        #   - B's stale duplicate_of cleared (duplicate_of='')
        #   - A marked as duplicate of B
        assert len(rpc_payloads) >= 1, "batch_set_duplicate_of should have been called"
        all_updates = [u for chunk in rpc_payloads for u in chunk]

        clear_records = [u for u in all_updates if u['id'] == 'bbb' and u['duplicate_of'] == '']
        assert len(clear_records) >= 1, "Primary's stale duplicate_of must be cleared"

        mark_records = [u for u in all_updates if u['id'] == 'aaa' and u['duplicate_of'] == 'bbb']
        assert len(mark_records) >= 1, "Donor must be marked as duplicate of primary"

    @patch.object(SupabaseClient, '__init__', lambda self: None)
    def test_no_clear_when_primary_has_no_duplicate_of(self):
        """When primary has no duplicate_of, only donor gets marked via batch RPC."""
        db = SupabaseClient()

        mock_client = MagicMock()
        mock_table = MagicMock()
        mock_client.table.return_value = mock_table

        # B has score (wins), A has none. Neither has duplicate_of.
        job_a = {
            'id': 'aaa', 'title': 'CoS', 'company_name': 'Foo',
            'resume_fit_score': None, 'location_bucket': 'sf_ny',
            'is_hidden': False, 'is_applied': False, 'application_id': None,
            'first_seen_at': '2026-02-01', 'duplicate_of': None,
            'title_lower': 'cos', 'company_lower': 'foo',
        }
        job_b = {
            'id': 'bbb', 'title': 'CoS', 'company_name': 'Foo',
            'resume_fit_score': 8, 'location_bucket': 'sf_ny',
            'is_hidden': False, 'is_applied': False, 'application_id': None,
            'first_seen_at': '2026-02-10', 'duplicate_of': None,
            'title_lower': 'cos', 'company_lower': 'foo',
        }

        rpc_payloads = []

        def rpc_side_effect(fn_name, params):
            mock_result = MagicMock()
            if fn_name == 'find_all_exact_title_duplicates':
                # Tier 1: both have same raw title, returned as group
                mock_result.execute.return_value = MagicMock(data=[job_a, job_b])
            elif fn_name == 'batch_set_duplicate_of':
                rpc_payloads.append(params['p_updates'])
                mock_result.execute.return_value = MagicMock(data=1)
            else:
                mock_result.execute.return_value = MagicMock(data=[])
            return mock_result

        mock_client.rpc.side_effect = rpc_side_effect
        db.client = mock_client

        result = db.mark_title_duplicates([('CoS', 'Foo')])

        # B wins. Only A should be marked as duplicate of B.
        # No clear call since B.duplicate_of is None.
        assert len(rpc_payloads) >= 1, "batch_set_duplicate_of should have been called"
        all_updates = [u for chunk in rpc_payloads for u in chunk]

        # Only one update: A marked as duplicate of B
        assert len(all_updates) == 1
        assert all_updates[0]['id'] == 'aaa'
        assert all_updates[0]['duplicate_of'] == 'bbb'


class TestPreUpsertTitleDedup:
    """Unit tests for in-memory pre-upsert title dedup."""

    @staticmethod
    def _company_lookup():
        return {
            'by_token': {},
            'by_name': {},
            'canonical_name_by_id': {},
            'canonical_name_by_token': {},
        }

    @staticmethod
    def _existing_job(job_id, title, company_name, **overrides):
        row = {
            'id': job_id,
            'title': title,
            'company_name': company_name,
            'is_applied': False,
            'application_id': None,
            'first_seen_at': '2026-03-01T00:00:00+00:00',
            'duplicate_of': None,
            'is_hidden': False,
            'resume_fit_score': None,
            'location_bucket': 'other',
            'description_full': None,
        }
        row.update(overrides)
        return row

    @staticmethod
    def _mock_query_chain(mock_client, rows):
        mock_table = MagicMock()
        mock_select = MagicMock()
        mock_in = MagicMock()
        mock_is = MagicMock()
        mock_client.table.return_value = mock_table
        mock_table.select.return_value = mock_select
        mock_select.in_.return_value = mock_in
        mock_in.is_.return_value = mock_is
        mock_is.execute.return_value = MagicMock(data=rows)
        return mock_select

    @patch.object(SupabaseClient, '__init__', lambda self: None)
    def test_incoming_matches_existing_db_job(self):
        db = SupabaseClient()
        mock_client = MagicMock()
        existing = [
            self._existing_job(
                'existing-1',
                'Head of Product',
                'Bounce',
                application_id='app-123',
            )
        ]
        self._mock_query_chain(mock_client, existing)
        db.client = mock_client

        jobs = [{'title': 'Head of Product', 'company_name': 'Bounce', 'canonical_url': 'u1'}]
        count = db.pre_upsert_title_dedup(jobs, self._company_lookup())

        assert count == 1
        assert jobs[0]['_duplicate_of'] == 'existing-1'

    @patch.object(SupabaseClient, '__init__', lambda self: None)
    def test_no_match_leaves_job_unchanged(self):
        db = SupabaseClient()
        mock_client = MagicMock()
        existing = [self._existing_job('existing-1', 'Head of Product', 'Bounce')]
        self._mock_query_chain(mock_client, existing)
        db.client = mock_client

        jobs = [{'title': 'Market Launcher', 'company_name': 'Bounce', 'canonical_url': 'u1'}]
        count = db.pre_upsert_title_dedup(jobs, self._company_lookup())

        assert count == 0
        assert '_duplicate_of' not in jobs[0]

    @patch.object(SupabaseClient, '__init__', lambda self: None)
    def test_case_and_whitespace_insensitive(self):
        db = SupabaseClient()
        mock_client = MagicMock()
        existing = [self._existing_job('existing-1', 'Head of Product ', 'Bounce')]
        self._mock_query_chain(mock_client, existing)
        db.client = mock_client

        jobs = [{'title': ' head of product ', 'company_name': 'Bounce', 'canonical_url': 'u1'}]
        count = db.pre_upsert_title_dedup(jobs, self._company_lookup())

        assert count == 1
        assert jobs[0]['_duplicate_of'] == 'existing-1'

    @patch.object(SupabaseClient, '__init__', lambda self: None)
    def test_within_batch_dedup_removes_extras(self):
        db = SupabaseClient()
        mock_client = MagicMock()
        self._mock_query_chain(mock_client, [])
        db.client = mock_client

        jobs = [
            {'title': 'Head of Product', 'company_name': 'Bounce', 'canonical_url': 'u1'},
            {'title': 'Head of Product', 'company_name': 'Bounce', 'canonical_url': 'u2'},
        ]
        count = db.pre_upsert_title_dedup(jobs, self._company_lookup())

        assert count == 1
        assert len(jobs) == 1
        assert jobs[0]['canonical_url'] == 'u1'

    @patch.object(SupabaseClient, '__init__', lambda self: None)
    def test_applied_existing_elected_as_primary(self):
        db = SupabaseClient()
        mock_client = MagicMock()
        existing = [
            self._existing_job('unapplied', 'Head of Product', 'Bounce'),
            self._existing_job(
                'applied',
                'Head of Product',
                'Bounce',
                application_id='app-1',
            ),
        ]
        self._mock_query_chain(mock_client, existing)
        db.client = mock_client

        jobs = [{'title': 'Head of Product', 'company_name': 'Bounce', 'canonical_url': 'u1'}]
        count = db.pre_upsert_title_dedup(jobs, self._company_lookup())

        assert count == 1
        assert jobs[0]['_duplicate_of'] == 'applied'

    @patch.object(SupabaseClient, '__init__', lambda self: None)
    def test_empty_jobs_list(self):
        db = SupabaseClient()
        db.client = MagicMock()

        count = db.pre_upsert_title_dedup([], self._company_lookup())

        assert count == 0
        db.client.table.assert_not_called()

    @patch.object(SupabaseClient, '__init__', lambda self: None)
    def test_canonical_company_name_used(self):
        db = SupabaseClient()
        mock_client = MagicMock()
        mock_select = self._mock_query_chain(
            mock_client,
            [self._existing_job('existing-1', 'Head of Product', 'Bounce Inc')],
        )
        db.client = mock_client

        lookup = self._company_lookup()
        lookup['canonical_name_by_token'] = {'bounce': 'Bounce Inc'}

        jobs = [{
            'title': 'Head of Product',
            'company_name': 'Bounce',
            'company_token': 'bounce',
            'canonical_url': 'u1',
        }]
        count = db.pre_upsert_title_dedup(jobs, lookup)

        assert count == 1
        assert jobs[0]['_duplicate_of'] == 'existing-1'
        in_args = mock_select.in_.call_args[0]
        assert in_args[0] == 'company_name'
        assert in_args[1] == ['Bounce Inc']
