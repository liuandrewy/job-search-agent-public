"""Tests for multi-location support (Option 4).

Tests extract_locations(), assign_location_bucket_multi(), and integration.
"""
import pytest
from src.processing.data_cleanup import extract_locations
from src.processing.filters import assign_location_bucket_multi


class TestExtractLocations:
    """Test extract_locations() function."""

    def test_single_location(self):
        """Single location should return list with one element."""
        assert extract_locations("San Francisco, CA") == ["San Francisco, CA"]
        assert extract_locations("Austin, TX") == ["Austin, TX"]
        assert extract_locations("New York, NY") == ["New York, NY"]

    def test_semicolon_separated(self):
        """Semicolon-separated locations should be extracted."""
        result = extract_locations("San Francisco, CA; New York, NY")
        assert len(result) == 2
        assert "San Francisco, CA" in result
        assert "New York, NY" in result

    def test_pipe_separated(self):
        """Pipe-separated locations should be extracted."""
        result = extract_locations("San Francisco, CA | New York, NY")
        assert len(result) == 2
        assert "San Francisco, CA" in result
        assert "New York, NY" in result

    def test_or_separated(self):
        """'or' keyword separated locations should be extracted."""
        result = extract_locations("Austin, TX or Remote")
        assert len(result) == 2
        assert "Austin, TX" in result
        assert "Remote (US)" in result

    def test_and_separated(self):
        """'and' keyword separated locations should be extracted."""
        result = extract_locations("New York, NY and Remote")
        assert len(result) == 2
        assert "New York, NY" in result

    def test_multiple_locations_deduplicated(self):
        """Duplicates should be removed."""
        result = extract_locations("Austin, TX; Austin, TX")
        assert result.count("Austin, TX") == 1

    def test_empty_string(self):
        """Empty string should return empty list."""
        assert extract_locations("") == []
        assert extract_locations(None) == []
        assert extract_locations("   ") == []

    def test_generic_multiple_locations(self):
        """Generic 'Multiple Locations' should return empty list."""
        assert extract_locations("Multiple Locations") == []

    def test_complex_multi_location(self):
        """Complex multi-location strings should be parsed correctly."""
        result = extract_locations("San Francisco, CA; New York, NY; Austin, TX")
        assert len(result) == 3
        assert "San Francisco, CA" in result
        assert "New York, NY" in result
        assert "Austin, TX" in result

    def test_preserves_order(self):
        """Order should be preserved (first location is primary)."""
        result = extract_locations("Austin, TX; San Francisco, CA")
        assert result[0] == "Austin, TX"
        assert result[1] == "San Francisco, CA"

    def test_ambiguous_city_without_state(self):
        """City without state code may be lost (known limitation)."""
        # "Cambridge" without state code won't match any normalization patterns
        result = extract_locations("New York, NY; Cambridge")
        assert "New York, NY" in result
        # Cambridge alone is not normalized

    def test_hybrid_format(self):
        """Hybrid locations should be normalized correctly."""
        result = extract_locations("Hybrid - San Francisco, CA")
        assert "Hybrid - San Francisco, CA" in result

    def test_remote_variants(self):
        """Various remote formats should be normalized."""
        result = extract_locations("Remote")
        assert len(result) > 0


class TestAssignLocationBucketMulti:
    """Test assign_location_bucket_multi() function."""

    def test_single_sf_ny_location(self):
        """Single SF/NY location should assign to 'sf_ny'."""
        assert assign_location_bucket_multi(["San Francisco, CA"]) == "sf_ny"
        assert assign_location_bucket_multi(["New York, NY"]) == "sf_ny"
        assert assign_location_bucket_multi(["Palo Alto, CA"]) == "sf_ny"

    def test_single_austin_location(self):
        """Single Austin location should assign to 'austin'."""
        assert assign_location_bucket_multi(["Austin, TX"]) == "austin"

    def test_single_remote_location(self):
        """Single remote location should assign to 'remote'."""
        assert assign_location_bucket_multi(["Remote (US)"]) == "remote"

    def test_single_excluded_location(self):
        """Single excluded city should return None."""
        assert assign_location_bucket_multi(["Chicago, IL"]) is None
        assert assign_location_bucket_multi(["Denver, CO"]) is None

    def test_multi_location_sf_ny_priority(self):
        """Austin should take priority over SF/NY in multi-location roles."""
        # Austin + SF -> Austin wins
        result = assign_location_bucket_multi(["Austin, TX", "San Francisco, CA"])
        assert result == "austin"

        # NY + Austin -> Austin wins
        result = assign_location_bucket_multi(["New York, NY", "Austin, TX"])
        assert result == "austin"

    def test_multi_location_austin_only(self):
        """Austin+Remote should assign to austin."""
        result = assign_location_bucket_multi(["Austin, TX", "Remote (US)"])
        assert result == "austin"

    def test_multi_location_sf_ny_cities(self):
        """Multiple SF/NY cities should assign to sf_ny."""
        result = assign_location_bucket_multi(["San Francisco, CA", "New York, NY", "Palo Alto, CA"])
        assert result == "sf_ny"

    def test_multi_location_excluded_cities(self):
        """Multiple excluded cities should return None."""
        result = assign_location_bucket_multi(["Chicago, IL", "Denver, CO", "Miami, FL"])
        assert result is None

    def test_multi_location_mixed_excluded_austin(self):
        """Excluded + Austin should assign to austin (Austin has highest precedence)."""
        result = assign_location_bucket_multi(["Seattle, WA", "Austin, TX"])
        assert result == "austin"

    def test_austin_beats_sf_ny(self):
        """Austin outranks SF/NY in multi-location precedence."""
        result = assign_location_bucket_multi(["Austin, TX", "San Francisco, CA"])
        assert result == "austin"

    def test_remote_is_lowest_priority(self):
        """Remote loses to all explicit city buckets (example: Seattle)."""
        result = assign_location_bucket_multi(["Remote (US)", "Seattle, WA"])
        assert result == "seattle"

    def test_austin_vs_remote_precedence(self):
        """Austin outranks remote in multi-location precedence."""
        result = assign_location_bucket_multi(["Austin, TX", "Remote (US)"])
        assert result == "austin"

    def test_empty_list(self):
        """Empty list should return None."""
        assert assign_location_bucket_multi([]) is None

    def test_none_values_skipped(self):
        """None values in list should be skipped."""
        result = assign_location_bucket_multi([None, "San Francisco, CA", None])
        assert result == "sf_ny"


class TestIntegration:
    """Integration tests for extract_locations + assign_location_bucket_multi."""

    def test_figma_example(self):
        """Test Figma case: San Francisco, CA; New York, NY."""
        locations = extract_locations("San Francisco, CA; New York, NY")
        bucket = assign_location_bucket_multi(locations)
        assert bucket == "sf_ny"

    def test_doordash_example(self):
        """Test DoorDash case: SF, NY, Seattle, Miami, LA, Denver, DC, Tempe, Chicago."""
        raw = "San Francisco, CA; New York, NY; Seattle, WA; Miami, FL; Los Angeles, CA; Denver, CO; Washington, DC; Tempe, AZ; Chicago, IL"
        locations = extract_locations(raw)
        bucket = assign_location_bucket_multi(locations)
        # Should be sf_ny (has SF), even though it has excluded cities
        assert bucket == "sf_ny"

    def test_stripe_example(self):
        """Test Stripe case: Remote, New York, or San Francisco."""
        raw = "Remote, New York, or San Francisco"
        locations = extract_locations(raw)
        bucket = assign_location_bucket_multi(locations)
        assert bucket == "sf_ny"

    def test_multi_location_with_remote(self):
        """Test multi-location with remote options."""
        raw = "Austin, TX or San Francisco, CA"
        locations = extract_locations(raw)
        assert len(locations) == 2
        bucket = assign_location_bucket_multi(locations)
        # Austin takes priority
        assert bucket == "austin"

    def test_austin_only_with_remote(self):
        """Test Austin-focused with remote option."""
        raw = "Austin, TX or Remote"
        locations = extract_locations(raw)
        bucket = assign_location_bucket_multi(locations)
        assert bucket == "austin"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
