"""Unit tests for src.apply.job_selector (auto-apply v2 behaviors)."""

from unittest.mock import MagicMock, patch

import pytest

from src.apply.job_selector import (
    JUDGE_VERDICT_RANK,
    _fetch_applied_company_ids,
    _fetch_judge_reviews,
    fetch_eligible_jobs,
)


def _make_job(job_id: str, company: str, location: str = 'San Francisco, CA',
              company_id: str = None) -> dict:
    return {
        'id': job_id,
        'title': f'Title {job_id}',
        'company_name': company,
        'company_id': company_id or f'cid-{company.strip().lower()}',
        'canonical_url': f'https://boards.greenhouse.io/{company.strip().lower()}/jobs/{job_id}',
        'outbound_url': None,
        'source': 'greenhouse_api',
        'external_id': job_id,
        'last_seen_at': '2026-03-24T00:00:00+00:00',
        'location': location,
    }


def _make_jobs_db(jobs: list[dict]) -> MagicMock:
    """Create a db mock that supports the jobs candidate query chain."""
    db = MagicMock()

    query = MagicMock()
    query.eq.return_value = query
    query.is_.return_value = query
    query.in_.return_value = query
    query.gte.return_value = query
    query.limit.return_value = query
    query.execute.return_value = MagicMock(data=jobs)

    jobs_table = MagicMock()
    jobs_table.select.return_value = query
    db.client.table.return_value = jobs_table

    return db


def _make_requirement_map(job_ids: list[str]) -> dict:
    return {
        job_id: {
            'job_id': job_id,
            'strong_match_count': 3,
            'match_count': 1,
            'partial_count': 0,
            'gap_count': 0,
            'industry_fit': 'moderate',
        }
        for job_id in job_ids
    }


def _make_routing(job: dict) -> dict:
    return {
        '_ats_provider': 'greenhouse',
        '_ats_token': 'acme',
        '_ats_job_id': job['id'],
    }


class TestFetchEligibleJobsV2:
    @patch('src.apply.job_selector._derive_ats_routing', side_effect=_make_routing)
    @patch('src.apply.job_selector._fetch_judge_reviews')
    @patch('src.apply.job_selector._fetch_requirement_matches')
    @patch('src.apply.job_selector._fetch_applied_company_ids')
    @patch('src.apply.job_selector._fetch_previously_queued_job_ids', return_value=set())
    def test_strict_company_dedup_excludes_by_company_id(
        self,
        _mock_prev_queued,
        mock_applied_company_ids,
        mock_requirement_matches,
        mock_judge_reviews,
        _mock_routing,
    ):
        """Company dedup uses company_id (not name) to avoid mismatches like
        'Kasa' vs 'Kasaliving' or 'Gatikaiinc' vs 'Gatik AI'."""
        jobs = [
            _make_job('j1', 'doordash', company_id='cid-doordash'),
            _make_job('j2', 'Beta', company_id='cid-beta'),
            _make_job('j3', 'ACME Corp', company_id='cid-acme'),
        ]
        db = _make_jobs_db(jobs)

        # Exclude doordash and acme by company_id (not name)
        mock_applied_company_ids.return_value = {'cid-doordash', 'cid-acme'}
        mock_requirement_matches.return_value = _make_requirement_map([j['id'] for j in jobs])
        mock_judge_reviews.return_value = {
            'j1': {'job_id': 'j1', 'verdict': 'good_fit'},
            'j2': {'job_id': 'j2', 'verdict': 'good_fit'},
            'j3': {'job_id': 'j3', 'verdict': 'good_fit'},
        }

        result = fetch_eligible_jobs(db, min_coverage=50, min_judge_verdict='good_fit')
        assert [job['id'] for job in result] == ['j2']

    @patch('src.apply.job_selector._derive_ats_routing', side_effect=_make_routing)
    @patch('src.apply.job_selector._fetch_judge_reviews')
    @patch('src.apply.job_selector._fetch_requirement_matches')
    @patch('src.apply.job_selector._fetch_applied_company_ids', return_value=set())
    @patch('src.apply.job_selector._fetch_previously_queued_job_ids', return_value=set())
    def test_jobs_without_judge_reviews_are_excluded(
        self,
        _mock_prev_queued,
        _mock_applied_companies,
        mock_requirement_matches,
        mock_judge_reviews,
        _mock_routing,
    ):
        jobs = [_make_job('j1', 'Acme'), _make_job('j2', 'Beta')]
        db = _make_jobs_db(jobs)

        mock_requirement_matches.return_value = _make_requirement_map([j['id'] for j in jobs])
        mock_judge_reviews.return_value = {'j1': {'job_id': 'j1', 'verdict': 'good_fit'}}

        result = fetch_eligible_jobs(db, min_coverage=50, min_judge_verdict='good_fit')
        assert [job['id'] for job in result] == ['j1']

    @pytest.mark.parametrize(
        'min_judge_verdict,expected_ids',
        [
            ('strong_fit', {'j_strong'}),
            ('good_fit', {'j_strong', 'j_good'}),
            ('marginal', {'j_strong', 'j_good', 'j_marginal'}),
            ('poor_fit', {'j_strong', 'j_good', 'j_marginal', 'j_poor'}),
        ],
    )
    @patch('src.apply.job_selector._derive_ats_routing', side_effect=_make_routing)
    @patch('src.apply.job_selector._fetch_judge_reviews')
    @patch('src.apply.job_selector._fetch_requirement_matches')
    @patch('src.apply.job_selector._fetch_applied_company_ids', return_value=set())
    @patch('src.apply.job_selector._fetch_previously_queued_job_ids', return_value=set())
    def test_min_judge_verdict_respects_ordering_thresholds(
        self,
        _mock_prev_queued,
        _mock_applied_companies,
        mock_requirement_matches,
        mock_judge_reviews,
        _mock_routing,
        min_judge_verdict,
        expected_ids,
    ):
        jobs = [
            _make_job('j_strong', 'StrongCo'),
            _make_job('j_good', 'GoodCo'),
            _make_job('j_marginal', 'MarginalCo'),
            _make_job('j_poor', 'PoorCo'),
        ]
        db = _make_jobs_db(jobs)

        mock_requirement_matches.return_value = _make_requirement_map([j['id'] for j in jobs])
        mock_judge_reviews.return_value = {
            'j_strong': {'job_id': 'j_strong', 'verdict': 'strong_fit'},
            'j_good': {'job_id': 'j_good', 'verdict': 'good_fit'},
            'j_marginal': {'job_id': 'j_marginal', 'verdict': 'marginal'},
            'j_poor': {'job_id': 'j_poor', 'verdict': 'poor_fit'},
        }

        result = fetch_eligible_jobs(
            db,
            min_coverage=50,
            min_judge_verdict=min_judge_verdict,
            limit=20,
        )
        assert {job['id'] for job in result} == expected_ids

    @patch('src.apply.job_selector._derive_ats_routing', side_effect=_make_routing)
    @patch('src.apply.job_selector._fetch_judge_reviews')
    @patch('src.apply.job_selector._fetch_requirement_matches')
    @patch('src.apply.job_selector._fetch_applied_company_ids', return_value=set())
    @patch('src.apply.job_selector._fetch_previously_queued_job_ids', return_value=set())
    @patch('src.processing.filters.assign_location_bucket')
    def test_location_bucket_filter_includes_only_requested_buckets(
        self,
        mock_assign_location_bucket,
        _mock_prev_queued,
        _mock_applied_companies,
        mock_requirement_matches,
        mock_judge_reviews,
        _mock_routing,
    ):
        jobs = [
            _make_job('j_sf', 'SfCo', location='San Francisco, CA'),
            _make_job('j_remote', 'RemoteCo', location='Remote (US)'),
            _make_job('j_seattle', 'SeattleCo', location='Seattle, WA'),
        ]
        db = _make_jobs_db(jobs)

        mock_assign_location_bucket.side_effect = ['sf_ny', 'remote', 'seattle']
        mock_requirement_matches.return_value = _make_requirement_map([j['id'] for j in jobs])
        mock_judge_reviews.return_value = {
            job['id']: {'job_id': job['id'], 'verdict': 'good_fit'} for job in jobs
        }

        result = fetch_eligible_jobs(
            db,
            min_coverage=50,
            min_judge_verdict='good_fit',
            location_buckets=['sf_ny', 'remote'],
            limit=20,
        )
        assert {job['id'] for job in result} == {'j_sf', 'j_remote'}

    @patch('src.apply.job_selector._derive_ats_routing', side_effect=_make_routing)
    @patch('src.apply.job_selector._fetch_judge_reviews')
    @patch('src.apply.job_selector._fetch_requirement_matches')
    @patch('src.apply.job_selector._fetch_applied_company_ids', return_value=set())
    @patch('src.apply.job_selector._fetch_previously_queued_job_ids', return_value=set())
    @patch('src.processing.filters.assign_location_bucket')
    def test_location_bucket_none_applies_no_filtering(
        self,
        mock_assign_location_bucket,
        _mock_prev_queued,
        _mock_applied_companies,
        mock_requirement_matches,
        mock_judge_reviews,
        _mock_routing,
    ):
        jobs = [_make_job('j1', 'Acme'), _make_job('j2', 'Beta')]
        db = _make_jobs_db(jobs)

        mock_requirement_matches.return_value = _make_requirement_map([j['id'] for j in jobs])
        mock_judge_reviews.return_value = {
            'j1': {'job_id': 'j1', 'verdict': 'good_fit'},
            'j2': {'job_id': 'j2', 'verdict': 'good_fit'},
        }

        result = fetch_eligible_jobs(
            db,
            min_coverage=50,
            min_judge_verdict='good_fit',
            location_buckets=None,
            limit=20,
        )
        assert {job['id'] for job in result} == {'j1', 'j2'}
        mock_assign_location_bucket.assert_not_called()


def test_judge_verdict_rank_ordering_constant():
    assert JUDGE_VERDICT_RANK['strong_fit'] > JUDGE_VERDICT_RANK['good_fit']
    assert JUDGE_VERDICT_RANK['good_fit'] > JUDGE_VERDICT_RANK['marginal']
    assert JUDGE_VERDICT_RANK['marginal'] > JUDGE_VERDICT_RANK['poor_fit']


def test_fetch_applied_company_ids_merges_jobs_and_apply_queue():
    """_fetch_applied_company_ids collects company_ids from applied jobs and apply_queue."""
    db = MagicMock()

    # Mock: jobs where is_applied=True
    applied_query = MagicMock()
    applied_query.eq.return_value = applied_query
    applied_query.execute.return_value = MagicMock(
        data=[{'company_id': 'cid-acme'}, {'company_id': 'cid-beta'}]
    )

    # Mock: jobs where application_id IS NOT NULL
    app_linked_query = MagicMock()
    app_linked_query.not_ = MagicMock()
    app_linked_query.not_.is_.return_value = app_linked_query
    app_linked_query.execute.return_value = MagicMock(
        data=[{'company_id': 'cid-beta'}, {'company_id': 'cid-gamma'}]
    )

    # Mock: apply_queue joined to jobs
    queue_query = MagicMock()
    queue_query.execute.return_value = MagicMock(
        data=[{'jobs': {'company_id': 'cid-gamma'}}, {'jobs': {'company_id': 'cid-delta'}}]
    )

    jobs_table_call_count = [0]

    def _table_side_effect(table_name: str):
        if table_name == 'jobs':
            jobs_table_call_count[0] += 1
            if jobs_table_call_count[0] == 1:
                # First call: is_applied=True
                table = MagicMock()
                table.select.return_value = applied_query
                return table
            else:
                # Second call: application_id IS NOT NULL
                table = MagicMock()
                table.select.return_value = app_linked_query
                return table
        if table_name == 'apply_queue':
            table = MagicMock()
            table.select.return_value = queue_query
            return table
        raise AssertionError(f'Unexpected table access: {table_name}')

    db.client.table.side_effect = _table_side_effect

    company_ids = _fetch_applied_company_ids(db)
    assert company_ids == {'cid-acme', 'cid-beta', 'cid-gamma', 'cid-delta'}


def test_fetch_judge_reviews_fetches_in_chunks():
    db = MagicMock()

    query = MagicMock()
    query.in_.return_value = query
    query.execute.side_effect = [
        MagicMock(data=[{'job_id': 'job-0', 'verdict': 'good_fit', 'confidence': 0.8, 'adjusted_coverage': 80}]),
        MagicMock(data=[{'job_id': 'job-100', 'verdict': 'strong_fit', 'confidence': 0.9, 'adjusted_coverage': 92}]),
        MagicMock(data=[{'job_id': 'job-200', 'verdict': 'marginal', 'confidence': 0.7, 'adjusted_coverage': 60}]),
    ]

    judge_table = MagicMock()
    judge_table.select.return_value = query
    db.client.table.return_value = judge_table

    job_ids = [f'job-{i}' for i in range(205)]
    judge_map = _fetch_judge_reviews(db, job_ids)

    assert set(judge_map.keys()) == {'job-0', 'job-100', 'job-200'}
    assert len(query.in_.call_args_list) == 3
    assert [len(call.args[1]) for call in query.in_.call_args_list] == [100, 100, 5]
