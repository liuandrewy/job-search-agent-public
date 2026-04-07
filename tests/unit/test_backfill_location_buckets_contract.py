"""Contract tests for canonical location bucket backfill helpers."""

import importlib.util
from pathlib import Path


def _load_module():
    module_path = Path(__file__).resolve().parents[2] / 'scripts' / 'backfill_location_buckets.py'
    spec = importlib.util.spec_from_file_location('backfill_location_buckets', module_path)
    module = importlib.util.module_from_spec(spec)
    assert spec is not None and spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_compute_bucket_uses_both_locations_list_and_location_with_austin_priority():
    mod = _load_module()
    job = {
        'location': 'San Francisco, CA',
        'location_normalized': 'Austin, TX',
        'locations_list': ['Austin, TX'],
    }
    assert mod._compute_bucket(job) == 'austin'


def test_compute_bucket_returns_austin_when_only_austin_matches():
    mod = _load_module()
    job = {
        'location': 'Austin, TX',
        'location_normalized': '',
        'locations_list': [],
    }
    assert mod._compute_bucket(job) == 'austin'


def test_compute_bucket_returns_remote_when_only_remote_matches():
    mod = _load_module()
    job = {
        'location': 'Remote (US)',
        'location_normalized': '',
        'locations_list': [],
    }
    assert mod._compute_bucket(job) == 'remote'


def test_compute_bucket_returns_seattle_for_seattle_locations():
    mod = _load_module()
    job = {
        'location': 'Seattle, Washington, United States',
        'location_normalized': '',
        'locations_list': ['Seattle, WA'],
    }
    assert mod._compute_bucket(job) == 'seattle'
