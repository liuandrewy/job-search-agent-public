"""Tests for slug_generator module."""

from src.utils.slug_generator import generate_slugs, SLUG_BLOCKLIST


class TestGenerateSlugs:

    def test_basic_slugs(self):
        result = generate_slugs("Fox Robotics")
        assert "fox-robotics" in result
        assert "foxrobotics" in result
        assert "fox" in result

    def test_suffix_removal(self):
        result = generate_slugs("Diligent Robotics Inc")
        assert "diligent-robotics" in result
        assert "diligentrobotics" in result
        # "Inc" should be stripped
        assert not any("inc" in s for s in result)

    def test_known_override(self):
        result = generate_slugs("Navan")
        assert result[0] == "tripactions"  # Override comes first
        assert "navan" in result

    def test_known_override_rigup(self):
        result = generate_slugs("RigUp")
        assert "rigup" in result
        assert "workrise" in result

    def test_blocklist(self):
        # "General Motors" would generate "general" as first-word slug
        result = generate_slugs("General Motors")
        assert "general" not in result
        # But should still have the full slug
        assert "general-motors" in result or "generalmotors" in result

    def test_single_word(self):
        result = generate_slugs("Bumble")
        assert "bumble" in result
        # Single word should not produce first-word variant (it's the same)
        assert len(set(result)) == len(result)  # No duplicates

    def test_dedup(self):
        result = generate_slugs("Braze")
        assert len(result) == len(set(result))

    def test_empty_input(self):
        assert generate_slugs("") == []
        assert generate_slugs("   ") == []

    def test_llc_suffix(self):
        result = generate_slugs("Acme Corp LLC")
        assert not any("llc" in s for s in result)

    def test_special_characters(self):
        result = generate_slugs("Take-Two Interactive Software")
        assert "taketwo" in result  # Known override
        assert result[0] == "taketwo"

    def test_blocklist_set(self):
        # Verify blocklist contains expected entries
        for word in ['general', 'new', 'apex', 'test', 'demo']:
            assert word in SLUG_BLOCKLIST

    def test_preserves_numbers(self):
        result = generate_slugs("2K")
        assert "2k" in result

    def test_realtor_com_override(self):
        result = generate_slugs("Realtor.com")
        assert "rdccareers" in result
