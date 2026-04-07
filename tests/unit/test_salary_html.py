"""Tests for HTML stripping in salary parsing."""

import pytest
from src.discovery.salary_parser import parse_salary_text
from src.processing.data_cleanup import normalize_salary


class TestParseSalaryTextHtmlStripping:
    """parse_salary_text should strip HTML tags and entities from salary text."""

    def test_greenhouse_metadata_with_html_entities_and_tags(self):
        """Real-world Greenhouse metadata: HTML entities + div/span tags."""
        text = (
            'Base Salary Range:&lt;/div&gt;&lt;div class=&quot;pay-range&quot;&gt;'
            '&lt;span&gt;$150,000&lt;/span&gt;&lt;span&gt;&mdash;&lt;/span&gt;'
            '&lt;span&gt;$185,000 USD&lt;/span&gt;'
        )
        result = parse_salary_text(text)
        assert result['salary_min'] == 150000
        assert result['salary_max'] == 185000
        assert '<' not in result['salary_text']
        assert '&lt;' not in result['salary_text']
        assert '&gt;' not in result['salary_text']
        assert '$150,000' in result['salary_text']
        assert '$185,000' in result['salary_text']

    def test_raw_html_tags_in_content(self):
        """Greenhouse content fallback with raw HTML tags."""
        text = 'Compensation Range: </b><ul><li>$211,200 - $264,000'
        result = parse_salary_text(text)
        assert result['salary_min'] == 211200
        assert result['salary_max'] == 264000
        assert '<' not in result['salary_text']
        assert '</b>' not in result['salary_text']

    def test_single_value_with_html(self):
        """Single salary value wrapped in HTML."""
        text = 'Base Salary</div><div><span>$200,000'
        result = parse_salary_text(text)
        assert result['salary_min'] == 200000
        assert result['salary_max'] == 200000
        assert '<' not in result['salary_text']

    def test_clean_text_unchanged(self):
        """Clean text should pass through unaffected."""
        text = '$120,000 - $150,000'
        result = parse_salary_text(text)
        assert result['salary_text'] == '$120,000 - $150,000'
        assert result['salary_min'] == 120000
        assert result['salary_max'] == 150000

    def test_html_entity_amp(self):
        """Ampersand entity gets decoded."""
        text = '$100,000 &amp; benefits'
        result = parse_salary_text(text)
        assert '&amp;' not in result['salary_text']
        assert '&' in result['salary_text']

    def test_empty_and_none(self):
        """Empty/None inputs still handled."""
        assert parse_salary_text('')['salary_text'] is None
        assert parse_salary_text(None)['salary_text'] is None


class TestNormalizeSalaryHtmlStripping:
    """normalize_salary should strip HTML before normalizing."""

    def test_html_entities_stripped(self):
        """HTML entities in salary_text get cleaned."""
        text = '&lt;span&gt;$150,000&lt;/span&gt; - &lt;span&gt;$185,000&lt;/span&gt;'
        new_text, new_min, new_max = normalize_salary(text, None, None)
        assert new_text is not None
        assert '<' not in new_text
        assert '&lt;' not in new_text
        assert new_min == 150000
        assert new_max == 185000

    def test_raw_html_tags_stripped(self):
        """Raw HTML tags in salary_text get cleaned."""
        text = '<div class="salary">$120,000 - $150,000</div>'
        new_text, new_min, new_max = normalize_salary(text, None, None)
        assert '<' not in new_text
        assert new_min == 120000
        assert new_max == 150000

    def test_clean_text_still_normalized(self):
        """Clean text still gets normal normalization."""
        text = '$120,000 - $150,000 USD annually'
        new_text, new_min, new_max = normalize_salary(text, None, None)
        assert new_text is not None
        assert 'annually' not in new_text.lower()
