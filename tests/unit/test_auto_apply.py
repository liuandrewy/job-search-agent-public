"""Unit tests for auto-apply job selector and coverage computation."""

import os
import tempfile

import pytest

from src.apply.job_selector import compute_coverage, _derive_ats_routing, SUPPORTED_SOURCES
from src.apply.profile import ApplicantProfile

_TEMP_DIR = os.environ.get('TEMP', tempfile.gettempdir())


# ── Coverage Computation Tests ──────────────────────────────────────────

class TestCoverageComputation:

    def test_all_strong(self):
        """100% strong match = 100 + industry adj."""
        rm = {'strong_match_count': 5, 'match_count': 0, 'partial_count': 0,
              'gap_count': 0, 'industry_fit': 'strong'}
        assert compute_coverage(rm) == 100  # 100 + 5 clamped to 100

    def test_all_gaps(self):
        """100% gaps = 0."""
        rm = {'strong_match_count': 0, 'match_count': 0, 'partial_count': 0,
              'gap_count': 5, 'industry_fit': 'moderate'}
        assert compute_coverage(rm) == 0

    def test_mixed_moderate(self):
        """Mixed grades with moderate industry fit."""
        rm = {'strong_match_count': 2, 'match_count': 3, 'partial_count': 1,
              'gap_count': 2, 'industry_fit': 'moderate'}
        # raw = (2*1.0 + 3*0.75 + 1*0.4 + 2*0) / 8 * 100 = 4.65/8*100 = 58.125
        # adj = 0, coverage = 58
        assert compute_coverage(rm) == 58

    def test_weak_industry_deduction(self):
        """Weak industry fit subtracts 20 points."""
        rm = {'strong_match_count': 3, 'match_count': 2, 'partial_count': 0,
              'gap_count': 0, 'industry_fit': 'weak'}
        # raw = (3*1.0 + 2*0.75) / 5 * 100 = 4.5/5*100 = 90
        # adj = -20, coverage = 70
        assert compute_coverage(rm) == 70

    def test_strong_industry_bonus(self):
        """Strong industry fit adds 5 points (clamped at 100)."""
        rm = {'strong_match_count': 4, 'match_count': 1, 'partial_count': 0,
              'gap_count': 0, 'industry_fit': 'strong'}
        # raw = (4 + 0.75) / 5 * 100 = 95
        # adj = +5, coverage = 100 (clamped)
        assert compute_coverage(rm) == 100

    def test_total_zero_returns_negative(self):
        """Division by zero guard: total=0 → returns -1."""
        rm = {'strong_match_count': 0, 'match_count': 0, 'partial_count': 0,
              'gap_count': 0, 'industry_fit': 'moderate'}
        assert compute_coverage(rm) == -1

    def test_none_counts_treated_as_zero(self):
        """None values in counts are treated as 0."""
        rm = {'strong_match_count': None, 'match_count': 2, 'partial_count': None,
              'gap_count': 1, 'industry_fit': 'moderate'}
        # raw = (0 + 2*0.75 + 0 + 0) / 3 * 100 = 1.5/3*100 = 50
        assert compute_coverage(rm) == 50

    def test_no_industry_fit_defaults_zero(self):
        """Missing industry_fit defaults to 0 adjustment."""
        rm = {'strong_match_count': 3, 'match_count': 2, 'partial_count': 0,
              'gap_count': 0, 'industry_fit': ''}
        # raw = 4.5/5*100 = 90, adj = 0
        assert compute_coverage(rm) == 90

    def test_clamp_floor(self):
        """Coverage can't go below 0 even with weak industry fit."""
        rm = {'strong_match_count': 0, 'match_count': 0, 'partial_count': 1,
              'gap_count': 9, 'industry_fit': 'weak'}
        # raw = 0.4/10*100 = 4, adj = -20, coverage = max(0, -16) = 0
        assert compute_coverage(rm) == 0


# ── ATS Routing Tests ───────────────────────────────────────────────────

class TestATSRouting:

    def test_greenhouse_routing(self):
        """Greenhouse job URL → correct provider, token, job_id."""
        job = {
            'source': 'greenhouse_api',
            'canonical_url': 'https://boards.greenhouse.io/stripe/jobs/12345',
        }
        routing = _derive_ats_routing(job)
        assert routing['_ats_provider'] == 'greenhouse'
        assert routing['_ats_token'] == 'stripe'
        assert routing['_ats_job_id'] == '12345'

    def test_lever_routing(self):
        """Lever job URL → correct provider, token, posting_id."""
        job = {
            'source': 'lever_api',
            'canonical_url': 'https://jobs.lever.co/netflix/abcd-1234-efgh',
        }
        routing = _derive_ats_routing(job)
        assert routing['_ats_provider'] == 'lever'
        assert routing['_ats_token'] == 'netflix'
        assert routing['_ats_job_id'] == 'abcd-1234-efgh'

    def test_fallback_to_outbound_url(self):
        """Uses outbound_url when canonical_url is empty."""
        job = {
            'source': 'greenhouse_api',
            'canonical_url': '',
            'outbound_url': 'https://boards.greenhouse.io/airbnb/jobs/67890',
        }
        routing = _derive_ats_routing(job)
        assert routing['_ats_token'] == 'airbnb'
        assert routing['_ats_job_id'] == '67890'

    def test_no_url_returns_empty(self):
        """No URL → empty routing (will be skipped)."""
        job = {'source': 'greenhouse_api', 'canonical_url': '', 'outbound_url': ''}
        routing = _derive_ats_routing(job)
        assert routing['_ats_token'] == ''
        assert routing['_ats_job_id'] == ''

    def test_non_ats_url(self):
        """Non-ATS URL → empty token (will be skipped)."""
        job = {
            'source': 'builtin',
            'canonical_url': 'https://builtin.com/job/12345',
        }
        routing = _derive_ats_routing(job)
        assert routing['_ats_token'] == ''


# ── Supported Sources Tests ─────────────────────────────────────────────

class TestSupportedSources:

    def test_greenhouse_supported(self):
        assert 'greenhouse_api' in SUPPORTED_SOURCES

    def test_lever_supported(self):
        assert 'lever_api' in SUPPORTED_SOURCES

    def test_ashby_excluded(self):
        assert 'ashby_api' not in SUPPORTED_SOURCES

    def test_workday_excluded(self):
        assert 'workday_api' not in SUPPORTED_SOURCES


# ── Profile Tests ───────────────────────────────────────────────────────

class TestApplicantProfile:

    def test_full_name(self):
        p = ApplicantProfile('Andrew', 'Liu', 'a@b.com', '555', '', '', 'r.pdf')
        assert p.full_name == 'YOUR_NAME'

    def test_validate_missing_email(self):
        p = ApplicantProfile('Andrew', 'Liu', '', '555', '', '', 'r.pdf')
        errors = p.validate()
        assert any('email' in e for e in errors)

    def test_validate_missing_resume(self):
        p = ApplicantProfile('Andrew', 'Liu', 'a@b.com', '', '', '', '')
        errors = p.validate()
        assert any('resume_path' in e for e in errors)

    def test_validate_resume_not_found(self):
        p = ApplicantProfile('Andrew', 'Liu', 'a@b.com', '', '', '', '/no/such/file.pdf')
        errors = p.validate()
        assert any('not found' in e for e in errors)

    def test_validate_all_good(self):
        fd, resume_path = tempfile.mkstemp(suffix='.pdf', dir=_TEMP_DIR)
        os.write(fd, b"pdf")
        os.close(fd)
        try:
            p = ApplicantProfile('Andrew', 'Liu', 'a@b.com', '', '', '', resume_path)
            assert p.validate() == []
        finally:
            os.unlink(resume_path)
