"""Shared parity fixture test for location bucket classification."""

import json
from pathlib import Path

import pytest

from src.processing.filters import assign_location_bucket


FIXTURE_PATH = Path(__file__).resolve().parents[1] / 'fixtures' / 'location_bucket_parity_cases.json'


with FIXTURE_PATH.open('r', encoding='utf-8-sig') as fh:
    SHARED_CASES = json.load(fh)['cases']


@pytest.mark.parametrize('case', SHARED_CASES, ids=[c['location'] for c in SHARED_CASES])
def test_location_bucket_matches_shared_fixture(case):
    assert assign_location_bucket(case['location']) == case['expected_bucket']

