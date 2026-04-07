"""Tests for src.apply.prefilter — deterministic pre-filter."""

from __future__ import annotations

import pytest

from src.apply.prefilter import prefilter, SALARY_FLOOR


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _job(**overrides) -> dict:
    """Return a minimal job dict that passes all filters."""
    base = {
        'title': 'Strategy & Operations Lead',
        'company_name': 'Acme Corp',
        'company_id': 'uuid-acme-123',
        'salary_min': 180_000,
        'salary_max': 220_000,
        '_location_bucket': 'austin',
        '_ats_provider': 'greenhouse',
        'description_full': 'Lead strategy and operations.',
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# 1. Title auto-hide patterns
# ---------------------------------------------------------------------------


class TestTitleAutoHide:
    """Each title pattern that should trigger auto-hide."""

    def test_talent_pool(self):
        outcome, reason = prefilter(_job(title='Future Opportunities - Remote US'))
        assert outcome == 'hide'
        assert 'Talent pool' in reason

    def test_talent_pool_open_application(self):
        outcome, _ = prefilter(_job(title='Open Application'))
        assert outcome == 'hide'

    def test_talent_pool_build_your_role(self):
        outcome, _ = prefilter(_job(title='Build Your Own Role'))
        assert outcome == 'hide'

    def test_talent_pool_create_your_role(self):
        outcome, _ = prefilter(_job(title='Create Your Role'))
        assert outcome == 'hide'

    def test_talent_pool_your_dream_job(self):
        outcome, _ = prefilter(_job(title='Your Dream Job at Shopmonkey'))
        assert outcome == 'hide'

    def test_talent_pool_keep_me_in_the_loop(self):
        outcome, _ = prefilter(_job(title='Future Ops - Keep Me In The Loop'))
        assert outcome == 'hide'

    def test_talent_pool_general_consideration(self):
        outcome, _ = prefilter(_job(title='General Consideration'))
        assert outcome == 'hide'

    def test_talent_pool_general_interest(self):
        outcome, _ = prefilter(_job(title='General Interest'))
        assert outcome == 'hide'

    def test_talent_pool_opportunistic_positions(self):
        outcome, _ = prefilter(_job(title='Opportunistic Positions'))
        assert outcome == 'hide'

    def test_fpa_title(self):
        outcome, reason = prefilter(_job(title='Senior Manager, FP&A'))
        assert outcome == 'hide'
        assert 'FP&A' in reason

    def test_fpa_financial_planning(self):
        outcome, _ = prefilter(_job(title='Director, Financial Planning & Analysis'))
        assert outcome == 'hide'

    def test_contract_title(self):
        outcome, reason = prefilter(_job(title='PM S&O, 12 Month FTC'))
        assert outcome == 'hide'
        assert 'Contract' in reason

    def test_contract_temp(self):
        outcome, _ = prefilter(_job(title='Temp Operations Coordinator'))
        assert outcome == 'hide'

    def test_contractor_title(self):
        outcome, _ = prefilter(_job(title='Strategy Contractor'))
        assert outcome == 'hide'

    def test_fixed_term_contract(self):
        outcome, _ = prefilter(_job(title='PM, Fixed Term Contract'))
        assert outcome == 'hide'

    def test_project_manager(self):
        outcome, reason = prefilter(_job(title='Senior Project Manager'))
        assert outcome == 'hide'
        assert 'Project/Program Manager' in reason

    def test_program_manager(self):
        outcome, reason = prefilter(_job(title='Program Manager, Transformation'))
        assert outcome == 'hide'
        assert 'Project/Program Manager' in reason

    def test_product_manager_is_ok(self):
        """Product Manager should NOT be hidden."""
        outcome, _ = prefilter(_job(title='Senior Product Manager'))
        assert outcome == 'pass'

    def test_product_manager_with_operations(self):
        """Product Manager + Ops should pass."""
        outcome, _ = prefilter(_job(title='Product Manager, Operations'))
        assert outcome == 'pass'

    def test_sanop(self):
        outcome, reason = prefilter(_job(title='Sr. Planner, S&OP'))
        assert outcome == 'hide'
        assert 'S&OP' in reason

    def test_supply_chain_planning(self):
        outcome, _ = prefilter(_job(title='Director, Supply Chain Planning'))
        assert outcome == 'hide'


class TestTitlesShouldPass:
    """Titles that should NOT trigger any hide pattern."""

    def test_chief_of_staff(self):
        outcome, _ = prefilter(_job(title='Chief of Staff'))
        assert outcome == 'pass'

    def test_strategy_and_ops(self):
        outcome, _ = prefilter(_job(title='Strategy & Operations Lead'))
        assert outcome == 'pass'

    def test_director_of_product(self):
        outcome, _ = prefilter(_job(title='Director of Product'))
        assert outcome == 'pass'

    def test_business_operations_manager(self):
        outcome, _ = prefilter(_job(title='Business Operations Manager'))
        assert outcome == 'pass'

    def test_senior_pm(self):
        outcome, _ = prefilter(_job(title='Senior PM, Data Platform'))
        assert outcome == 'pass'

    def test_implementation_manager(self):
        outcome, _ = prefilter(_job(title='Implementation Manager'))
        assert outcome == 'pass'

    def test_gtm_lead(self):
        outcome, _ = prefilter(_job(title='GTM Lead'))
        assert outcome == 'pass'

    def test_vp_strategy(self):
        outcome, _ = prefilter(_job(title='VP of Strategic Partnerships'))
        assert outcome == 'pass'


# ---------------------------------------------------------------------------
# 2. Domain keyword auto-hide
# ---------------------------------------------------------------------------


class TestDomainKeywordHide:
    def test_erp_netsuite_in_jd(self):
        outcome, reason = prefilter(_job(
            description_full='Must have 5+ years NetSuite implementation experience.'
        ))
        assert outcome == 'hide'
        assert 'ERP' in reason

    def test_sap_in_title(self):
        outcome, _ = prefilter(_job(title='SAP Engagement Lead'))
        assert outcome == 'hide'

    def test_clinical_healthcare(self):
        outcome, reason = prefilter(_job(
            description_full='Requires clinical experience and HIPAA compliance knowledge.'
        ))
        assert outcome == 'hide'
        assert 'clinical' in reason.lower()

    def test_pe_ma_transactions(self):
        outcome, reason = prefilter(_job(
            description_full='Lead M&A transaction execution and due diligence.'
        ))
        assert outcome == 'hide'
        assert 'PE/M&A' in reason

    def test_lending_loan_ops(self):
        outcome, reason = prefilter(_job(
            description_full='Manage loan servicing operations and lending team.'
        ))
        assert outcome == 'hide'
        assert 'lending' in reason.lower()

    def test_clean_jd_passes(self):
        """JD without domain keywords should pass."""
        outcome, _ = prefilter(_job(
            description_full='Lead cross-functional strategy initiatives for AI platform.'
        ))
        assert outcome == 'pass'


# ---------------------------------------------------------------------------
# 3. Salary floor
# ---------------------------------------------------------------------------


class TestSalaryFloor:
    def test_austin_below_floor(self):
        outcome, reason = prefilter(_job(
            salary_max=175_000,
            _location_bucket='austin',
        ))
        assert outcome == 'hide'
        assert '180,000' in reason
        assert 'austin' in reason

    def test_austin_at_floor(self):
        outcome, _ = prefilter(_job(
            salary_max=180_000,
            _location_bucket='austin',
        ))
        assert outcome == 'pass'

    def test_austin_above_floor(self):
        outcome, _ = prefilter(_job(
            salary_max=200_000,
            _location_bucket='austin',
        ))
        assert outcome == 'pass'

    def test_sf_below_floor(self):
        outcome, reason = prefilter(_job(
            salary_max=190_000,
            _location_bucket='sf',
        ))
        assert outcome == 'hide'
        assert '200,000' in reason

    def test_ny_below_floor(self):
        outcome, reason = prefilter(_job(
            salary_max=195_000,
            _location_bucket='ny',
        ))
        assert outcome == 'hide'
        assert '200,000' in reason

    def test_sf_at_floor(self):
        outcome, _ = prefilter(_job(
            salary_max=200_000,
            _location_bucket='sf',
        ))
        assert outcome == 'pass'

    def test_remote_below_floor(self):
        outcome, _ = prefilter(_job(
            salary_max=160_000,
            _location_bucket='remote',
        ))
        assert outcome == 'hide'

    def test_no_salary_passes(self):
        """No salary data should not trigger floor check."""
        outcome, _ = prefilter(_job(salary_max=None))
        assert outcome == 'pass'

    def test_no_bucket_passes(self):
        """No location bucket should not trigger floor check."""
        outcome, _ = prefilter(_job(
            salary_max=100_000,
            _location_bucket='',
        ))
        assert outcome == 'pass'


# ---------------------------------------------------------------------------
# 4. ATS pass-through
# ---------------------------------------------------------------------------


class TestATSProviderPassThrough:
    def test_greenhouse_passes(self):
        outcome, _ = prefilter(_job(_ats_provider='greenhouse'))
        assert outcome == 'pass'

    def test_ashby_passes(self):
        outcome, _ = prefilter(_job(_ats_provider='ashby'))
        assert outcome == 'pass'

    def test_lever_passes(self):
        outcome, _ = prefilter(_job(_ats_provider='lever'))
        assert outcome == 'pass'

    def test_workday_passes(self):
        outcome, _ = prefilter(_job(_ats_provider='workday'))
        assert outcome == 'pass'

    def test_icims_passes(self):
        outcome, _ = prefilter(_job(_ats_provider='icims'))
        assert outcome == 'pass'

    def test_empty_ats_passes(self):
        outcome, _ = prefilter(_job(_ats_provider=''))
        assert outcome == 'pass'

    def test_none_ats_passes(self):
        outcome, _ = prefilter(_job(_ats_provider=None))
        assert outcome == 'pass'

    def test_comeet_passes(self):
        outcome, _ = prefilter(_job(_ats_provider='comeet'))
        assert outcome == 'pass'

    def test_gem_passes(self):
        outcome, _ = prefilter(_job(_ats_provider='gem'))
        assert outcome == 'pass'


# ---------------------------------------------------------------------------
# 5. Blocked companies
# ---------------------------------------------------------------------------


class TestBlockedCompanies:
    def test_doordash_skip(self):
        outcome, reason = prefilter(_job(company_name='DoorDash'))
        assert outcome == 'skip'
        assert 'Blocked' in reason

    def test_doordash_case_insensitive(self):
        outcome, _ = prefilter(_job(company_name='doordash'))
        assert outcome == 'skip'

    def test_non_blocked_passes(self):
        outcome, _ = prefilter(_job(company_name='Stripe'))
        assert outcome == 'pass'


# ---------------------------------------------------------------------------
# 6. Company dedup
# ---------------------------------------------------------------------------


class TestCompanyDedup:
    def test_applied_company_skip(self):
        applied = {'uuid-acme-123'}
        outcome, reason = prefilter(_job(), applied_company_ids=applied)
        assert outcome == 'skip'
        assert 'Already applied' in reason

    def test_different_company_passes(self):
        applied = {'uuid-other-456'}
        outcome, _ = prefilter(_job(), applied_company_ids=applied)
        assert outcome == 'pass'

    def test_empty_applied_set_passes(self):
        outcome, _ = prefilter(_job(), applied_company_ids=set())
        assert outcome == 'pass'

    def test_none_applied_set_passes(self):
        outcome, _ = prefilter(_job(), applied_company_ids=None)
        assert outcome == 'pass'

    def test_none_company_id_passes(self):
        applied = {'uuid-acme-123'}
        outcome, _ = prefilter(_job(company_id=None), applied_company_ids=applied)
        assert outcome == 'pass'


# ---------------------------------------------------------------------------
# 7. Priority ordering (blocked company first, then dedup, then title, etc.)
# ---------------------------------------------------------------------------


class TestPriorityOrder:
    def test_blocked_takes_precedence_over_title_hide(self):
        """Blocked company check runs before title patterns."""
        outcome, reason = prefilter(_job(
            company_name='DoorDash',
            title='Future Opportunities',
        ))
        assert outcome == 'skip'
        assert 'Blocked' in reason

    def test_company_dedup_before_title_hide(self):
        """Company dedup runs before title patterns."""
        outcome, reason = prefilter(
            _job(title='Future Opportunities'),
            applied_company_ids={'uuid-acme-123'},
        )
        assert outcome == 'skip'
        assert 'Already applied' in reason
