"""Tests for fuzzy dedup utilities and merge logic."""

import pytest
from src.processing.fuzzy_dedup_utils import (
    normalize_title_for_dedup,
    normalize_company_for_dedup,
    compute_title_similarity,
    is_seniority_or_level_difference,
    is_false_positive_match,
    build_merge_groups,
)


# --- Title Normalization ---

class TestNormalizeTitleForDedup:
    def test_abbreviation_expansion(self):
        assert normalize_title_for_dedup("Sr. Ops Manager") == "senior operations manager"

    def test_vp_expansion(self):
        result = normalize_title_for_dedup("VP, Strategy & Ops")
        assert "vice president" in result
        assert "operations" in result

    def test_svp_expansion(self):
        result = normalize_title_for_dedup("SVP Operations")
        assert result == "senior vice president operations"

    def test_director_abbreviation(self):
        assert normalize_title_for_dedup("Dir. of Product") == "director of product"

    def test_strips_punctuation(self):
        result = normalize_title_for_dedup("Product Manager (Growth)")
        assert "(" not in result
        assert ")" not in result

    def test_collapses_whitespace(self):
        result = normalize_title_for_dedup("Product   Manager  -  Growth")
        assert "  " not in result

    def test_empty_string(self):
        assert normalize_title_for_dedup("") == ""
        assert normalize_title_for_dedup(None) == ""

    def test_idempotent(self):
        title = "Sr. Ops Manager - Analytics & Intelligence"
        first = normalize_title_for_dedup(title)
        second = normalize_title_for_dedup(first)
        assert first == second

    def test_dash_removal(self):
        result = normalize_title_for_dedup("Strategy & Operations - Senior Manager")
        assert " - " not in result

    def test_mgmt_expansion(self):
        assert "management" in normalize_title_for_dedup("Program Mgmt Lead")


# --- Company Normalization ---

class TestNormalizeCompanyForDedup:
    def test_strips_inc(self):
        assert normalize_company_for_dedup("Acme Inc.") == "acme"

    def test_strips_llc(self):
        assert normalize_company_for_dedup("Acme LLC") == "acme"

    def test_alias_map(self):
        assert normalize_company_for_dedup("GoMotive") == "motive"
        assert normalize_company_for_dedup("DoorDashUSA") == "doordash"

    def test_ampersand(self):
        result = normalize_company_for_dedup("Ben & Jerry's")
        # & → "and", then spaces stripped, apostrophe stripped
        assert result == "benandjerrys"

    def test_empty(self):
        assert normalize_company_for_dedup("") == ""
        assert normalize_company_for_dedup(None) == ""

    def test_case_insensitive(self):
        assert normalize_company_for_dedup("GOOGLE") == normalize_company_for_dedup("google")

    def test_strips_technologies(self):
        assert normalize_company_for_dedup("Acme Technologies") == "acme"


# --- Similarity ---

class TestComputeTitleSimilarity:
    def test_identical(self):
        assert compute_title_similarity("product manager", "product manager") == 1.0

    def test_empty(self):
        assert compute_title_similarity("", "product manager") == 0.0
        assert compute_title_similarity("product manager", "") == 0.0

    def test_similar(self):
        sim = compute_title_similarity(
            "senior product manager growth",
            "senior product manager growth analytics",
        )
        assert 0.8 < sim < 1.0

    def test_very_different(self):
        sim = compute_title_similarity(
            "senior product manager",
            "junior software engineer",
        )
        assert sim < 0.5

    def test_normalized_gtm_titles(self):
        """GTM S&O titles that differ only by source formatting should match."""
        a = normalize_title_for_dedup("GTM Strategy & Operations Manager - Analytics & Intelligence")
        b = normalize_title_for_dedup("GTM Strategy and Operations Manager - Analytics and Intelligence")
        assert compute_title_similarity(a, b) >= 0.95


# --- Seniority Guard ---

class TestIsSeniorityOrLevelDifference:
    def test_senior_vs_not(self):
        a = normalize_title_for_dedup("Senior Manager")
        b = normalize_title_for_dedup("Manager")
        assert is_seniority_or_level_difference(a, b) is True

    def test_level_ii_vs_iii(self):
        a = normalize_title_for_dedup("Strategy Manager II")
        b = normalize_title_for_dedup("Strategy Manager III")
        assert is_seniority_or_level_difference(a, b) is True

    def test_principal_vs_senior(self):
        a = normalize_title_for_dedup("Principal PM")
        b = normalize_title_for_dedup("Senior PM")
        assert is_seniority_or_level_difference(a, b) is True

    def test_director_vs_senior_director(self):
        a = normalize_title_for_dedup("Director of Operations")
        b = normalize_title_for_dedup("Senior Director of Operations")
        assert is_seniority_or_level_difference(a, b) is True

    def test_vp_vs_svp(self):
        a = normalize_title_for_dedup("VP Operations")
        b = normalize_title_for_dedup("SVP Operations")
        # After normalization: "vice president operations" vs "senior vice president operations"
        assert is_seniority_or_level_difference(a, b) is True

    def test_different_function_not_seniority(self):
        a = normalize_title_for_dedup("Strategy Manager")
        b = normalize_title_for_dedup("Strategy and Operations Manager")
        assert is_seniority_or_level_difference(a, b) is False

    def test_identical_titles(self):
        a = normalize_title_for_dedup("Product Manager")
        b = normalize_title_for_dedup("Product Manager")
        assert is_seniority_or_level_difference(a, b) is False

    def test_lead_vs_not(self):
        a = normalize_title_for_dedup("Lead Product Manager")
        b = normalize_title_for_dedup("Product Manager")
        assert is_seniority_or_level_difference(a, b) is True

    def test_associate_vs_not(self):
        a = normalize_title_for_dedup("Associate Product Manager")
        b = normalize_title_for_dedup("Product Manager")
        assert is_seniority_or_level_difference(a, b) is True

    def test_completely_different_titles(self):
        a = normalize_title_for_dedup("Software Engineer")
        b = normalize_title_for_dedup("Product Manager")
        assert is_seniority_or_level_difference(a, b) is False

    def test_staff_vs_senior(self):
        a = normalize_title_for_dedup("Staff Engineer")
        b = normalize_title_for_dedup("Senior Engineer")
        assert is_seniority_or_level_difference(a, b) is True


# --- False Positive Guard ---

class TestIsFalsePositiveMatch:
    def test_csuite_ceo_vs_coo(self):
        a = normalize_title_for_dedup("Chief of Staff to CEO")
        b = normalize_title_for_dedup("Chief of Staff to COO")
        assert is_false_positive_match(a, b) is True

    def test_csuite_cso_vs_cxo(self):
        a = normalize_title_for_dedup("Chief of Staff to the CSO")
        b = normalize_title_for_dedup("Chief of Staff to the CXO")
        assert is_false_positive_match(a, b) is True

    def test_csuite_cso_vs_cmo(self):
        a = normalize_title_for_dedup("Chief of Staff to the CSO")
        b = normalize_title_for_dedup("Chief of Staff to the CMO")
        assert is_false_positive_match(a, b) is True

    def test_same_csuite_not_flagged(self):
        a = normalize_title_for_dedup("Chief of Staff to CEO")
        b = normalize_title_for_dedup("Chief of Staff to the CEO")
        assert is_false_positive_match(a, b) is False

    def test_gtm_prefix_difference(self):
        a = normalize_title_for_dedup("Strategy and Operations Manager")
        b = normalize_title_for_dedup("GTM Strategy and Operations Manager")
        assert is_false_positive_match(a, b) is True

    def test_no_prefix_difference(self):
        a = normalize_title_for_dedup("Strategy and Operations Manager")
        b = normalize_title_for_dedup("Strategy and Operations Manager")
        assert is_false_positive_match(a, b) is False

    def test_location_tag_ny_vs_sf(self):
        a = normalize_title_for_dedup("Product Manager (NY)")
        b = normalize_title_for_dedup("Product Manager (SF)")
        assert is_false_positive_match(a, b) is True

    def test_same_location_tag(self):
        a = normalize_title_for_dedup("Product Manager (NY)")
        b = normalize_title_for_dedup("Product Manager (NY)")
        assert is_false_positive_match(a, b) is False

    def test_completely_different_not_flagged(self):
        """Non-matching titles shouldn't trigger false positive (they won't pass threshold anyway)."""
        a = normalize_title_for_dedup("Software Engineer")
        b = normalize_title_for_dedup("Product Manager")
        assert is_false_positive_match(a, b) is False


# --- Merge Groups ---

class TestBuildMergeGroups:
    def _job(self, title, job_id="1", source="greenhouse_api"):
        return {"id": job_id, "title": title, "source": source}

    def test_exact_match_forms_group(self):
        jobs = [
            self._job("Product Manager", "a"),
            self._job("Product Manager", "b"),
        ]
        groups = build_merge_groups(jobs, threshold=0.95)
        assert len(groups) == 1
        assert len(groups[0]) == 2

    def test_no_match_below_threshold(self):
        jobs = [
            self._job("Product Manager", "a"),
            self._job("Software Engineer", "b"),
        ]
        groups = build_merge_groups(jobs, threshold=0.95)
        assert len(groups) == 0

    def test_seniority_guard_prevents_merge(self):
        jobs = [
            self._job("Senior Manager", "a"),
            self._job("Manager", "b"),
        ]
        groups = build_merge_groups(jobs, threshold=0.95)
        assert len(groups) == 0

    def test_transitive_closure(self):
        """A matches B and B matches C → all three in one group."""
        jobs = [
            self._job("GTM Strategy and Operations Manager Analytics", "a"),
            self._job("GTM Strategy and Operations Manager  Analytics", "b"),  # extra space
            self._job("GTM Strategy and Operations Manager Analytics ", "c"),  # trailing space
        ]
        groups = build_merge_groups(jobs, threshold=0.95)
        assert len(groups) == 1
        assert len(groups[0]) == 3

    def test_single_job_no_group(self):
        jobs = [self._job("Product Manager", "a")]
        groups = build_merge_groups(jobs, threshold=0.95)
        assert len(groups) == 0

    def test_empty_list(self):
        groups = build_merge_groups([], threshold=0.95)
        assert len(groups) == 0

    def test_level_difference_not_merged(self):
        jobs = [
            self._job("Strategy Manager II", "a"),
            self._job("Strategy Manager III", "b"),
        ]
        groups = build_merge_groups(jobs, threshold=0.95)
        assert len(groups) == 0

    def test_abbreviation_variants_merge(self):
        """Sr. and Senior should match after normalization."""
        jobs = [
            self._job("Sr. Product Manager", "a"),
            self._job("Senior Product Manager", "b"),
        ]
        groups = build_merge_groups(jobs, threshold=0.95)
        assert len(groups) == 1

    def test_csuite_different_roles_not_merged(self):
        """Chief of Staff to CEO vs COO should NOT merge."""
        jobs = [
            self._job("Chief of Staff to CEO", "a"),
            self._job("Chief of Staff to COO", "b"),
        ]
        groups = build_merge_groups(jobs, threshold=0.95)
        assert len(groups) == 0

    def test_gtm_prefix_not_merged(self):
        """S&O Manager vs GTM S&O Manager should NOT merge."""
        jobs = [
            self._job("Strategy and Operations Manager", "a"),
            self._job("GTM Strategy and Operations Manager", "b"),
        ]
        groups = build_merge_groups(jobs, threshold=0.95)
        assert len(groups) == 0

    def test_location_tag_not_merged(self):
        """PM (NY) vs PM (SF) should NOT merge."""
        jobs = [
            self._job("Product Manager (NY)", "a"),
            self._job("Product Manager (SF)", "b"),
        ]
        groups = build_merge_groups(jobs, threshold=0.95)
        assert len(groups) == 0
