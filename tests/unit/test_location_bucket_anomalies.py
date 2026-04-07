"""Tests for location bucket anomaly helpers."""

from src.processing.location_bucket_anomalies import DEFAULT_ANOMALY_TERMS, find_location_term_hits


def test_default_anomaly_terms_include_required_cities():
    # seattle is no longer in EXCLUDED_CITIES (it has its own bucket now)
    assert 'seattle' not in DEFAULT_ANOMALY_TERMS
    assert 'costa mesa' in DEFAULT_ANOMALY_TERMS


def test_find_location_term_hits_detects_terms_case_insensitively():
    hits = find_location_term_hits('Denver, CO / Costa Mesa, CA', DEFAULT_ANOMALY_TERMS)
    assert 'denver' in hits
    assert 'costa mesa' in hits
