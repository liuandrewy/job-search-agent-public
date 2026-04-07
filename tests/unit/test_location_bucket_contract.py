"""Explicit location bucket contract tests."""

from src.processing.filters import assign_location_bucket, assign_location_bucket_multi


def test_single_location_contract_precedence_austin_over_sf():
    assert assign_location_bucket('Austin, TX / San Francisco, CA') == 'austin'


def test_single_location_contract_unknown_returns_none():
    assert assign_location_bucket('United States') is None


def test_single_location_contract_seattle_returns_seattle():
    assert assign_location_bucket('Seattle, Washington, United States') == 'seattle'
    assert assign_location_bucket('Bellevue, WA') == 'seattle'
    assert assign_location_bucket('Redmond, WA') == 'seattle'
    assert assign_location_bucket('Seattle (Remote)') == 'seattle'


def test_single_location_contract_seattle_metro_cities():
    for city in ['Kirkland', 'Tacoma', 'Renton', 'Bothell', 'Woodinville', 'Issaquah', 'Everett']:
        assert assign_location_bucket(f'{city}, WA') == 'seattle', f'{city} should be seattle'


def test_single_location_contract_precedence_sf_over_seattle():
    assert assign_location_bucket('Seattle, WA or San Francisco, CA') == 'sf_ny'


def test_single_location_contract_precedence_austin_over_seattle():
    assert assign_location_bucket('Seattle, WA or Austin, TX') == 'austin'


def test_multi_location_contract_precedence_austin_over_sf():
    assert assign_location_bucket_multi(['Austin, TX', 'San Francisco, CA']) == 'austin'


def test_multi_location_contract_precedence_sf_over_seattle():
    assert assign_location_bucket_multi(['Seattle, WA', 'San Francisco, CA']) == 'sf_ny'


def test_multi_location_contract_precedence_austin_over_seattle():
    assert assign_location_bucket_multi(['Seattle, WA', 'Austin, TX']) == 'austin'


def test_multi_location_contract_seattle():
    assert assign_location_bucket_multi(['Seattle, WA']) == 'seattle'
    assert assign_location_bucket_multi(['Bellevue, WA', 'Redmond, WA']) == 'seattle'


def test_multi_location_contract_unknown_returns_none():
    assert assign_location_bucket_multi(['Costa Mesa, CA']) is None
