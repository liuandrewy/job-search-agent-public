"""Unit tests for context-aware title exclusions and location filters.

Tests the fixes for false positives in:
- Title filtering (context-specific exclusions)
- Location filtering (empty location handling)
"""

import pytest
from unittest.mock import patch, MagicMock


class TestContextAwareExclusions:
    """Test context-specific title exclusion patterns."""

    def test_retail_operations_excluded(self):
        """Verify 'RETAIL STONE YARD - OPERATIONS MANAGER' is excluded.

        Even though 'operations' is an inclusion keyword, the presence of
        'retail' should trigger context-exclusion and exclude the job.
        """
        from src.processing.filters import has_context_exclusion, compute_title_filter_pass

        title = "RETAIL STONE YARD - OPERATIONS MANAGER - FORKLIFT"

        # Should be excluded by context
        assert has_context_exclusion(title) == True

        # Should fail the overall title filter
        assert compute_title_filter_pass(title) == False

    def test_recruiting_program_manager_excluded(self):
        """Verify 'University Recruiting Program Manager' is excluded.

        Even though 'program manager' is an inclusion keyword, the presence
        of 'recruiting' should trigger context-exclusion and exclude the job.
        """
        from src.processing.filters import has_context_exclusion, compute_title_filter_pass

        title = "University Recruiting Program Manager"

        # Should be excluded by context
        assert has_context_exclusion(title) == True

        # Should fail the overall title filter
        assert compute_title_filter_pass(title) == False

    def test_campus_recruiting_excluded(self):
        """Verify campus recruiting program manager roles are excluded."""
        from src.processing.filters import has_context_exclusion

        title = "Campus Recruiting Program Manager"
        assert has_context_exclusion(title) == True

    def test_talent_acquisition_program_manager_excluded(self):
        """Verify talent acquisition program manager roles are excluded."""
        from src.processing.filters import has_context_exclusion

        title = "Talent Acquisition Program Manager"
        assert has_context_exclusion(title) == True

    def test_warehouse_operations_excluded(self):
        """Verify warehouse operations roles are excluded."""
        from src.processing.filters import has_context_exclusion

        title = "Warehouse Operations Manager"
        assert has_context_exclusion(title) == True

    def test_store_operations_excluded(self):
        """Verify store operations roles are excluded."""
        from src.processing.filters import has_context_exclusion

        title = "Store Operations Manager"
        assert has_context_exclusion(title) == True

    def test_logistics_operations_excluded(self):
        """Verify logistics operations roles are excluded."""
        from src.processing.filters import has_context_exclusion

        title = "Logistics Operations Manager"
        assert has_context_exclusion(title) == True

    def test_store_general_manager_excluded(self):
        """Verify retail/store general manager roles are excluded."""
        from src.processing.filters import has_context_exclusion

        title = "Store General Manager"
        assert has_context_exclusion(title) == True

    def test_restaurant_general_manager_excluded(self):
        """Verify restaurant general manager roles are excluded."""
        from src.processing.filters import has_context_exclusion

        title = "Restaurant General Manager"
        assert has_context_exclusion(title) == True

    def test_property_general_manager_excluded(self):
        """Verify property general manager roles are excluded."""
        from src.processing.filters import has_context_exclusion

        title = "Property General Manager"
        assert has_context_exclusion(title) == True

    def test_business_operations_passes(self):
        """Verify legitimate 'Business Operations Manager' still passes.

        Context exclusion should NOT trigger for pure business operations
        roles (no disqualifying context like 'retail', 'warehouse', etc.).
        """
        from src.processing.filters import has_context_exclusion, compute_title_filter_pass

        title = "Business Operations Manager"

        # Should NOT be excluded by context
        assert has_context_exclusion(title) == False

        # Should pass the overall title filter
        assert compute_title_filter_pass(title) == True

    def test_international_rescue_preserved(self):
        """Verify 'International Business Operations Manager' still passes.

        This tests that the rescue logic is preserved: even with an
        'intern' substring (excluded), the inclusion of 'business operations'
        should keep it, and there's no disqualifying context.
        """
        from src.processing.filters import has_context_exclusion, compute_title_filter_pass

        title = "International Business Operations Manager"

        # Should NOT be excluded by context
        assert has_context_exclusion(title) == False

        # Should pass the overall title filter (rescue works)
        assert compute_title_filter_pass(title) == True

    def test_strategy_operations_passes(self):
        """Verify 'Strategy & Operations Manager' passes."""
        from src.processing.filters import has_context_exclusion, compute_title_filter_pass

        title = "Strategy & Operations Manager"

        assert has_context_exclusion(title) == False
        assert compute_title_filter_pass(title) == True

    def test_operations_manager_aws_passes(self):
        """Verify legitimate 'Operations Manager - AWS' passes."""
        from src.processing.filters import has_context_exclusion, compute_title_filter_pass

        title = "Operations Manager - AWS"

        assert has_context_exclusion(title) == False
        assert compute_title_filter_pass(title) == True

    def test_program_manager_software_passes(self):
        """Verify legitimate 'Program Manager - Software' passes."""
        from src.processing.filters import has_context_exclusion, compute_title_filter_pass

        title = "Program Manager - Software"

        assert has_context_exclusion(title) == False
        assert compute_title_filter_pass(title) == True

    def test_chief_of_staff_passes(self):
        """Verify 'Chief of Staff' always passes."""
        from src.processing.filters import has_context_exclusion, compute_title_filter_pass

        title = "Chief of Staff"

        assert has_context_exclusion(title) == False
        assert compute_title_filter_pass(title) == True

    def test_customer_support_program_manager_excluded(self):
        """Verify 'Program Manager - Customer Support' is excluded.

        Bug #1: Customer support program manager roles should be filtered
        because they are support/success roles, not strategy & operations.
        Example: Samsara "Program Manager – Customer Support Transformation"
        """
        from src.processing.filters import has_context_exclusion, compute_title_filter_pass

        title = "Program Manager - Customer Support"

        # Should be excluded by context
        assert has_context_exclusion(title) == True

        # Should fail the overall title filter
        assert compute_title_filter_pass(title) == False

    def test_customer_success_program_manager_excluded(self):
        """Verify 'Senior Program Manager, Digital Customer Success' is excluded."""
        from src.processing.filters import has_context_exclusion

        title = "Senior Program Manager, Digital Customer Success"
        assert has_context_exclusion(title) == True

    def test_customer_service_program_manager_excluded(self):
        """Verify 'Program Manager, Customer Service' is excluded."""
        from src.processing.filters import has_context_exclusion

        title = "Program Manager, Customer Service"
        assert has_context_exclusion(title) == True

    def test_customer_experience_program_manager_excluded(self):
        """Verify 'Customer Experience Program Manager' is excluded."""
        from src.processing.filters import has_context_exclusion

        title = "Customer Experience Program Manager"
        assert has_context_exclusion(title) == True

    def test_customer_success_enablement_program_manager_excluded(self):
        """Verify 'Customer Success Enablement Program Manager' is excluded."""
        from src.processing.filters import has_context_exclusion, compute_title_filter_pass

        title = "Customer Success Enablement Program Manager"
        assert has_context_exclusion(title) == True
        assert compute_title_filter_pass(title) == False


class TestLocationFilterEmptyHandling:
    """Test location filter handling for empty/null locations."""

    def test_empty_location_filtered(self):
        """Verify jobs with empty location are filtered out."""
        from src.processing.filters import filter_by_location

        jobs = [
            {'title': 'PM', 'location': ''},
            {'title': 'PM', 'location': 'Austin, TX'},
        ]

        result = filter_by_location(jobs)

        # Only the Austin job should pass
        assert len(result) == 1
        assert result[0]['title'] == 'PM'
        assert result[0]['location'] == 'Austin, TX'
        assert result[0]['location_bucket'] == 'austin'

    def test_none_location_filtered(self):
        """Verify jobs with None location are filtered out."""
        from src.processing.filters import filter_by_location

        jobs = [
            {'title': 'PM', 'location': None},
            {'title': 'PM', 'location': 'Remote (US)'},
        ]

        result = filter_by_location(jobs)

        # Only the Remote job should pass
        assert len(result) == 1
        assert result[0]['location'] == 'Remote (US)'
        assert result[0]['location_bucket'] == 'remote'

    def test_missing_location_key_filtered(self):
        """Verify jobs without location key are filtered out."""
        from src.processing.filters import filter_by_location

        jobs = [
            {'title': 'PM'},  # No location key
            {'title': 'PM', 'location': 'Austin, TX'},
        ]

        result = filter_by_location(jobs)

        # Only the Austin job should pass
        assert len(result) == 1
        assert result[0]['location'] == 'Austin, TX'

    def test_austin_locations_pass(self):
        """Verify Austin locations pass through location filter."""
        from src.processing.filters import filter_by_location

        jobs = [
            {'title': 'PM', 'location': 'Austin, TX'},
            {'title': 'PM', 'location': 'Austin, Texas'},
            {'title': 'PM', 'location': 'Remote (Austin, TX)'},
        ]

        result = filter_by_location(jobs)

        assert len(result) == 3
        for job in result:
            assert job['location_bucket'] == 'austin'

    def test_remote_us_pass(self):
        """Verify US Remote locations pass through location filter."""
        from src.processing.filters import filter_by_location

        jobs = [
            {'title': 'PM', 'location': 'Remote (US)'},
            {'title': 'PM', 'location': 'Anywhere, USA'},
        ]

        result = filter_by_location(jobs)

        assert len(result) == 2
        for job in result:
            assert job['location_bucket'] == 'remote'

    def test_non_us_remote_filtered(self):
        """Verify non-US Remote locations are filtered."""
        from src.processing.filters import filter_by_location

        jobs = [
            {'title': 'PM', 'location': 'Remote (UK)'},
            {'title': 'PM', 'location': 'Anywhere, Europe'},
            {'title': 'PM', 'location': 'Austin, TX'},
        ]

        result = filter_by_location(jobs)

        # Only Austin should pass
        assert len(result) == 1
        assert result[0]['location'] == 'Austin, TX'

    def test_excluded_cities_filtered(self):
        """Verify excluded cities (outside SF/NY/Seattle/Austin) are filtered."""
        from src.processing.filters import filter_by_location

        jobs = [
            {'title': 'PM', 'location': 'Chicago, IL'},
            {'title': 'PM', 'location': 'Seattle, WA'},
            {'title': 'PM', 'location': 'Denver, CO'},
            {'title': 'PM', 'location': 'Austin, TX'},
        ]

        result = filter_by_location(jobs)

        # Austin and Seattle should pass (Seattle has its own bucket now)
        assert len(result) == 2
        locations = {r['location'] for r in result}
        assert 'Austin, TX' in locations
        assert 'Seattle, WA' in locations

    def test_sf_ny_locations_pass(self):
        """Verify SF/NY locations pass through location filter."""
        from src.processing.filters import filter_by_location

        jobs = [
            {'title': 'PM', 'location': 'San Francisco, CA'},
            {'title': 'PM', 'location': 'New York, NY'},
            {'title': 'PM', 'location': 'Palo Alto, CA'},
        ]

        result = filter_by_location(jobs)

        assert len(result) == 3
        for job in result:
            assert job['location_bucket'] == 'sf_ny'


class TestExcludedCitiesSoCalRegression:
    """Regression tests for SoCal excluded city handling in remote bucket assignment."""

    @pytest.fixture(autouse=True)
    def patch_location_constants(self, monkeypatch):
        from src.processing import filters

        monkeypatch.setattr(filters, 'LOCAL_PATTERNS', ['austin', 'texas'])
        monkeypatch.setattr(filters, 'REMOTE_PATTERNS', ['remote', 'anywhere'])
        monkeypatch.setattr(filters, 'NON_US_INDICATORS', ['uk', 'europe', 'canada', 'india'])
        monkeypatch.setattr(filters, 'SF_NY_PATTERNS', ['san francisco', 'new york', 'nyc'])
        monkeypatch.setattr(filters, 'EXCLUDED_CITIES', [
            'chicago', 'denver', 'boston', 'los angeles', 'miami', 'atlanta',
            'portland', 'dallas', 'houston', 'san antonio', 'philadelphia', 'washington dc',
            'detroit', 'minneapolis', 'charlotte', 'nashville', 'phoenix', 'san diego',
            'raleigh', 'pittsburgh', 'columbus', 'indianapolis', 'salt lake city',
            'costa mesa', 'irvine', 'newport beach', 'santa ana', 'anaheim',
            'huntington beach', 'fullerton', 'orange', 'tustin', 'mission viejo',
            'long beach', 'santa monica', 'pasadena', 'culver city', 'burbank',
            'glendale', 'torrance', 'el segundo',
            'sacramento', 'fresno', 'riverside', 'bakersfield', 'stockton', 'modesto',
        ])

    def test_socal_remote_is_filtered(self):
        from src.processing.filters import assign_location_bucket

        assert assign_location_bucket("Costa Mesa, CA (Remote)") is None

    def test_socal_remote_slash(self):
        from src.processing.filters import assign_location_bucket

        assert assign_location_bucket("Remote / Costa Mesa") is None

    def test_irvine_remote_is_filtered(self):
        from src.processing.filters import assign_location_bucket

        assert assign_location_bucket("Irvine, CA (Remote)") is None

    def test_multi_location_socal_remote(self):
        from src.processing.filters import assign_location_bucket_multi

        assert assign_location_bucket_multi(["Costa Mesa, CA", "Remote (US)"]) is None

    def test_socal_without_remote_is_filtered(self):
        from src.processing.filters import assign_location_bucket

        assert assign_location_bucket("Costa Mesa, CA") is None

    def test_austin_still_passes(self):
        from src.processing.filters import assign_location_bucket

        assert assign_location_bucket("Austin, TX") == 'austin'

    def test_remote_us_still_passes(self):
        from src.processing.filters import assign_location_bucket

        assert assign_location_bucket("Remote (US)") == 'remote'


class TestNonUSRemoteLocationHandling:
    """Test non-US remote location detection and proper normalization.

    Bug #2: Non-US remote jobs like "Remote - Mexico" were being assigned
    to remote bucket due to double normalization in data_cleanup.py.
    The fix ensures extract_locations receives raw locations so country context
    is preserved through the first normalize_location call.
    """

    def test_remote_mexico_normalized_correctly(self):
        """Verify 'Remote - Mexico' is normalized to 'Remote' (not 'Remote (US)')."""
        from src.processing.data_cleanup import extract_locations

        location = "Remote - Mexico"
        locations = extract_locations(location)

        # Should extract as "Remote" (non-US indicator preserved, not defaulting to US)
        assert locations == ["Remote"], f"Expected ['Remote'], got {locations}"
        assert "Remote (US)" not in locations

    def test_remote_canada_normalized_correctly(self):
        """Verify 'Remote - Canada' is normalized to 'Remote' (not 'Remote (US)')."""
        from src.processing.data_cleanup import extract_locations

        location = "Remote - Canada"
        locations = extract_locations(location)

        # Should detect Canada and return "Remote" (not "Remote (US)")
        assert locations == ["Remote"]
        assert "Remote (US)" not in locations

    def test_remote_uk_normalized_correctly(self):
        """Verify 'Remote - UK' is normalized correctly."""
        from src.processing.data_cleanup import extract_locations

        location = "Remote - UK"
        locations = extract_locations(location)

        # Should detect UK and return "Remote" (not "Remote (US)")
        assert locations == ["Remote"]
        assert "Remote (US)" not in locations

    def test_remote_europe_normalized_correctly(self):
        """Verify 'Remote - Europe' is normalized correctly."""
        from src.processing.data_cleanup import extract_locations

        location = "Remote - Europe"
        locations = extract_locations(location)

        # Should detect Europe and return "Remote" (not "Remote (US)")
        assert locations == ["Remote"]
        assert "Remote (US)" not in locations

    def test_remote_us_defaults_to_us(self):
        """Verify 'Remote (US)' and bare 'Remote (US)' patterns return 'Remote (US)'."""
        from src.processing.data_cleanup import extract_locations

        # With explicit US indicator
        locations = extract_locations("Remote (US)")
        assert locations == ["Remote (US)"]

    def test_bare_remote_defaults_to_us(self):
        """Verify bare 'Remote' defaults to 'Remote (US)' (no non-US indicators)."""
        from src.processing.data_cleanup import extract_locations

        locations = extract_locations("Remote")
        # Bare "Remote" with no country context defaults to US
        assert locations == ["Remote (US)"]

    def test_raw_location_not_normalized_twice(self):
        """Verify the core fix: extract_locations uses raw location, preventing double normalization.

        This is the key behavioral difference from the bug:
        - With bug: location → location_normalized="Remote" → extract_locations(normalized)
                    → normalize("Remote") again → "Remote (US)" ❌
        - With fix:  location → extract_locations(raw) → normalize("Remote - Mexico")
                    → "Remote" (preserves country context) ✓
        """
        from src.processing.data_cleanup import extract_locations

        # Raw location with country: should detect and NOT default to US
        locations_raw = extract_locations("Remote - Mexico")
        assert locations_raw == ["Remote"]

        # Bare location: defaults to US (no country context)
        locations_bare = extract_locations("Remote")
        assert locations_bare == ["Remote (US)"]

        # These should be different - that's the fix
        assert locations_raw != locations_bare


class TestFilterByTitleExclusionRescueLogic:
    """Test the refined rescue logic with context exclusions."""

    def test_rescue_with_context_exclusion_blocked(self):
        """Verify rescue is blocked when context exclusion matches.

        Title "RETAIL OPERATIONS MANAGER" has:
        - Exclusion match: (none directly, but could have "retail")
        - Inclusion match: "operations"
        - Context exclusion match: "operations" + "retail"

        Should NOT be rescued due to context exclusion.
        """
        from src.processing.filters import filter_by_title_exclusion

        jobs = [
            {'title': 'RETAIL OPERATIONS MANAGER'},
        ]

        result = filter_by_title_exclusion(jobs)

        # Should be filtered out
        assert len(result) == 0

    def test_rescue_without_context_exclusion_allowed(self):
        """Verify rescue is allowed when no context exclusion matches.

        Title "International Business Operations Manager" has:
        - Exclusion match: "intern" (in "international")
        - Inclusion match: "business operations"
        - Context exclusion match: None (no disqualifying context)

        Should be rescued.
        """
        from src.processing.filters import filter_by_title_exclusion

        jobs = [
            {'title': 'International Business Operations Manager'},
        ]

        result = filter_by_title_exclusion(jobs)

        # Should be rescued and pass through
        assert len(result) == 1

    def test_no_exclusion_always_passes(self):
        """Verify jobs with no exclusions always pass."""
        from src.processing.filters import filter_by_title_exclusion

        jobs = [
            {'title': 'Chief of Staff'},
            {'title': 'Strategy Manager'},
            {'title': 'Business Operations Manager'},
        ]

        result = filter_by_title_exclusion(jobs)

        assert len(result) == 3

    def test_context_exclusion_with_no_inclusion_excluded(self):
        """Verify context-excluded jobs are filtered even without inclusion match.

        "Store General Manager" has both 'general manager' (inclusion keyword) and 'store' (context qualifier),
        so the context exclusion applies and blocks the rescue.
        """
        from src.processing.filters import filter_by_title_exclusion

        jobs = [
            {'title': 'Store General Manager'},  # Has context exclusion but no standard exclusion match
        ]

        result = filter_by_title_exclusion(jobs)

        assert len(result) == 0


class TestTitleFilterPassComputation:
    """Test compute_title_filter_pass() with all edge cases."""

    def test_empty_title_fails(self):
        """Verify empty titles fail."""
        from src.processing.filters import compute_title_filter_pass

        assert compute_title_filter_pass('') == False
        assert compute_title_filter_pass(None) == False
        assert compute_title_filter_pass('   ') == False

    def test_excluded_only_fails(self):
        """Verify titles with only exclusions fail."""
        from src.processing.filters import compute_title_filter_pass

        assert compute_title_filter_pass('Junior Engineer') == False
        assert compute_title_filter_pass('Marketing Manager') == False

    def test_inclusion_only_passes(self):
        """Verify titles with inclusions pass."""
        from src.processing.filters import compute_title_filter_pass

        assert compute_title_filter_pass('Chief of Staff') == True
        assert compute_title_filter_pass('Business Operations Manager') == True

    def test_inclusion_and_exclusion_passes(self):
        """Verify titles with both inclusion and exclusion keywords pass.

        Unless there's a context exclusion.
        """
        from src.processing.filters import compute_title_filter_pass

        # "International" has "intern" but has "business operations"
        assert compute_title_filter_pass('International Business Operations Manager') == True

    def test_context_exclusion_fails(self):
        """Verify titles with context exclusions fail."""
        from src.processing.filters import compute_title_filter_pass

        # Even though "operations" is included, "retail" is a context disqualifier
        assert compute_title_filter_pass('Retail Operations Manager') == False


class TestIndeedFilterQualityFixes:
    """Regression tests for Indeed filter quality issues surfaced in Feb 2026 validation run.

    Covers:
    - Culinary/hospitality ops false positives
    - head of <non-ops> false positives
    - strategic rescue abuse (account exec / account manager bypass)
    - general manager hospitality false positives
    """

    # ---- operations context: new hospitality/culinary disqualifiers ----

    def test_culinary_operations_excluded(self):
        """Director of Culinary Operations should be excluded."""
        from src.processing.filters import has_context_exclusion, compute_title_filter_pass
        title = "Director of Culinary Operations"
        assert has_context_exclusion(title) == True
        assert compute_title_filter_pass(title) == False

    def test_hotel_operations_manager_excluded(self):
        """OPERATIONS MANAGER at a hotel context should be excluded."""
        from src.processing.filters import has_context_exclusion, compute_title_filter_pass
        title = "OPERATIONS MANAGER - DR Hotel"
        assert has_context_exclusion(title) == True
        assert compute_title_filter_pass(title) == False

    def test_brewhouse_operations_manager_excluded(self):
        """Operations Manager at brewery/brewhouse should be excluded."""
        from src.processing.filters import has_context_exclusion, compute_title_filter_pass
        title = "Operations Manager - Flix Brewhouse"
        assert has_context_exclusion(title) == True
        assert compute_title_filter_pass(title) == False

    def test_copack_production_operations_excluded(self):
        """Operations Manager, CoPack Production should be excluded."""
        from src.processing.filters import has_context_exclusion, compute_title_filter_pass
        title = "Operations Manager, CoPack Production"
        assert has_context_exclusion(title) == True
        assert compute_title_filter_pass(title) == False

    def test_transportation_operations_excluded(self):
        """VP of Transportation Operations should be excluded."""
        from src.processing.filters import has_context_exclusion, compute_title_filter_pass
        title = "VP of Transportation Operations"
        assert has_context_exclusion(title) == True
        assert compute_title_filter_pass(title) == False

    def test_pickup_operations_excluded(self):
        """Manager, Customer Pickup Operations should be excluded."""
        from src.processing.filters import has_context_exclusion, compute_title_filter_pass
        title = "Manager, Customer Pickup Operations"
        assert has_context_exclusion(title) == True
        assert compute_title_filter_pass(title) == False

    def test_community_programs_operations_specialist_excluded(self):
        """Community Programs Operations Specialist should be excluded."""
        from src.processing.filters import has_context_exclusion, compute_title_filter_pass
        title = "Community Programs Operations Specialist"
        assert has_context_exclusion(title) == True
        assert compute_title_filter_pass(title) == False

    def test_school_operations_excluded(self):
        """School district / school operations coordinator should be excluded."""
        from src.processing.filters import has_context_exclusion, compute_title_filter_pass
        title = "School Operations Coordinator"
        assert has_context_exclusion(title) == True
        assert compute_title_filter_pass(title) == False

    # ---- head of: non-ops heads should be excluded ----

    def test_head_of_people_excluded(self):
        """Head of People should be excluded."""
        from src.processing.filters import has_context_exclusion, compute_title_filter_pass
        title = "Head of People"
        assert has_context_exclusion(title) == True
        assert compute_title_filter_pass(title) == False

    def test_head_of_chaos_management_excluded(self):
        """Head of Chaos Management (aka Personal Assistant) should be excluded."""
        from src.processing.filters import has_context_exclusion, compute_title_filter_pass
        title = "Head of Chaos Management (aka Personal Assistant to Two Founders)"
        assert has_context_exclusion(title) == True
        assert compute_title_filter_pass(title) == False

    def test_head_of_hr_excluded(self):
        """Head of HR should be excluded."""
        from src.processing.filters import has_context_exclusion
        title = "Head of HR"
        assert has_context_exclusion(title) == True

    def test_head_of_talent_excluded(self):
        """Head of Talent should be excluded."""
        from src.processing.filters import has_context_exclusion
        title = "Head of Talent"
        assert has_context_exclusion(title) == True

    def test_head_of_operations_still_passes(self):
        """Head of Operations should NOT be excluded — it's a valid target role."""
        from src.processing.filters import has_context_exclusion, compute_title_filter_pass
        title = "Head of Operations"
        assert has_context_exclusion(title) == False
        assert compute_title_filter_pass(title) == True

    def test_head_of_growth_still_passes(self):
        """Head of Growth should NOT be excluded."""
        from src.processing.filters import has_context_exclusion, compute_title_filter_pass
        title = "Head of Growth"
        assert has_context_exclusion(title) == False
        assert compute_title_filter_pass(title) == True

    def test_head_of_strategy_still_passes(self):
        """Head of Strategy should NOT be excluded."""
        from src.processing.filters import has_context_exclusion, compute_title_filter_pass
        title = "Head of Strategy"
        assert has_context_exclusion(title) == False
        assert compute_title_filter_pass(title) == True

    # ---- strategic: rescue abuse prevention ----

    def test_strategic_account_executive_excluded(self):
        """Account Executive, Strategic Retail Partner should be excluded.

        'account executive' is hard-excluded; 'strategic' used to rescue it.
        Now 'strategic' + 'account' is a context exclusion, preventing the rescue.
        """
        from src.processing.filters import has_context_exclusion, compute_title_filter_pass
        title = "Account Executive, Strategic Retail Partner"
        assert has_context_exclusion(title) == True
        assert compute_title_filter_pass(title) == False

    def test_strategic_account_manager_excluded(self):
        """Strategic Account Manager should be excluded.

        'account manager' is hard-excluded; 'strategic' should not rescue it.
        """
        from src.processing.filters import has_context_exclusion, compute_title_filter_pass
        title = "Strategic Account Manager"
        assert has_context_exclusion(title) == True
        assert compute_title_filter_pass(title) == False

    def test_strategic_operations_lead_still_passes(self):
        """Strategic Operations Lead should still pass — not an account role."""
        from src.processing.filters import has_context_exclusion, compute_title_filter_pass
        title = "Strategic Operations Lead"
        assert has_context_exclusion(title) == False
        assert compute_title_filter_pass(title) == True

    def test_director_strategy_operations_still_passes(self):
        """Director, Strategy & Operations should still pass."""
        from src.processing.filters import has_context_exclusion, compute_title_filter_pass
        title = "Director, Strategy & Operations"
        assert has_context_exclusion(title) == False
        assert compute_title_filter_pass(title) == True

    # ---- general manager: new disqualifiers ----

    def test_food_general_manager_excluded(self):
        """General Manager for food context should be excluded."""
        from src.processing.filters import has_context_exclusion, compute_title_filter_pass
        title = "General Manager, Food Operations"
        assert has_context_exclusion(title) == True
        assert compute_title_filter_pass(title) == False

    def test_transportation_general_manager_excluded(self):
        """General Manager Transportation should be excluded."""
        from src.processing.filters import has_context_exclusion, compute_title_filter_pass
        title = "General Manager Transportation"
        assert has_context_exclusion(title) == True
        assert compute_title_filter_pass(title) == False

    def test_standalone_general_manager_passes(self):
        """General Manager (standalone) should still pass; scoring will deprioritize."""
        from src.processing.filters import has_context_exclusion, compute_title_filter_pass
        title = "General Manager"
        assert has_context_exclusion(title) == False
        assert compute_title_filter_pass(title) == True


class TestIntegrationWithMocking:
    """Integration tests that verify the fixes work end-to-end."""

    @patch('src.processing.filters.get_param')
    def test_context_excludes_from_db(self, mock_get_param):
        """Verify context exclusions are properly loaded from DB."""
        from src.processing.filters import has_context_exclusion

        # Mock the DB parameter
        mock_get_param.return_value = {
            'operations': ['retail', 'warehouse'],
            'program manager': ['recruiting'],
        }

        # Should match
        assert has_context_exclusion('Retail Operations Manager') == True
        assert has_context_exclusion('Recruiting Program Manager') == True

        # Should not match
        assert has_context_exclusion('Business Operations Manager') == False

    def test_full_filter_pipeline_with_fixes(self):
        """Test the full filter pipeline with both title and location fixes."""
        from src.processing.filters import (
            filter_by_location,
            filter_by_title_exclusion,
            filter_by_title_inclusion,
        )

        jobs = [
            # Should be filtered by location
            {'title': 'Chief of Staff', 'location': ''},
            # Should be filtered by location
            {'title': 'Strategy Manager', 'location': None},
            # Should be filtered by title (context exclusion)
            {'title': 'Retail Operations Manager', 'location': 'Austin, TX'},
            # Should be filtered by title (context exclusion)
            {'title': 'Recruiting Program Manager', 'location': 'Austin, TX'},
            # Should pass all filters
            {'title': 'Chief of Staff', 'location': 'Austin, TX'},
            # Should pass all filters
            {'title': 'Business Operations Manager', 'location': 'Remote (US)'},
        ]

        # Apply filters in sequence
        after_location = filter_by_location(jobs)
        assert len(after_location) == 4  # 6 - 2 (empty locations)

        after_exclusion = filter_by_title_exclusion(after_location)
        assert len(after_exclusion) == 2  # 4 - 2 (context exclusions)

        after_inclusion = filter_by_title_inclusion(after_exclusion)
        assert len(after_inclusion) == 2  # 2 (all have inclusion keywords)

        # Verify the correct jobs made it through
        titles = {job['title'] for job in after_inclusion}
        assert 'Chief of Staff' in titles
        assert 'Business Operations Manager' in titles
