"""Unit tests for identity Phase A instrumentation helpers."""

from src.processing.identity_phase_a import (
    build_identity_signals,
    canonicalize_url_key,
    normalize_company_name,
    score_identity_match,
)


def test_canonicalize_url_key_greenhouse_alias_domain():
    url = 'https://job-boards.greenhouse.io/airbnb/jobs/7531129?gh_jid=7531129'
    assert canonicalize_url_key(url) == 'https://boards.greenhouse.io/airbnb/jobs/7531129'


def test_canonicalize_url_key_custom_doordash_domain():
    url = 'https://careersatdoordash.com/jobs/senior-manager-strategic-growth---strategy-operations/6702001/'
    assert canonicalize_url_key(url) == 'https://boards.greenhouse.io/doordashusa/jobs/6702001'


def test_normalize_company_name_handles_aliases():
    assert normalize_company_name('GoMotive, Inc.') == 'motive'
    assert normalize_company_name('DoorDash USA') == 'doordash'


def test_build_identity_signals_prefers_ats_identity_key():
    job = {
        'source': 'greenhouse_api',
        'company_name': 'DoorDash',
        'title': 'Senior Manager, Strategic Growth - Strategy & Operations',
        'apply_url': 'https://careersatdoordash.com/jobs/senior-manager-strategic-growth---strategy-operations/6702001/',
        'external_id': '6702001',
    }
    signals = build_identity_signals(job)
    assert signals['ats_identity_key'] == 'greenhouse|doordashusa|6702001'
    assert signals['identity_key'] == signals['ats_identity_key']


def test_score_identity_match_strong_by_ats_key():
    incoming = {
        'ats_identity_key': 'greenhouse|airbnb|7531129',
        'canonical_url_key': 'https://boards.greenhouse.io/airbnb/jobs/7531129',
        'company_normalized': 'airbnb',
        'title_normalized': 'strategy and operations manager',
        'requisition_id': '7531129',
    }
    candidate = {
        'ats_identity_key': 'greenhouse|airbnb|7531129',
        'canonical_url_key': 'https://careers.airbnb.com/positions/7531129',
        'company_normalized': 'airbnb',
        'title_normalized': 'strategy and operations manager',
        'requisition_id': '7531129',
    }
    score = score_identity_match(incoming, candidate)
    assert score['decision'] == 'MERGE_STRONG'
    assert score['match_signal'] == 'ats_key'


def test_score_identity_match_medium_by_semantic_similarity():
    incoming = {
        'ats_identity_key': '',
        'canonical_url_key': 'https://example.com/jobs/1',
        'company_normalized': 'motive',
        'title_normalized': 'senior manager strategy and operations',
        'requisition_id': '',
    }
    candidate = {
        'ats_identity_key': '',
        'canonical_url_key': 'https://example.com/jobs/2',
        'company_normalized': 'motive',
        'title_normalized': 'senior manager strategy operations',
        'requisition_id': '',
    }
    score = score_identity_match(incoming, candidate)
    assert score['decision'] == 'MERGE_MEDIUM'
    assert score['match_signal'] == 'semantic'