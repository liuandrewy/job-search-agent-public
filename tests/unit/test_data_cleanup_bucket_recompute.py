"""Tests for location bucket recompute behavior in data cleanup."""

from types import SimpleNamespace
from unittest.mock import MagicMock

from src.processing.data_cleanup import cleanup_new_jobs


def test_cleanup_new_jobs_clears_incorrect_bucket_when_recomputed_none():
    job = {
        'id': 'job-1',
        'salary_text': None,
        'salary_min': None,
        'salary_max': None,
        'location': 'United States',
        'location_normalized': None,
        'location_bucket': 'austin',
    }

    table = MagicMock()
    table.select.return_value.in_.return_value.execute.return_value = SimpleNamespace(
        data=[job],
        error=None,
    )
    table.upsert.return_value.execute.return_value = SimpleNamespace(
        data=None,
        error=None,
    )

    db = MagicMock()
    db.client.table.return_value = table

    stats = cleanup_new_jobs(['job-1'], db)

    assert stats['bucket_updated'] == 1
    table.upsert.assert_called()
    upsert_records = table.upsert.call_args.args[0]
    assert any(
        record.get('id') == 'job-1' and record.get('location_bucket') is None
        for record in upsert_records
    )
