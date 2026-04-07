"""Tests for location bucket and search track assignment."""
import pytest
from src.processing.filters import assign_location_bucket, assign_search_track


class TestAssignLocationBucket:
    def test_austin_tx(self):
        assert assign_location_bucket("Austin, TX") == 'austin'

    def test_remote(self):
        assert assign_location_bucket("Remote") == 'remote'

    def test_san_francisco(self):
        assert assign_location_bucket("San Francisco, CA") == 'sf_ny'

    def test_new_york_or_remote(self):
        assert assign_location_bucket("New York, NY or Remote") == 'sf_ny'

    def test_chicago_excluded(self):
        assert assign_location_bucket("Chicago, IL") is None

    def test_london_excluded(self):
        assert assign_location_bucket("London, UK") is None

    def test_standalone_us(self):
        assert assign_location_bucket("US") is None

    def test_nyc(self):
        assert assign_location_bucket("NYC") == 'sf_ny'

    def test_palo_alto(self):
        assert assign_location_bucket("Palo Alto, CA") == 'sf_ny'

    def test_remote_chicago(self):
        assert assign_location_bucket("Remote - Chicago, IL") is None

    def test_hybrid_austin(self):
        assert assign_location_bucket("Hybrid - Austin, TX") == 'austin'

    def test_dallas_only(self):
        assert assign_location_bucket("Dallas, TX") is None

    def test_bay_area(self):
        assert assign_location_bucket("Bay Area") == 'sf_ny'

    def test_la_california_not_sf(self):
        assert assign_location_bucket("Los Angeles, CA") is None

    def test_empty_string(self):
        assert assign_location_bucket("") is None

    def test_none(self):
        assert assign_location_bucket(None) is None

    def test_remote_us(self):
        assert assign_location_bucket("Remote (US)") == 'remote'

    def test_united_states(self):
        assert assign_location_bucket("United States") is None

    def test_mountain_view_ca(self):
        assert assign_location_bucket("Mountain View, CA") == 'sf_ny'

    def test_brooklyn_ny(self):
        assert assign_location_bucket("Brooklyn, NY") == 'sf_ny'

    def test_houston_tx(self):
        assert assign_location_bucket("Houston, TX") is None

    def test_san_antonio_tx(self):
        assert assign_location_bucket("San Antonio, TX") is None

    def test_remote_emea(self):
        assert assign_location_bucket("Remote - EMEA") is None

    def test_sf_regex(self):
        assert assign_location_bucket("SF, CA") == 'sf_ny'

    def test_unknown_location_passes(self):
        """Unknown locations are filtered out (return None) to avoid false positives."""
        assert assign_location_bucket("Somewhere, USA") is None

    def test_manhattan(self):
        assert assign_location_bucket("Manhattan, NY") == 'sf_ny'


class TestAssignSearchTrack:
    def test_strategy_ops(self):
        assert assign_search_track("Strategy & Operations Manager") == 'strategy_ops'

    def test_pm_ai_agents(self):
        assert assign_search_track("Product Manager, AI Agents") == 'pm_agent_builder'

    def test_chief_of_staff(self):
        assert assign_search_track("Chief of Staff") == 'strategy_ops'

    def test_growth_manager_default(self):
        assert assign_search_track("Growth Manager") == 'strategy_ops'

    def test_ai_agent_builder(self):
        assert assign_search_track("AI Agent Builder Lead") == 'pm_agent_builder'

    def test_bizops(self):
        assert assign_search_track("BizOps Manager") == 'strategy_ops'

    def test_product_lead(self):
        assert assign_search_track("Product Lead, Platform") == 'pm_agent_builder'

    def test_customer_operations_not_so(self):
        """Customer operations is disqualified from SO track, falls to default."""
        assert assign_search_track("Customer Operations Manager") == 'strategy_ops'

    def test_automation_manager(self):
        assert assign_search_track("Automation Manager") == 'pm_agent_builder'

    def test_general_manager(self):
        assert assign_search_track("General Manager, Austin") == 'strategy_ops'

    def test_empty_title(self):
        assert assign_search_track("") == 'strategy_ops'

    def test_business_operations(self):
        assert assign_search_track("Business Operations Lead") == 'strategy_ops'

    def test_ai_product_manager(self):
        assert assign_search_track("AI Product Manager") == 'pm_agent_builder'

    def test_llm_product(self):
        assert assign_search_track("LLM Product Lead") == 'pm_agent_builder'

    def test_agent_platform(self):
        assert assign_search_track("Agent Platform Lead") == 'pm_agent_builder'

    def test_strategic_planning(self):
        assert assign_search_track("Strategic Planning Director") == 'strategy_ops'

    def test_operations_generic(self):
        """Generic 'operations' without disqualifier should be SO track."""
        assert assign_search_track("Operations Manager") == 'strategy_ops'

    def test_sales_operations_not_so(self):
        """Sales operations is disqualified from SO track."""
        assert assign_search_track("Sales Operations Manager") == 'strategy_ops'  # default fallback
