"""Integration-style tests for cleanup_new_jobs bucket recalculation."""

from types import SimpleNamespace

from src.processing.data_cleanup import cleanup_new_jobs


class _SelectQuery:
    def __init__(self, rows):
        self._rows = rows
        self._ids = None

    def in_(self, field, values):
        if field != 'id':
            raise AssertionError(f'unexpected field: {field}')
        self._ids = set(values)
        return self

    def execute(self):
        data = []
        for row in self._rows.values():
            if self._ids is None or row['id'] in self._ids:
                data.append(dict(row))
        return SimpleNamespace(data=data, error=None)


class _UpsertQuery:
    def __init__(self, rows, payload):
        self._rows = rows
        self._payload = payload

    def execute(self):
        for record in self._payload:
            job_id = record.get('id')
            if job_id in self._rows:
                self._rows[job_id].update(record)
        return SimpleNamespace(data=None, error=None)


class _JobsTable:
    def __init__(self, rows):
        self._rows = rows

    def select(self, _fields):
        return _SelectQuery(self._rows)

    def upsert(self, payload, on_conflict=None):
        if on_conflict != 'id':
            raise AssertionError(f'unexpected on_conflict: {on_conflict}')
        return _UpsertQuery(self._rows, payload)


class _Client:
    def __init__(self, rows):
        self._jobs_table = _JobsTable(rows)

    def table(self, name):
        if name != 'jobs':
            raise AssertionError(f'unexpected table: {name}')
        return self._jobs_table


class _DB:
    def __init__(self, rows):
        self.client = _Client(rows)


def test_cleanup_new_jobs_recomputes_bad_non_null_bucket():
    rows = {
        'job-1': {
            'id': 'job-1',
            'salary_text': None,
            'salary_min': None,
            'salary_max': None,
            'location': 'Seattle, Washington, United States',
            'location_normalized': None,
            'location_bucket': 'austin',
        }
    }

    db = _DB(rows)
    stats = cleanup_new_jobs(['job-1'], db)

    assert stats['processed'] == 1
    assert stats['bucket_updated'] == 1
    assert rows['job-1']['location_bucket'] == 'seattle'
