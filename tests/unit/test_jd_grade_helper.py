"""Unit tests for scripts.jd_grade_helper batch commands."""

import json
import uuid
from argparse import Namespace
from pathlib import Path

import pytest

from scripts import jd_grade_helper as helper


class _Resp:
    def __init__(self, data):
        self.data = data


class _Query:
    def __init__(self, fake_db, table_name):
        self.fake_db = fake_db
        self.table_name = table_name
        self._eq = None
        self._in = None
        self._upsert_payload = None

    def select(self, _fields):
        return self

    def eq(self, column, value):
        self._eq = (column, value)
        return self

    def in_(self, column, values):
        self._in = (column, list(values))
        return self

    def upsert(self, payload, on_conflict=None):
        self._upsert_payload = (payload, on_conflict)
        return self

    def execute(self):
        if self._upsert_payload is not None:
            payload, _on_conflict = self._upsert_payload
            if payload['job_id'] in self.fake_db.fail_upserts:
                raise RuntimeError(f"forced upsert failure for {payload['job_id']}")
            self.fake_db.upserts.append(payload)
            return _Resp([payload])

        if self.table_name == 'jobs':
            rows = list(self.fake_db.jobs)
            if self._eq is not None:
                col, val = self._eq
                rows = [r for r in rows if r.get(col) == val]
            if self._in is not None:
                col, vals = self._in
                rows = [r for r in rows if r.get(col) in vals]
            return _Resp(rows)

        if self.table_name == 'requirement_matches':
            return _Resp([])

        return _Resp([])


class _Client:
    def __init__(self, fake_db):
        self.fake_db = fake_db

    def table(self, table_name):
        return _Query(self.fake_db, table_name)


class _FakeDB:
    def __init__(self, jobs, fail_upserts=None):
        self.jobs = jobs
        self.fail_upserts = set(fail_upserts or [])
        self.upserts = []
        self.client = _Client(self)


def _job(job_id, with_description=True, with_reqs=True):
    reqs = [
        {'id': 1, 'text': 'Req 1', 'type': 'experience', 'required': True},
        {'id': 2, 'text': 'Req 2', 'type': 'skill', 'required': True},
    ]
    return {
        'id': job_id,
        'title': f'Title {job_id}',
        'company_name': f'Company {job_id}',
        'location': 'Austin, TX',
        'description_full': 'Full JD text' if with_description else None,
        'jd_requirements': reqs if with_reqs else None,
    }


def _valid_result(job_id):
    return {
        'job_id': job_id,
        'grades': [
            {'requirement_id': 1, 'grade': 'match', 'evidence': None, 'gap_detail': None},
            {'requirement_id': 2, 'grade': 'partial', 'evidence': 'Adjacent work', 'gap_detail': 'Position as transferable'},
        ],
        'industry_fit': 'moderate',
        'industry_overlap': ['logistics'],
        'company_domain': ['logistics'],
        'summary': 'Fit: 70% · Industry: moderate · Strengths: ops · Gaps: domain · Verdict: pursue with positioning',
    }


def _valid_single_payload():
    return {
        'grades': [
            {'requirement_id': 1, 'grade': 'match', 'evidence': None, 'gap_detail': None},
            {'requirement_id': 2, 'grade': 'partial', 'evidence': 'Adjacent work', 'gap_detail': 'Position as transferable'},
        ],
        'industry_fit': 'moderate',
        'industry_overlap': ['logistics'],
        'company_domain': ['logistics'],
        'summary': 'Fit: 70% | Industry: moderate | Strengths: ops | Gaps: domain | Verdict: pursue with positioning',
    }


def _write_json(data):
    path = Path.cwd() / f'_tmp_test_jd_grade_helper_{uuid.uuid4().hex}.json'
    path.write_text(json.dumps(data), encoding='utf-8')
    return path


def test_write_batch_accepts_valid_payload(monkeypatch, capsys):
    fake_db = _FakeDB([_job('job-a'), _job('job-b')])
    monkeypatch.setattr(helper, 'get_db', lambda: fake_db)

    payload = {'results': [_valid_result('job-a'), _valid_result('job-b')]}
    path = _write_json(payload)
    try:
        helper.cmd_write_batch(Namespace(model='sonnet', input=str(path)))
    finally:
        path.unlink(missing_ok=True)

    out = capsys.readouterr().out
    assert len(fake_db.upserts) == 2
    assert 'success_ids=' in out
    assert '"job-a"' in out and '"job-b"' in out
    assert 'failed_ids=[]' in out


def test_write_batch_rejects_missing_requirement_ids(monkeypatch, capsys):
    fake_db = _FakeDB([_job('job-a')])
    monkeypatch.setattr(helper, 'get_db', lambda: fake_db)

    bad = _valid_result('job-a')
    bad['grades'] = [bad['grades'][0]]
    path = _write_json({'results': [bad]})

    try:
        with pytest.raises(SystemExit) as exc:
            helper.cmd_write_batch(Namespace(model='sonnet', input=str(path)))
    finally:
        path.unlink(missing_ok=True)

    out = capsys.readouterr().out
    assert exc.value.code == 1
    assert len(fake_db.upserts) == 0
    assert 'requirement_id set mismatch' in out


def test_write_batch_rejects_duplicate_requirement_ids(monkeypatch, capsys):
    fake_db = _FakeDB([_job('job-a')])
    monkeypatch.setattr(helper, 'get_db', lambda: fake_db)

    dup = _valid_result('job-a')
    dup['grades'] = [
        {'requirement_id': 1, 'grade': 'match', 'evidence': None, 'gap_detail': None},
        {'requirement_id': 1, 'grade': 'partial', 'evidence': 'Adjacent work', 'gap_detail': 'Position as transferable'},
    ]
    path = _write_json({'results': [dup]})

    try:
        with pytest.raises(SystemExit) as exc:
            helper.cmd_write_batch(Namespace(model='sonnet', input=str(path)))
    finally:
        path.unlink(missing_ok=True)

    out = capsys.readouterr().out
    assert exc.value.code == 1
    assert len(fake_db.upserts) == 0
    assert 'duplicate requirement_id' in out


def test_write_batch_rejects_invalid_grade_enum(monkeypatch, capsys):
    fake_db = _FakeDB([_job('job-a')])
    monkeypatch.setattr(helper, 'get_db', lambda: fake_db)

    bad = _valid_result('job-a')
    bad['grades'][0]['grade'] = 'excellent'
    path = _write_json({'results': [bad]})

    try:
        with pytest.raises(SystemExit) as exc:
            helper.cmd_write_batch(Namespace(model='sonnet', input=str(path)))
    finally:
        path.unlink(missing_ok=True)

    out = capsys.readouterr().out
    assert exc.value.code == 1
    assert len(fake_db.upserts) == 0
    assert 'invalid grade' in out


def test_write_batch_partial_success_returns_non_zero(monkeypatch, capsys):
    fake_db = _FakeDB([_job('job-a'), _job('job-b')], fail_upserts={'job-b'})
    monkeypatch.setattr(helper, 'get_db', lambda: fake_db)

    payload = {'results': [_valid_result('job-a'), _valid_result('job-b')]}
    path = _write_json(payload)

    try:
        with pytest.raises(SystemExit) as exc:
            helper.cmd_write_batch(Namespace(model='sonnet', input=str(path)))
    finally:
        path.unlink(missing_ok=True)

    out = capsys.readouterr().out
    assert exc.value.code == 1
    assert len(fake_db.upserts) == 1
    assert '"job-a"' in out
    assert 'job-b' in out
    assert 'failed_ids=' in out


def test_fetch_batch_errors_when_job_missing_description_or_requirements(monkeypatch, capsys):
    fake_db = _FakeDB([
        _job('job-a', with_description=True, with_reqs=True),
        _job('job-b', with_description=False, with_reqs=True),
        _job('job-c', with_description=True, with_reqs=False),
    ])
    monkeypatch.setattr(helper, 'get_db', lambda: fake_db)
    monkeypatch.setattr(helper, '_read_candidate_inputs', lambda: ('resume facts', 'preference facts'))

    with pytest.raises(SystemExit) as exc:
        helper.cmd_fetch_batch(Namespace(ids='job-a,job-b,job-c'))

    err = capsys.readouterr().err
    assert exc.value.code == 1
    assert 'fetch-batch validation failed' in err
    assert 'job-b: missing description_full' in err
    assert 'job-c: missing jd_requirements' in err


def test_extract_json_plain():
    payload = helper._extract_json_from_response('{"ok": true}')
    assert payload == {'ok': True}


def test_extract_json_markdown_fenced():
    payload = helper._extract_json_from_response('```json\n{"ok": true}\n```')
    assert payload == {'ok': True}


def test_extract_json_with_preamble():
    payload = helper._extract_json_from_response('Here you go:\n{"ok": true}\nThanks')
    assert payload == {'ok': True}


def test_extract_json_failure():
    with pytest.raises(ValueError):
        helper._extract_json_from_response('not json at all')


def test_build_single_grade_prompt_contains_rubric():
    prompt = helper._build_single_grade_prompt(_job('job-a'), 'resume facts', 'preference facts')
    assert 'RUBRIC' in prompt


def test_build_single_grade_prompt_contains_resume():
    prompt = helper._build_single_grade_prompt(_job('job-a'), 'resume facts', 'preference facts')
    assert 'resume facts' in prompt


def test_build_single_grade_prompt_no_write_instructions():
    prompt = helper._build_single_grade_prompt(_job('job-a'), 'resume facts', 'preference facts')
    assert 'Save to _tmp_grade' not in prompt
    assert 'py scripts/jd_grade_helper.py write' not in prompt


def test_cmd_grade_dry_run(monkeypatch, capsys):
    fake_db = _FakeDB([_job('job-a')])
    monkeypatch.setattr(helper, 'get_db', lambda: fake_db)
    monkeypatch.setattr(helper, '_read_candidate_inputs', lambda: ('resume facts', 'preference facts'))

    def _should_not_call(*_args, **_kwargs):
        raise AssertionError('_call_kimi_api should not be called in dry-run mode')

    monkeypatch.setattr(helper, '_call_kimi_api', _should_not_call)

    helper.cmd_grade(Namespace(job_id='job-a', thinking=True, dry_run=True, max_tokens=16384))
    out = capsys.readouterr().out
    assert 'JD GRADE - Title job-a at Company job-a' in out
    assert len(fake_db.upserts) == 0


def test_cmd_grade_api_failure(monkeypatch, capsys):
    fake_db = _FakeDB([_job('job-a')])
    monkeypatch.setattr(helper, 'get_db', lambda: fake_db)
    monkeypatch.setattr(helper, '_read_candidate_inputs', lambda: ('resume facts', 'preference facts'))
    monkeypatch.setattr(helper, '_call_kimi_api', lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError('api down')))

    with pytest.raises(SystemExit) as exc:
        helper.cmd_grade(Namespace(job_id='job-a', thinking=True, dry_run=False, max_tokens=16384))

    err = capsys.readouterr().err
    assert exc.value.code == 1
    assert 'Kimi API call failed' in err
    assert len(fake_db.upserts) == 0


def test_cmd_grade_malformed_json(monkeypatch, capsys):
    fake_db = _FakeDB([_job('job-a')])
    monkeypatch.setattr(helper, 'get_db', lambda: fake_db)
    monkeypatch.setattr(helper, '_read_candidate_inputs', lambda: ('resume facts', 'preference facts'))
    monkeypatch.setattr(helper, '_call_kimi_api', lambda *_args, **_kwargs: ('garbage response', None, 'stop'))

    with pytest.raises(SystemExit) as exc:
        helper.cmd_grade(Namespace(job_id='job-a', thinking=True, dry_run=False, max_tokens=16384))

    err = capsys.readouterr().err
    assert exc.value.code == 1
    assert 'failed to parse Kimi response as JSON' in err
    assert len(fake_db.upserts) == 0


def test_cmd_grade_valid_response(monkeypatch, capsys):
    fake_db = _FakeDB([_job('job-a')])
    monkeypatch.setattr(helper, 'get_db', lambda: fake_db)
    monkeypatch.setattr(helper, '_read_candidate_inputs', lambda: ('resume facts', 'preference facts'))
    monkeypatch.setattr(
        helper,
        '_call_kimi_api',
        lambda *_args, **_kwargs: (json.dumps(_valid_single_payload()), None, 'stop'),
    )

    helper.cmd_grade(Namespace(job_id='job-a', thinking=True, dry_run=False, max_tokens=16384))

    out = capsys.readouterr().out
    assert 'Wrote grades to requirement_matches for job=job-a, model=kimi' in out
    assert len(fake_db.upserts) == 1


def test_cmd_grade_stores_kimi_model(monkeypatch):
    fake_db = _FakeDB([_job('job-a')])
    monkeypatch.setattr(helper, 'get_db', lambda: fake_db)
    monkeypatch.setattr(helper, '_read_candidate_inputs', lambda: ('resume facts', 'preference facts'))
    monkeypatch.setattr(
        helper,
        '_call_kimi_api',
        lambda *_args, **_kwargs: (json.dumps(_valid_single_payload()), None, 'stop'),
    )

    helper.cmd_grade(Namespace(job_id='job-a', thinking=True, dry_run=False, max_tokens=16384))

    assert fake_db.upserts[0]['model'] == 'kimi'


def test_cmd_grade_truncated_response(monkeypatch, capsys):
    fake_db = _FakeDB([_job('job-a')])
    monkeypatch.setattr(helper, 'get_db', lambda: fake_db)
    monkeypatch.setattr(helper, '_read_candidate_inputs', lambda: ('resume facts', 'preference facts'))
    monkeypatch.setattr(
        helper,
        '_call_kimi_api',
        lambda *_args, **_kwargs: (json.dumps(_valid_single_payload()), None, 'length'),
    )

    helper.cmd_grade(Namespace(job_id='job-a', thinking=True, dry_run=False, max_tokens=16384))

    err = capsys.readouterr().err
    assert 'finish_reason=length' in err


def test_cmd_grade_batch_dry_run(monkeypatch, capsys):
    fake_db = _FakeDB([_job('job-a'), _job('job-b')])
    monkeypatch.setattr(helper, 'get_db', lambda: fake_db)
    monkeypatch.setattr(helper, '_read_candidate_inputs', lambda: ('resume facts', 'preference facts'))

    def _should_not_call(*_args, **_kwargs):
        raise AssertionError('_call_kimi_api should not be called in dry-run mode')

    monkeypatch.setattr(helper, '_call_kimi_api', _should_not_call)

    helper.cmd_grade_batch(
        Namespace(ids='job-a,job-b', thinking=True, dry_run=True, max_tokens=32768)
    )

    out = capsys.readouterr().out
    assert 'JD GRADE BATCH' in out
    assert 'JOB_ID: job-a' in out
    assert 'JOB_ID: job-b' in out
    assert len(fake_db.upserts) == 0


def test_cmd_grade_batch_valid_response(monkeypatch, capsys):
    fake_db = _FakeDB([_job('job-a'), _job('job-b')])
    monkeypatch.setattr(helper, 'get_db', lambda: fake_db)
    monkeypatch.setattr(helper, '_read_candidate_inputs', lambda: ('resume facts', 'preference facts'))

    payload = {'results': [_valid_result('job-a'), _valid_result('job-b')]}
    monkeypatch.setattr(helper, '_call_kimi_api', lambda *_args, **_kwargs: (json.dumps(payload), None, 'stop'))

    helper.cmd_grade_batch(
        Namespace(ids='job-a,job-b', thinking=True, dry_run=False, max_tokens=32768)
    )

    out = capsys.readouterr().out
    assert 'Wrote batch grades for 2 job(s), model=kimi' in out
    assert len(fake_db.upserts) == 2
    assert all(row['model'] == 'kimi' for row in fake_db.upserts)


def test_cmd_grade_batch_partial_failure(monkeypatch, capsys):
    fake_db = _FakeDB([_job('job-a'), _job('job-b')])
    monkeypatch.setattr(helper, 'get_db', lambda: fake_db)
    monkeypatch.setattr(helper, '_read_candidate_inputs', lambda: ('resume facts', 'preference facts'))

    bad = _valid_result('job-b')
    bad['grades'] = [bad['grades'][0]]
    payload = {'results': [_valid_result('job-a'), bad]}
    monkeypatch.setattr(helper, '_call_kimi_api', lambda *_args, **_kwargs: (json.dumps(payload), None, 'stop'))

    with pytest.raises(SystemExit) as exc:
        helper.cmd_grade_batch(
            Namespace(ids='job-a,job-b', thinking=True, dry_run=False, max_tokens=32768)
        )

    out = capsys.readouterr().out
    assert exc.value.code == 1
    assert len(fake_db.upserts) == 1
    assert '"job-a"' in out
    assert 'job-b' in out
    assert 'failed_ids=' in out
