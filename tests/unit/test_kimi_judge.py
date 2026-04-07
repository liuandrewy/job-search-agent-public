"""Unit tests for scripts.kimi_judge."""

import asyncio

import pytest

from scripts import kimi_judge as judge


class _Resp:
    def __init__(self, data):
        self.data = data

    def execute(self):
        return self


class _NotProxy:
    """Proxy for `.not_.is_(column, 'null')` filter chains."""

    def __init__(self, query):
        self._query = query

    def is_(self, column, value):
        if value == 'null':
            self._query._not_null_cols.append(column)
        return self._query


class _Query:
    def __init__(self, fake_db, table_name):
        self.fake_db = fake_db
        self.table_name = table_name
        self._range = None
        self._in = None
        self._eq_filters = []
        self._gte_filters = []
        self._is_null_cols = []
        self._not_null_cols = []
        self._upsert_payload = None
        self._upsert_conflict = None

    @property
    def not_(self):
        return _NotProxy(self)

    def select(self, _fields):
        return self

    def eq(self, column, value):
        self._eq_filters.append((column, value))
        return self

    def gte(self, column, value):
        self._gte_filters.append((column, value))
        return self

    def is_(self, column, value):
        if value == 'null':
            self._is_null_cols.append(column)
        return self

    def range(self, start, end):
        self._range = (start, end)
        return self

    def in_(self, column, values):
        self._in = (column, list(values))
        return self

    def upsert(self, payload, on_conflict=None):
        self._upsert_payload = payload
        self._upsert_conflict = on_conflict
        return self

    def execute(self):
        if self._upsert_payload is not None:
            self.fake_db.upserts.append(
                {
                    'table': self.table_name,
                    'payload': self._upsert_payload,
                    'on_conflict': self._upsert_conflict,
                }
            )
            return _Resp([self._upsert_payload])

        rows = list(self.fake_db.tables.get(self.table_name, []))

        for col, val in self._eq_filters:
            rows = [row for row in rows if row.get(col) == val]

        for col, val in self._gte_filters:
            rows = [row for row in rows if (row.get(col) or 0) >= val]

        for col in self._is_null_cols:
            rows = [row for row in rows if row.get(col) is None]

        for col in self._not_null_cols:
            rows = [row for row in rows if row.get(col) is not None]

        if self._in is not None:
            col, vals = self._in
            vals = set(vals)
            rows = [row for row in rows if row.get(col) in vals]

        if self._range is not None:
            start, end = self._range
            rows = rows[start:end + 1]

        return _Resp(rows)


class _FakeDB:
    def __init__(self, tables, rpc_results=None):
        self.tables = tables
        self.upserts = []
        self._rpc_results = rpc_results or {}

    def table(self, table_name):
        return _Query(self, table_name)

    def rpc(self, fn_name, params=None):
        if fn_name not in self._rpc_results:
            raise AttributeError(f"RPC '{fn_name}' not configured in fake DB")
        return _Resp(self._rpc_results[fn_name])


def _sample_job():
    return {
        'id': 'job-1',
        'title': 'Senior Strategy Manager',
        'company_name': 'Example Corp',
        'location': 'San Francisco, CA',
        'description_full': 'Lead strategic projects and cross-functional execution.',
    }


def _valid_response():
    return {
        'key_requirements': [{'text': '5+ years strategy', 'importance': 'critical'}],
        'requirement_gaps': [{'text': 'Fintech', 'severity': 'blocker', 'detail': 'No fintech background'}],
        'narrative_fit': 'Career progression is coherent for this role.',
        'hiring_manager_reaction': 'Strong operator with relevant scope.',
        'industry_fit': 'moderate',
        'industry_reasoning': 'Consulting to SaaS is transferable.',
        'strongest_signal': 'Cross-functional leadership.',
        'red_flag': 'Limited direct domain depth.',
        'adjusted_coverage': 72,
        'verdict': 'good_fit',
        'confidence': 'high',
        'one_liner': 'Strong profile with manageable domain ramp risk.',
    }


def test_prompt_includes_resume_content():
    prompt = judge._build_judge_prompt(_sample_job(), 'resume details here', 'preferences here')
    assert 'resume details here' in prompt


def test_prompt_includes_preferences_content():
    prompt = judge._build_judge_prompt(_sample_job(), 'resume details', 'preferences details here')
    assert 'preferences details here' in prompt


def test_prompt_includes_jd_content():
    prompt = judge._build_judge_prompt(_sample_job(), 'resume details', 'preferences details')
    assert 'Senior Strategy Manager at Example Corp - San Francisco, CA' in prompt
    assert 'Lead strategic projects and cross-functional execution.' in prompt


def test_prompt_excludes_existing_grades():
    job_data = _sample_job()
    job_data.update(
        {
            'grades': [{'requirement_id': 1, 'grade': 'strong_match'}],
            'strong_match_count': 7,
            'summary': 'coverage 82%',
        }
    )
    prompt = judge._build_judge_prompt(job_data, 'resume', 'preferences')
    assert 'strong_match' not in prompt
    assert 'requirement_id' not in prompt


def test_prompt_handles_missing_location():
    job_data = _sample_job()
    job_data['location'] = None
    prompt = judge._build_judge_prompt(job_data, 'resume', 'preferences')
    assert 'Not specified' in prompt


def test_valid_response_passes():
    assert judge._validate_judge_response(_valid_response()) == []


def test_missing_narrative_fit():
    payload = _valid_response()
    payload['narrative_fit'] = ''
    errors = judge._validate_judge_response(payload)
    assert any('narrative_fit' in err for err in errors)


def test_missing_hiring_manager_reaction():
    payload = _valid_response()
    payload['hiring_manager_reaction'] = ''
    errors = judge._validate_judge_response(payload)
    assert any('hiring_manager_reaction' in err for err in errors)


def test_missing_one_liner():
    payload = _valid_response()
    payload['one_liner'] = ''
    errors = judge._validate_judge_response(payload)
    assert any('one_liner' in err for err in errors)


def test_invalid_verdict():
    payload = _valid_response()
    payload['verdict'] = 'excellent_fit'
    errors = judge._validate_judge_response(payload)
    assert any("'verdict'" in err for err in errors)


def test_invalid_confidence():
    payload = _valid_response()
    payload['confidence'] = 'certain'
    errors = judge._validate_judge_response(payload)
    assert any("'confidence'" in err for err in errors)


def test_invalid_industry_fit():
    payload = _valid_response()
    payload['industry_fit'] = 'excellent'
    errors = judge._validate_judge_response(payload)
    assert any("'industry_fit'" in err for err in errors)


def test_adjusted_coverage_out_of_range():
    for value in (101, -1, 50.5, None):
        payload = _valid_response()
        payload['adjusted_coverage'] = value
        errors = judge._validate_judge_response(payload)
        assert any("'adjusted_coverage'" in err for err in errors)


def test_key_requirements_not_list():
    payload = _valid_response()
    payload['key_requirements'] = 'not-an-array'
    errors = judge._validate_judge_response(payload)
    assert any("'key_requirements'" in err for err in errors)


def test_coverage_standard_formula():
    row = {
        'strong_match_count': 2,
        'match_count': 1,
        'partial_count': 1,
        'gap_count': 0,
        'industry_fit': 'moderate',
    }
    assert judge.compute_coverage_from_row(row) == 79


def test_coverage_null_counts_coalesced():
    row = {
        'strong_match_count': 1,
        'match_count': None,
        'partial_count': None,
        'gap_count': 1,
        'industry_fit': 'moderate',
    }
    assert judge.compute_coverage_from_row(row) == 50


def test_coverage_zero_total_skipped():
    row = {
        'strong_match_count': None,
        'match_count': 0,
        'partial_count': None,
        'gap_count': 0,
        'industry_fit': 'moderate',
    }
    assert judge.compute_coverage_from_row(row) is None


def test_coverage_industry_adjustment():
    row = {
        'strong_match_count': 1,
        'match_count': 1,
        'partial_count': 0,
        'gap_count': 0,
        'industry_fit': 'strong',
    }
    assert judge.compute_coverage_from_row(row) == 92


def _job_row(id, location, jd_requirements='["Req"]', description_full='desc',
             passes_title_filter=True, is_hidden=False, resume_fit_score=8,
             duplicate_of=None, triage_verdict='PASS'):
    """Helper to build a jobs table row with all required filter fields."""
    return {
        'id': id,
        'location': location,
        'jd_requirements': jd_requirements,
        'description_full': description_full,
        'passes_title_filter': passes_title_filter,
        'is_hidden': is_hidden,
        'resume_fit_score': resume_fit_score,
        'duplicate_of': duplicate_of,
        'triage_verdict': triage_verdict,
    }


def test_fetch_eligible_jobs_rpc_path():
    """When RPC is available, use it directly."""
    rpc_data = [
        {'job_id': 'job-a', 'coverage': 94, 'model': 'kimi'},
        {'job_id': 'job-b', 'coverage': 75, 'model': 'sonnet'},
    ]
    db = _FakeDB(
        tables={},
        rpc_results={'eligible_judge_candidates': rpc_data},
    )
    eligible = judge._fetch_eligible_jobs(db, min_coverage=70, location_filter='all')
    assert eligible == [('job-a', 94, 'kimi'), ('job-b', 75, 'sonnet')]


def test_fetch_eligible_jobs_rpc_with_null_coverage():
    """RPC path handles NULL coverage (jobs with no requirement_matches row)."""
    rpc_data = [
        {'job_id': 'job-a', 'coverage': 80, 'model': 'sonnet'},
        {'job_id': 'job-b', 'coverage': None, 'model': None},
    ]
    db = _FakeDB(
        tables={},
        rpc_results={'eligible_judge_candidates': rpc_data},
    )
    eligible = judge._fetch_eligible_jobs(db, min_coverage=0, location_filter='all')
    assert eligible == [('job-a', 80, 'sonnet'), ('job-b', 0, 'none')]


def test_fetch_eligible_jobs_rpc_with_location():
    """RPC path passes location terms correctly."""
    rpc_data = [
        {'job_id': 'job-sf', 'coverage': 100, 'model': 'sonnet'},
    ]
    db = _FakeDB(
        tables={},
        rpc_results={'eligible_judge_candidates': rpc_data},
    )
    eligible = judge._fetch_eligible_jobs(db, min_coverage=60, location_filter='sf')
    assert eligible == [('job-sf', 100, 'sonnet')]


def test_fetch_eligible_jobs_keeps_best_model_and_excludes_judged(monkeypatch):
    monkeypatch.setattr(judge, 'PAGE_SIZE', 2)
    db = _FakeDB(
        {
            'requirement_matches': [
                {'job_id': 'job-a', 'model': 'sonnet', 'strong_match_count': 2, 'match_count': 2, 'partial_count': 0, 'gap_count': 0, 'industry_fit': 'moderate'},
                {'job_id': 'job-a', 'model': 'kimi', 'strong_match_count': 3, 'match_count': 1, 'partial_count': 0, 'gap_count': 0, 'industry_fit': 'moderate'},
                {'job_id': 'job-b', 'model': 'sonnet', 'strong_match_count': 0, 'match_count': 4, 'partial_count': 0, 'gap_count': 0, 'industry_fit': 'moderate'},
                {'job_id': 'job-c', 'model': 'sonnet', 'strong_match_count': 4, 'match_count': 0, 'partial_count': 0, 'gap_count': 0, 'industry_fit': 'moderate'},
            ],
            'judge_reviews': [{'job_id': 'job-c'}],
            'jobs': [
                _job_row('job-a', 'San Francisco, CA'),
                _job_row('job-b', 'New York, NY'),
                _job_row('job-c', 'Seattle, WA'),
            ],
        }
    )

    eligible = judge._fetch_eligible_jobs(db, min_coverage=70, location_filter='all')
    assert eligible == [('job-a', 94, 'kimi'), ('job-b', 75, 'sonnet')]


def test_fetch_eligible_jobs_applies_location_filter(monkeypatch):
    """Paginated fallback filters by location correctly."""
    monkeypatch.setattr(judge, 'PAGE_SIZE', 2)
    db = _FakeDB(
        {
            'requirement_matches': [
                {'job_id': 'job-sf', 'model': 'sonnet', 'strong_match_count': 4, 'match_count': 0, 'partial_count': 0, 'gap_count': 0, 'industry_fit': 'moderate'},
                {'job_id': 'job-ny', 'model': 'sonnet', 'strong_match_count': 4, 'match_count': 0, 'partial_count': 0, 'gap_count': 0, 'industry_fit': 'moderate'},
            ],
            'judge_reviews': [],
            'jobs': [
                _job_row('job-sf', 'San Francisco, CA'),
                _job_row('job-ny', 'New York, NY'),
            ],
        }
    )

    eligible = judge._fetch_eligible_jobs(db, min_coverage=60, location_filter='sf')
    assert eligible == [('job-sf', 100, 'sonnet')]


def test_fetch_eligible_jobs_no_rm_row_included_at_zero_coverage(monkeypatch):
    """Jobs without requirement_matches rows are included when min_coverage=0."""
    monkeypatch.setattr(judge, 'PAGE_SIZE', 100)
    db = _FakeDB(
        {
            'requirement_matches': [
                {'job_id': 'job-scored', 'model': 'sonnet', 'strong_match_count': 3, 'match_count': 1, 'partial_count': 0, 'gap_count': 0, 'industry_fit': 'moderate'},
            ],
            'judge_reviews': [],
            'jobs': [
                _job_row('job-scored', 'San Francisco, CA'),
                _job_row('job-unscored', 'San Francisco, CA'),
            ],
        }
    )

    eligible = judge._fetch_eligible_jobs(db, min_coverage=0, location_filter='all')
    ids = [e[0] for e in eligible]
    assert 'job-scored' in ids
    assert 'job-unscored' in ids
    # The scored job should have coverage, the unscored should have 0
    by_id = {e[0]: e for e in eligible}
    assert by_id['job-scored'][1] == 94
    assert by_id['job-unscored'][1] == 0


def test_fetch_eligible_jobs_no_rm_row_excluded_at_positive_coverage(monkeypatch):
    """Jobs without requirement_matches rows are excluded when min_coverage > 0."""
    monkeypatch.setattr(judge, 'PAGE_SIZE', 100)
    db = _FakeDB(
        {
            'requirement_matches': [
                {'job_id': 'job-scored', 'model': 'sonnet', 'strong_match_count': 3, 'match_count': 1, 'partial_count': 0, 'gap_count': 0, 'industry_fit': 'moderate'},
            ],
            'judge_reviews': [],
            'jobs': [
                _job_row('job-scored', 'San Francisco, CA'),
                _job_row('job-unscored', 'San Francisco, CA'),
            ],
        }
    )

    eligible = judge._fetch_eligible_jobs(db, min_coverage=70, location_filter='all')
    ids = [e[0] for e in eligible]
    assert 'job-scored' in ids
    assert 'job-unscored' not in ids


def test_fetch_eligible_jobs_handles_empty_results():
    db = _FakeDB({'requirement_matches': [], 'judge_reviews': [], 'jobs': []})
    assert judge._fetch_eligible_jobs(db, min_coverage=60, location_filter='all') == []


def test_retryable_errors():
    assert judge._is_retryable(RuntimeError('429 too many requests'))
    assert judge._is_retryable(RuntimeError('500 internal server error'))
    assert judge._is_retryable(RuntimeError('request timeout'))


def test_non_retryable_errors():
    assert not judge._is_retryable(ValueError('bad payload'))
    assert not judge._is_retryable(KeyError('missing key'))


def test_truncation_marked(monkeypatch):
    async def _fake_call(_client, _prompt, thinking, max_tokens):
        assert isinstance(thinking, bool)
        assert isinstance(max_tokens, int)
        return '{}', None, 'length'

    def _fail_upsert(*_args, **_kwargs):
        raise AssertionError('upsert should not be called on truncation')

    monkeypatch.setattr(judge, '_call_kimi_async', _fake_call)
    monkeypatch.setattr(judge, '_upsert_judge_review', _fail_upsert)

    results = []
    job = _sample_job()
    sem = asyncio.Semaphore(1)

    asyncio.run(
        judge.judge_one_job(
            sem=sem,
            client=object(),
            db=object(),
            job=job,
            career_profile='resume',
            candidate_preferences='prefs',
            sonnet_coverage=88,
            results=results,
        )
    )

    assert len(results) == 1
    assert results[0]['status'] == 'truncated'
    assert results[0]['error'] == 'finish_reason=length'


def test_upsert_truncates_thinking_trace():
    db = _FakeDB({'judge_reviews': []})
    payload = _valid_response()
    trace = 'x' * 12000

    verdict, coverage = judge._upsert_judge_review(db, 'job-1', 'kimi', payload, thinking_trace=trace)

    assert verdict == 'good_fit'
    assert coverage == 72
    assert db.upserts[0]['on_conflict'] == 'job_id,model'
    assert len(db.upserts[0]['payload']['thinking_trace']) == 10000
