"""Tests for location normalization edge cases in data cleanup."""

from src.processing.data_cleanup import normalize_location


def test_normalize_location_preserves_remote_intent_with_city_context():
    """Remote + city/state should remain remote, not collapse to city-only."""
    assert normalize_location("Remote - US, Ann Arbor, MI") == "Remote (US)"


def test_normalize_location_remote_mexico_stays_non_us_remote():
    """Non-US remote qualifiers should never become Remote (US)."""
    assert normalize_location("Remote - Mexico") == "Remote"
