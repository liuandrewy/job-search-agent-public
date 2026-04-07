"""Tests for answer_profile.py pattern matching."""

import pytest
from src.apply.answer_profile import match_answer, classify_questions


class TestMatchAnswer:
    """Test individual pattern matches."""

    # --- Restrictive agreement (broader phrasing, added 2026-03-25) ---

    def test_torc_restrictive_agreement(self):
        """Torc's exact phrasing — no 'non-compete' keyword."""
        q = ("Do you have an agreement between you and your current or former employer "
             "that may restrict your ability to accept this offer of employment with Torc "
             "or restrict any work that you may do for Torc?")
        result = match_answer(q)
        assert result is not None
        assert result["answer"] == "No"
        assert result["confidence"] == "high"

    def test_restrictive_agreement_limit_employment(self):
        q = "Do you have any agreement that would limit your employment with us?"
        result = match_answer(q)
        assert result is not None
        assert result["answer"] == "No"

    def test_restrictive_agreement_prevent_work(self):
        q = "Is there an agreement that may prevent your ability to work for our company?"
        result = match_answer(q)
        assert result is not None
        assert result["answer"] == "No"

    # --- Non-compete (original patterns still work) ---

    def test_noncompete_keyword(self):
        q = "Are you subject to a non-compete agreement?"
        result = match_answer(q)
        assert result is not None
        assert result["answer"] == "No"

    def test_restrictive_covenant_keyword(self):
        q = "Do you have any restrictive covenant with a prior employer?"
        result = match_answer(q)
        assert result is not None
        assert result["answer"] == "No"

    # --- Start date / availability (line 324) ---

    def test_start_date_torc_phrasing(self):
        q = "What is your availability or desired start date?"
        result = match_answer(q)
        assert result is not None
        assert "notice" in result["answer"].lower() or "flexible" in result["answer"].lower()
        assert result["confidence"] == "high"

    def test_when_can_you_start(self):
        q = "When can you start?"
        result = match_answer(q)
        assert result is not None
        assert result["confidence"] == "high"

    def test_earliest_start_date(self):
        q = "What is your earliest available start date?"
        result = match_answer(q)
        assert result is not None

    # --- Relatives / family at company (line 200) ---

    def test_relatives_at_torc(self):
        q = "Do you have any relatives or family members currently employed at Torc Robotics?"
        result = match_answer(q)
        assert result is not None
        assert result["answer"] == "No"
        assert result["confidence"] == "high"

    def test_family_working_at_company(self):
        q = "Do you have family currently working at our company?"
        result = match_answer(q)
        assert result is not None
        assert result["answer"] == "No"

    # --- Work authorization ---

    def test_work_auth_us(self):
        q = "Are you legally authorized to work in the United States?"
        result = match_answer(q)
        assert result is not None
        assert result["answer"] == "Yes"

    def test_sponsorship_required(self):
        q = "Do you require sponsorship for employment visa status?"
        result = match_answer(q)
        assert result is not None
        assert result["answer"] == "No"

    # --- Salary ---

    def test_salary_expectations(self):
        q = "What are your salary expectations?"
        result = match_answer(q)
        assert result is not None
        assert result["answer"] == "$200K"

    # --- How heard ---

    def test_how_heard(self):
        q = "How did you first hear about this job?"
        result = match_answer(q)
        assert result is not None
        assert result["answer"] == "I built a custom AI agent that scrapes roles and scores fit semantically. I review every application before it goes out."

    # --- Portfolio / website (Bug 1 fix) ---

    def test_portfolio_standalone(self):
        """Portfolio/website field should return website, not LinkedIn."""
        result = match_answer("Portfolio/Personal website")
        assert result is not None
        assert result["answer"] == "www.yourwebsite.com"

    def test_portfolio_website(self):
        result = match_answer("Website or portfolio URL")
        assert result is not None
        assert result["answer"] == "www.yourwebsite.com"

    def test_linkedin_portfolio_combo(self):
        """Combined LinkedIn+portfolio field should still return LinkedIn."""
        result = match_answer("LinkedIn, portfolio, or website")
        assert result is not None
        assert "linkedin" in result["answer"].lower()

    # --- Location without "currently" (Bug 2 fix) ---

    def test_where_located_simple(self):
        """'Where are you located?' without 'currently' should match."""
        result = match_answer("Where are you located?")
        assert result is not None
        assert "Austin" in result["answer"]

    def test_where_based(self):
        result = match_answer("Where are you based?")
        assert result is not None
        assert "Austin" in result["answer"]

    # --- Dashboard tools ---

    def test_dashboard_tools_looker_tableau_powerbi(self):
        q = "Have you built dashboards using tools such as Looker, Tableau, or Power BI?"
        result = match_answer(q)
        assert result is not None
        assert result["answer"] == "Yes"
        assert result["confidence"] == "high"

    def test_dashboard_tools_experience_tableau(self):
        q = "Do you have experience with Tableau or similar reporting tools?"
        result = match_answer(q)
        assert result is not None
        assert result["answer"] == "Yes"

    def test_dashboard_tools_looker_experience(self):
        q = "Have you built dashboards or reporting using Looker?"
        result = match_answer(q)
        assert result is not None
        assert result["answer"] == "Yes"

    def test_dashboard_tools_power_bi(self):
        q = "Do you have Power BI dashboard experience?"
        result = match_answer(q)
        assert result is not None
        assert result["answer"] == "Yes"

    # --- Years of experience (analytics/strategy/consulting) ---

    def test_years_analytics_strategy_consulting(self):
        q = "How many years of experience do you have in analytics, strategy, consulting, FP&A, or related fields?"
        result = match_answer(q)
        assert result is not None
        assert result["answer"] == "10"
        assert result["confidence"] == "high"

    def test_years_analytics_experience(self):
        q = "How many years of analytics experience do you have?"
        result = match_answer(q)
        assert result is not None
        assert result["answer"] == "10"

    def test_years_strategy_background(self):
        q = "How many years of experience in strategy or related fields?"
        result = match_answer(q)
        assert result is not None
        assert result["answer"] == "10"

    # --- Current location (simple phrasing) ---

    def test_current_location_simple(self):
        q = "What is your current location?"
        result = match_answer(q)
        assert result is not None
        assert result["answer"] == "Austin, TX"
        assert result["confidence"] == "high"

    def test_current_location_whats(self):
        q = "What's your current location?"
        result = match_answer(q)
        assert result is not None
        assert result["answer"] == "Austin, TX"

    # --- GitHub ---

    def test_github_simple(self):
        q = "Do you have a GitHub?"
        result = match_answer(q)
        assert result is not None
        assert result["answer"] == "https://github.com/yourprofile"
        assert result["confidence"] == "high"

    def test_github_profile_url(self):
        q = "Please provide your GitHub profile URL"
        result = match_answer(q)
        assert result is not None
        assert "github.com" in result["answer"]

    def test_github_link(self):
        q = "GitHub link"
        result = match_answer(q)
        assert result is not None
        assert "github.com" in result["answer"]

    # --- Direct reports ---

    def test_direct_reports_how_many(self):
        q = "How many direct reports do you manage in your current position?"
        result = match_answer(q)
        assert result is not None
        assert result["answer"] == "1"
        assert result["confidence"] == "medium"

    def test_direct_reports_number_of(self):
        q = "Number of direct reports you currently manage?"
        result = match_answer(q)
        assert result is not None
        assert result["answer"] == "1"

    def test_direct_reports_how_many_supervise(self):
        q = "How many people do you currently supervise?"
        result = match_answer(q)
        assert result is not None
        assert result["answer"] == "1"

    def test_direct_reports_manage(self):
        q = "How many direct reports do you have?"
        result = match_answer(q)
        assert result is not None
        assert result["answer"] == "1"

    # --- Worked at this company / prior affiliation ---

    def test_worked_at_this_company(self):
        """'Have you worked at this company before?' should match → No."""
        result = match_answer("Have you worked at this company before?")
        assert result is not None
        assert result["answer"] == "No"
        assert result["confidence"] == "high"

    def test_worked_with_us(self):
        """'Have you worked with us before?' should match → No."""
        result = match_answer("Have you worked with us before?")
        assert result is not None
        assert result["answer"] == "No"

    def test_previously_applied_to_our_company(self):
        """'Have you previously applied to our company?' should match → No."""
        result = match_answer("Have you previously applied to our company?")
        assert result is not None
        assert result["answer"] == "No"

    def test_worked_at_startup_no_match(self):
        """Generic 'worked at a startup before' should NOT match prior-affiliation pattern."""
        result = match_answer("Have you worked at a startup or growth-stage company before?")
        # Should be None or match a different pattern — must NOT be "No prior affiliation"
        if result is not None:
            assert result["reasoning"] != "No prior affiliation", (
                "Generic startup question incorrectly matched prior-affiliation pattern"
            )

    def test_worked_in_customer_facing_no_match(self):
        """Generic 'worked in a customer-facing role' should NOT match prior-affiliation pattern."""
        result = match_answer("Have you worked in a customer-facing role before?")
        if result is not None:
            assert result["reasoning"] != "No prior affiliation", (
                "Generic role question incorrectly matched prior-affiliation pattern"
            )

    # --- EEO / Demographic patterns ---

    # Gender identity
    def test_gender_identity(self):
        result = match_answer("What is your gender identity?")
        assert result is not None
        assert result["answer"] == "Male"
        assert result["confidence"] == "high"

    def test_gender_standalone(self):
        result = match_answer("Gender")
        assert result is not None
        assert result["answer"] == "Male"

    def test_what_is_your_gender(self):
        result = match_answer("What is your gender?")
        assert result is not None
        assert result["answer"] == "Male"

    def test_select_your_gender(self):
        result = match_answer("Please select your gender")
        assert result is not None
        assert result["answer"] == "Male"

    # Race / Ethnicity
    def test_race(self):
        result = match_answer("What is your race?")
        assert result is not None
        assert result["answer"] == "Asian"
        assert result["confidence"] == "high"

    def test_ethnicity(self):
        result = match_answer("Ethnicity")
        assert result is not None
        assert result["answer"] == "Asian"

    def test_race_ethnicity_combined(self):
        result = match_answer("Race / Ethnicity")
        assert result is not None
        assert result["answer"] == "Asian"

    def test_racial_background(self):
        result = match_answer("What is your racial background?")
        assert result is not None
        assert result["answer"] == "Asian"

    def test_ethnic_background(self):
        result = match_answer("Please select your ethnic background")
        assert result is not None
        assert result["answer"] == "Asian"

    # Hispanic / Latino
    def test_hispanic_latino(self):
        result = match_answer("Are you Hispanic or Latino?")
        assert result is not None
        assert result["answer"] == "No"
        assert result["confidence"] == "high"

    def test_hispanic_standalone(self):
        result = match_answer("Hispanic or Latino")
        assert result is not None
        assert result["answer"] == "No"

    def test_latinx(self):
        result = match_answer("Do you identify as Latinx?")
        assert result is not None
        assert result["answer"] == "No"

    def test_latina(self):
        result = match_answer("Are you Latina/Latino?")
        assert result is not None
        assert result["answer"] == "No"

    # Sexual orientation
    def test_sexual_orientation(self):
        result = match_answer("What is your sexual orientation?")
        assert result is not None
        assert result["answer"] == "I don't wish to answer"
        assert result["confidence"] == "high"

    def test_sexual_orientation_select(self):
        result = match_answer("Please select your sexual orientation")
        assert result is not None
        assert result["answer"] == "I don't wish to answer"

    # Transgender
    def test_transgender(self):
        result = match_answer("Are you transgender?")
        assert result is not None
        assert result["answer"] == "No"
        assert result["confidence"] == "high"

    def test_trans_identity(self):
        result = match_answer("Do you have a trans identity?")
        assert result is not None
        assert result["answer"] == "No"

    def test_gender_identity_differ_birth(self):
        """'Gender identity differ from birth' should match transgender, NOT gender."""
        result = match_answer("Does your gender identity differ from your sex assigned at birth?")
        assert result is not None
        assert result["answer"] == "No"
        assert "transgender" in result["pattern"].lower() or "trans" in result["pattern"].lower()

    # Disability (generic)
    def test_disability_generic(self):
        result = match_answer("Do you have a disability?")
        assert result is not None
        assert result["answer"] == "No"
        assert result["confidence"] == "high"

    def test_disabled(self):
        result = match_answer("Are you disabled?")
        assert result is not None
        assert result["answer"] == "No"

    def test_chronic_condition(self):
        result = match_answer("Do you have a chronic condition?")
        assert result is not None
        assert result["answer"] == "No"

    def test_impairment(self):
        result = match_answer("Do you have a physical or mental impairment?")
        assert result is not None
        assert result["answer"] == "No"

    # Voluntary self-identification of disability (CC-305)
    def test_cc305_voluntary_self_id(self):
        """CC-305 form should answer 'I do not want to answer', NOT 'No'."""
        result = match_answer("Voluntary Self-Identification of Disability")
        assert result is not None
        assert result["answer"] == "I do not want to answer"
        assert result["confidence"] == "high"

    def test_cc305_form_number(self):
        result = match_answer("Form CC-305: Voluntary Self-Identification of Disability")
        assert result is not None
        assert result["answer"] == "I do not want to answer"

    def test_cc305_precedes_generic_disability(self):
        """Ensure CC-305 phrasing doesn't fall through to generic disability pattern."""
        result = match_answer("Voluntary Self-Identification of Disability")
        assert result["answer"] != "No", "CC-305 should be 'I do not want to answer', not 'No'"

    # Veteran status (full phrasing)
    def test_veteran_status_full(self):
        result = match_answer("Please identify your veteran status")
        assert result is not None
        assert result["answer"] == "I am not a protected veteran"
        assert result["confidence"] == "high"

    def test_protected_veteran(self):
        result = match_answer("Are you a protected veteran?")
        assert result is not None
        assert result["answer"] == "I am not a protected veteran"

    def test_veteran_classification(self):
        result = match_answer("What is your veteran classification?")
        assert result is not None
        assert result["answer"] == "I am not a protected veteran"

    # Veteran (simple yes/no)
    def test_veteran_simple(self):
        result = match_answer("Are you a veteran?")
        assert result is not None
        assert result["answer"] == "No"
        assert result["confidence"] == "high"

    def test_military_service(self):
        result = match_answer("Have you served in the military?")
        assert result is not None
        assert result["answer"] == "No"

    def test_armed_forces(self):
        result = match_answer("Have you served in the armed forces?")
        assert result is not None
        assert result["answer"] == "No"

    def test_active_duty(self):
        result = match_answer("Are you currently on active duty?")
        assert result is not None
        assert result["answer"] == "No"

    # --- EEO patterns should NOT shadow work-related patterns ---

    def test_disability_does_not_shadow_earlier_patterns(self):
        """'disability' in EEO section should not interfere with work auth etc."""
        result = match_answer("Are you authorized to work in the United States?")
        assert result is not None
        assert result["answer"] == "Yes"

    # --- Basic contact/identity fields (Ashby forms) ---

    # Full name / Your name / Name
    def test_full_name(self):
        result = match_answer("Full name")
        assert result is not None
        assert result["answer"] == "YOUR_NAME"
        assert result["confidence"] == "high"

    def test_your_name(self):
        result = match_answer("Your name")
        assert result is not None
        assert result["answer"] == "YOUR_NAME"

    def test_name_standalone(self):
        result = match_answer("Name")
        assert result is not None
        assert result["answer"] == "YOUR_NAME"

    def test_name_does_not_match_company_name(self):
        """'Company name' must NOT match the name pattern."""
        result = match_answer("Company name")
        assert result is None

    def test_name_does_not_shadow_preferred_name(self):
        """'Preferred name' should still match the preferred name pattern, not full name."""
        result = match_answer("Preferred name")
        assert result is not None
        assert result["answer"] == "Andrew"

    def test_name_does_not_shadow_full_legal_name(self):
        """'Full legal name' should still match the existing full legal name pattern."""
        result = match_answer("Full legal name")
        assert result is not None
        assert result["answer"] == "YOUR_NAME"

    # First name / Last name
    def test_first_name_standalone(self):
        result = match_answer("First name")
        assert result is not None
        assert result["answer"] == "Andrew"
        assert result["confidence"] == "high"

    def test_last_name_standalone(self):
        result = match_answer("Last name")
        assert result is not None
        assert result["answer"] == "Liu"
        assert result["confidence"] == "high"

    def test_your_first_name(self):
        result = match_answer("Your first name")
        assert result is not None
        assert result["answer"] == "Andrew"

    def test_your_last_name(self):
        result = match_answer("Your last name")
        assert result is not None
        assert result["answer"] == "Liu"

    def test_preferred_first_name_not_shadowed(self):
        """'Preferred first name' should match preferred first name pattern."""
        result = match_answer("Preferred first name")
        assert result is not None
        assert result["answer"] == "Andrew"

    # Email
    def test_email_standalone(self):
        result = match_answer("Email")
        assert result is not None
        assert result["answer"] == "your@email.com"
        assert result["confidence"] == "high"

    def test_email_address(self):
        result = match_answer("Email address")
        assert result is not None
        assert result["answer"] == "your@email.com"

    def test_your_email(self):
        result = match_answer("Your email")
        assert result is not None
        assert result["answer"] == "your@email.com"

    def test_email_address_capitalized(self):
        result = match_answer("Email Address")
        assert result is not None
        assert result["answer"] == "your@email.com"

    def test_confirm_email_not_shadowed(self):
        """'Confirm email' should still match the confirm email pattern (earlier in list)."""
        result = match_answer("Confirm your email address")
        assert result is not None
        assert result["answer"] == "your@email.com"
        assert "confirm" in result["pattern"].lower()

    # Phone
    def test_phone_standalone(self):
        result = match_answer("Phone")
        assert result is not None
        assert result["answer"] == "555-123-4567"
        assert result["confidence"] == "high"

    def test_phone_number(self):
        result = match_answer("Phone number")
        assert result is not None
        assert result["answer"] == "555-123-4567"

    def test_mobile(self):
        result = match_answer("Mobile")
        assert result is not None
        assert result["answer"] == "555-123-4567"

    def test_contact_number(self):
        result = match_answer("Contact number")
        assert result is not None
        assert result["answer"] == "555-123-4567"

    def test_cell_phone(self):
        result = match_answer("Cell")
        assert result is not None
        assert result["answer"] == "555-123-4567"

    def test_telephone(self):
        result = match_answer("Telephone")
        assert result is not None
        assert result["answer"] == "555-123-4567"

    # LinkedIn standalone
    def test_linkedin_standalone(self):
        result = match_answer("LinkedIn")
        assert result is not None
        assert result["answer"] == "https://www.linkedin.com/in/yourprofile"
        assert result["confidence"] == "high"

    def test_linkedin_url(self):
        result = match_answer("LinkedIn URL")
        assert result is not None
        assert "linkedin.com" in result["answer"]

    def test_linkedin_profile(self):
        result = match_answer("LinkedIn profile")
        assert result is not None
        assert "linkedin.com" in result["answer"]

    def test_linkedin_combined_not_shadowed(self):
        """Combined LinkedIn+portfolio field should still match combined pattern."""
        result = match_answer("LinkedIn, portfolio, or website")
        assert result is not None
        assert "linkedin" in result["answer"].lower()

    # Website standalone
    def test_website_standalone(self):
        result = match_answer("Website")
        assert result is not None
        assert result["answer"] == "www.yourwebsite.com"
        assert result["confidence"] == "high"

    # Location standalone
    def test_location_standalone(self):
        """Standalone 'Location' label (common on Ashby forms)."""
        result = match_answer("Location")
        assert result is not None
        assert result["answer"] == "Austin, TX"
        assert result["confidence"] == "high"

    def test_current_location_standalone(self):
        result = match_answer("Current location")
        assert result is not None
        assert result["answer"] == "Austin, TX"

    def test_your_location_standalone(self):
        result = match_answer("Your location")
        assert result is not None
        assert result["answer"] == "Austin, TX"

    # --- No match ---

    def test_no_match_gibberish(self):
        result = match_answer("What is your favorite color?")
        assert result is None


class TestClassifyQuestions:
    """Test question classification into buckets."""

    def test_basic_classification(self):
        questions = [
            {"id": "q1", "text": "Are you authorized to work in the US?"},
            {"id": "q2", "text": "What is your favorite color?"},
            {"id": "q3", "text": "Do you have 5+ years of product management experience?"},
        ]
        result = classify_questions(questions)
        assert len(result["auto"]) == 1  # work auth = high confidence
        assert result["auto"][0]["id"] == "q1"
        assert len(result["unknown"]) == 1  # favorite color
        assert result["unknown"][0]["id"] == "q2"
        # PM years → low confidence → ask
        assert any(q["id"] == "q3" for q in result["ask"])
