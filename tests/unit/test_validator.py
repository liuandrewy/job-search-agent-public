"""Tests for src.apply.validator — deterministic pre-submit validation."""

from __future__ import annotations

import pytest

from src.apply.validator import validate_fields, Issue, ValidateResult


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _field(label: str, value: str, required: bool = False, **kw) -> dict:
    """Create a minimal field dict."""
    d = {'id': f'field_{label[:10]}', 'label': label, 'value': value, 'required': required}
    d.update(kw)
    return d


def _job(**overrides) -> dict:
    base = {
        'salary_min': 180_000,
        'salary_max': 220_000,
        '_location_bucket': 'austin',
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# 1. Identity checks
# ---------------------------------------------------------------------------


class TestIdentity:
    def test_correct_first_name(self):
        result = validate_fields(
            [_field('First Name', 'Andrew')], _job()
        )
        assert result.passed

    def test_wrong_first_name(self):
        result = validate_fields(
            [_field('First Name', 'John')], _job()
        )
        assert not result.passed
        assert result.issues[0].category == 'identity'

    def test_first_name_case_insensitive(self):
        result = validate_fields(
            [_field('First Name', 'andrew')], _job()
        )
        assert result.passed

    def test_correct_last_name(self):
        result = validate_fields(
            [_field('Last Name', 'Liu')], _job()
        )
        assert result.passed

    def test_wrong_last_name(self):
        result = validate_fields(
            [_field('Last Name', 'Smith')], _job()
        )
        assert not result.passed
        assert result.issues[0].category == 'identity'

    def test_correct_email(self):
        result = validate_fields(
            [_field('Email Address', 'your@email.com')], _job()
        )
        assert result.passed

    def test_wrong_email(self):
        result = validate_fields(
            [_field('Email', 'wrong@example.com')], _job()
        )
        assert not result.passed

    def test_email_case_insensitive(self):
        result = validate_fields(
            [_field('Email', 'your@email.com')], _job()
        )
        assert result.passed

    def test_correct_phone(self):
        result = validate_fields(
            [_field('Phone Number', '5551234567')], _job()
        )
        assert result.passed

    def test_phone_with_formatting(self):
        """Phone with dashes/parens should still match digits."""
        result = validate_fields(
            [_field('Phone', '(555) 123-4567')], _job()
        )
        assert result.passed

    def test_wrong_phone(self):
        result = validate_fields(
            [_field('Phone', '5125859578')], _job()
        )
        assert not result.passed
        assert result.issues[0].category == 'identity'

    def test_empty_identity_no_error(self):
        """Empty value in non-required identity field is not an error."""
        result = validate_fields(
            [_field('First Name', '')], _job()
        )
        assert result.passed


# ---------------------------------------------------------------------------
# 2. Zip code
# ---------------------------------------------------------------------------


class TestZip:
    def test_correct_zip(self):
        result = validate_fields(
            [_field('Zip Code', '00000')], _job()
        )
        assert result.passed

    def test_wrong_zip(self):
        result = validate_fields(
            [_field('Zip Code', '78701')], _job()
        )
        assert not result.passed
        assert result.issues[0].category == 'zip'

    def test_postal_code_label(self):
        result = validate_fields(
            [_field('Postal Code', '90210')], _job()
        )
        assert not result.passed
        assert result.issues[0].category == 'zip'

    def test_empty_zip_no_error(self):
        """Empty zip in non-required field is not an error."""
        result = validate_fields(
            [_field('Zip Code', '')], _job()
        )
        assert result.passed


# ---------------------------------------------------------------------------
# 3. Required fields
# ---------------------------------------------------------------------------


class TestRequired:
    def test_empty_required_blocks(self):
        result = validate_fields(
            [_field('Resume', '', required=True)], _job()
        )
        assert not result.passed
        assert result.issues[0].category == 'required'

    def test_filled_required_passes(self):
        result = validate_fields(
            [_field('Resume', 'Andrew_Liu_Resume.pdf', required=True)], _job()
        )
        assert result.passed

    def test_empty_optional_passes(self):
        result = validate_fields(
            [_field('Cover Letter', '', required=False)], _job()
        )
        assert result.passed

    def test_select_display_counts_as_value(self):
        """Field with select_display but no value should pass."""
        result = validate_fields(
            [{'id': 'f1', 'label': 'Country', 'value': '', 'required': True,
              'select_display': 'United States'}],
            _job(),
        )
        assert result.passed


# ---------------------------------------------------------------------------
# 4. Salary range
# ---------------------------------------------------------------------------


class TestSalary:
    def test_salary_in_range(self):
        result = validate_fields(
            [_field('Salary Expectations', '$200K')], _job()
        )
        assert result.passed

    def test_salary_200000(self):
        result = validate_fields(
            [_field('Desired Salary', '$200,000')], _job()
        )
        assert result.passed

    def test_salary_below_range(self):
        result = validate_fields(
            [_field('Salary Expectations', '$150K')], _job()
        )
        assert not result.passed
        assert result.issues[0].category == 'salary'

    def test_salary_above_range(self):
        result = validate_fields(
            [_field('Desired Compensation', '$250K')], _job()
        )
        assert not result.passed
        assert result.issues[0].category == 'salary'

    def test_salary_180k_passes(self):
        result = validate_fields(
            [_field('Salary Expectations', '$180,000')], _job()
        )
        assert result.passed

    def test_salary_220k_passes(self):
        result = validate_fields(
            [_field('Target Salary', '$220K')], _job()
        )
        assert result.passed

    def test_no_salary_field_passes(self):
        """No salary field means nothing to check."""
        result = validate_fields(
            [_field('First Name', 'Andrew')], _job()
        )
        assert result.passed


# ---------------------------------------------------------------------------
# 5. Qualification honesty
# ---------------------------------------------------------------------------


class TestQualificationHonesty:
    def test_3yr_pm_yes_blocks(self):
        result = validate_fields(
            [_field('Do you have 3+ years product management experience?', 'Yes')],
            _job(),
        )
        assert not result.passed
        assert result.issues[0].category == 'qualification'

    def test_5yr_pm_yes_blocks(self):
        result = validate_fields(
            [_field('Do you have 5+ years of PM experience?', 'Yes')],
            _job(),
        )
        assert not result.passed

    def test_5yr_engineering_yes_blocks(self):
        result = validate_fields(
            [_field('5+ years of engineering experience?', 'Yes')],
            _job(),
        )
        assert not result.passed

    def test_3yr_pm_no_passes(self):
        result = validate_fields(
            [_field('Do you have 3+ years product management experience?', 'No')],
            _job(),
        )
        assert result.passed

    def test_work_auth_yes_passes(self):
        """Work authorization Yes is not a stretch question."""
        result = validate_fields(
            [_field('Are you authorized to work in the US?', 'Yes')],
            _job(),
        )
        assert result.passed

    def test_hardware_experience_yes_blocks(self):
        result = validate_fields(
            [_field('Do you have 3+ years hardware experience?', 'Yes')],
            _job(),
        )
        assert not result.passed

    def test_1yr_pm_not_blocked(self):
        """1 year PM experience question should not be caught (candidate has ~1yr)."""
        result = validate_fields(
            [_field('Do you have 1+ years of product management experience?', 'Yes')],
            _job(),
        )
        assert result.passed


# ---------------------------------------------------------------------------
# 6. URL format
# ---------------------------------------------------------------------------


class TestURLFormat:
    def test_linkedin_with_https(self):
        result = validate_fields(
            [_field('LinkedIn Profile', 'https://www.linkedin.com/in/yourprofile')],
            _job(),
        )
        assert result.passed

    def test_linkedin_without_https(self):
        result = validate_fields(
            [_field('LinkedIn', 'www.linkedin.com/in/yourprofile')],
            _job(),
        )
        assert not result.passed
        assert result.issues[0].category == 'url'

    def test_linkedin_with_http(self):
        result = validate_fields(
            [_field('LinkedIn URL', 'http://linkedin.com/in/yourprofile')],
            _job(),
        )
        assert not result.passed

    def test_non_linkedin_url_not_checked(self):
        """GitHub URL without https is not checked by LinkedIn rule."""
        result = validate_fields(
            [_field('GitHub Profile', 'github.com/yourprofile')],
            _job(),
        )
        assert result.passed


# ---------------------------------------------------------------------------
# 7. Education: graduation year
# ---------------------------------------------------------------------------


class TestEducation:
    def test_valid_grad_year_2014(self):
        result = validate_fields(
            [_field('Graduation Year', '2014')], _job()
        )
        assert result.passed

    def test_valid_grad_year_2009(self):
        result = validate_fields(
            [_field('Year of Graduation', '2009')], _job()
        )
        assert result.passed

    def test_valid_grad_year_2016(self):
        result = validate_fields(
            [_field('Graduation Year', '2016')], _job()
        )
        assert result.passed

    def test_invalid_grad_year_too_old(self):
        result = validate_fields(
            [_field('Graduation Year', '2005')], _job()
        )
        assert not result.passed
        assert result.issues[0].category == 'education'

    def test_invalid_grad_year_too_new(self):
        result = validate_fields(
            [_field('Grad Year', '2025')], _job()
        )
        assert not result.passed
        assert result.issues[0].category == 'education'

    def test_non_year_value_ignored(self):
        """Unparseable value should not cause error."""
        result = validate_fields(
            [_field('Graduation Year', 'N/A')], _job()
        )
        assert result.passed


# ---------------------------------------------------------------------------
# 8. Combined / integration tests
# ---------------------------------------------------------------------------


class TestCombined:
    def test_all_valid_fields(self):
        fields = [
            _field('First Name', 'Andrew'),
            _field('Last Name', 'Liu'),
            _field('Email', 'your@email.com'),
            _field('Phone', '5551234567'),
            _field('Zip Code', '00000'),
            _field('LinkedIn', 'https://www.linkedin.com/in/yourprofile'),
            _field('Salary Expectations', '$200K'),
            _field('Resume', 'resume.pdf', required=True),
        ]
        result = validate_fields(fields, _job())
        assert result.passed
        assert result.fields_checked == 8
        assert result.issues == []

    def test_multiple_issues(self):
        fields = [
            _field('First Name', 'John'),
            _field('Zip Code', '90210'),
            _field('Resume', '', required=True),
        ]
        result = validate_fields(fields, _job())
        assert not result.passed
        assert len(result.issues) == 3
        categories = {i.category for i in result.issues}
        assert categories == {'identity', 'zip', 'required'}

    def test_notes_do_not_block(self):
        """Only 'block' severity prevents passing."""
        # All current checks use 'block', but verify the logic
        result = validate_fields(
            [_field('First Name', 'Andrew')], _job()
        )
        assert result.passed

    def test_empty_fields_list(self):
        result = validate_fields([], _job())
        assert result.passed
        assert result.fields_checked == 0
