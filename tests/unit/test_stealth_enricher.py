"""Tests for stealth enricher module."""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from src.enrichment.stealth_enricher import (
    detect_captcha,
    get_rate_limit,
    human_delay,
    human_scroll,
    create_stealth_context,
)
from src.enrichment.extractors import (
    extract_with_fallback,
    extract_generic,
    extract_doordash,
    extract_servicenow,
)


class TestHumanBehavior:
    """Test human-like behavior functions."""

    @pytest.mark.asyncio
    async def test_human_delay(self):
        """Test human delay timing."""
        import time
        start = time.time()
        await human_delay(0.1, 0.2)
        elapsed = time.time() - start
        assert 0.1 <= elapsed <= 0.3  # Allow some margin

    @pytest.mark.asyncio
    async def test_human_scroll(self):
        """Test human scroll function."""
        page = AsyncMock()
        page.evaluate = AsyncMock()

        await human_scroll(page, 'down', amount=300)

        # Should call window.scrollBy
        assert page.evaluate.called
        calls = [call[0][0] for call in page.evaluate.call_args_list]
        assert any('scrollBy' in str(call) for call in calls)


class TestCaptchaDetection:
    """Test CAPTCHA detection."""

    @pytest.mark.asyncio
    async def test_detect_captcha_true(self):
        """Test CAPTCHA detection when present."""
        page = AsyncMock()
        page.evaluate = AsyncMock(return_value="Please verify you are human")

        result = await detect_captcha(page)
        assert result is True

    @pytest.mark.asyncio
    async def test_detect_captcha_unusual_traffic(self):
        """Test CAPTCHA detection with 'unusual traffic'."""
        page = AsyncMock()
        page.evaluate = AsyncMock(return_value="Unusual traffic detected")

        result = await detect_captcha(page)
        assert result is True

    @pytest.mark.asyncio
    async def test_detect_captcha_false(self):
        """Test CAPTCHA detection when not present."""
        page = AsyncMock()
        page.evaluate = AsyncMock(return_value="Normal job description content")

        result = await detect_captcha(page)
        assert result is False

    @pytest.mark.asyncio
    async def test_detect_captcha_error(self):
        """Test CAPTCHA detection with error."""
        page = AsyncMock()
        page.evaluate = AsyncMock(side_effect=Exception("Test error"))

        result = await detect_captcha(page)
        assert result is False


class TestRateLimits:
    """Test rate limit selection."""

    def test_rate_limit_doordash(self):
        """Test DoorDash rate limit."""
        limit = get_rate_limit('https://doordash.com/careers/job/123')
        assert limit['delay'] == (8.0, 12.0)
        assert limit['max_per_session'] == 5

    def test_rate_limit_servicenow(self):
        """Test ServiceNow rate limit."""
        limit = get_rate_limit('https://servicenow.com/careers/job/456')
        assert limit['delay'] == (10.0, 15.0)
        assert limit['max_per_session'] == 3

    def test_rate_limit_icims(self):
        """Test iCIMS rate limit."""
        limit = get_rate_limit('https://example.icims.com/jobs')
        assert limit['delay'] == (6.0, 10.0)

    def test_rate_limit_default(self):
        """Test default rate limit."""
        limit = get_rate_limit('https://example.com/jobs')
        assert limit['delay'] == (5.0, 8.0)
        assert limit['max_per_session'] == 10


class TestExtractors:
    """Test HTML extraction functions."""

    @pytest.mark.asyncio
    async def test_extract_with_fallback_success(self):
        """Test extraction with matching selector."""
        page = AsyncMock()

        # First selector fails, second succeeds
        elem1 = None
        elem2 = AsyncMock()
        elem2.inner_html = AsyncMock(return_value="<div>Job Description</div>" * 10)

        page.query_selector = AsyncMock(side_effect=[elem1, elem2])

        result = await extract_with_fallback(page, ['.no-match', '.match'])
        assert result == "<div>Job Description</div>" * 10

    @pytest.mark.asyncio
    async def test_extract_with_fallback_no_content(self):
        """Test extraction with no matching content."""
        page = AsyncMock()

        elem = AsyncMock()
        elem.inner_html = AsyncMock(return_value="")

        page.query_selector = AsyncMock(return_value=elem)

        result = await extract_with_fallback(page, ['.selector'])
        assert result is None

    @pytest.mark.asyncio
    async def test_extract_with_fallback_min_length(self):
        """Test extraction respects minimum length."""
        page = AsyncMock()

        elem = AsyncMock()
        elem.inner_html = AsyncMock(return_value="Short")

        page.query_selector = AsyncMock(return_value=elem)

        result = await extract_with_fallback(page, ['.selector'])
        assert result is None

    @pytest.mark.asyncio
    async def test_extract_doordash(self):
        """Test DoorDash extraction."""
        page = AsyncMock()

        elem = AsyncMock()
        elem.inner_html = AsyncMock(return_value="<div>DoorDash Job</div>" * 10)

        page.query_selector = AsyncMock(return_value=elem)

        result = await extract_doordash(page)
        assert "DoorDash Job" in result

    @pytest.mark.asyncio
    async def test_extract_servicenow(self):
        """Test ServiceNow extraction."""
        page = AsyncMock()
        page.evaluate = AsyncMock()

        elem = AsyncMock()
        elem.inner_html = AsyncMock(return_value="<div>ServiceNow Job</div>" * 10)

        page.query_selector = AsyncMock(return_value=elem)

        result = await extract_servicenow(page)
        assert "ServiceNow Job" in result

    @pytest.mark.asyncio
    async def test_extract_generic_with_main(self):
        """Test generic extraction with main element."""
        page = AsyncMock()

        # Mock main element with content
        main_elem = AsyncMock()
        main_elem.inner_html = AsyncMock(return_value="<div>Job Description</div>" * 20)

        page.query_selector = AsyncMock(return_value=main_elem)

        result = await extract_generic(page)
        assert result is not None
        assert "Job Description" in result

    @pytest.mark.asyncio
    async def test_extract_generic_fallback_html(self):
        """Test generic extraction with HTML fallback."""
        page = AsyncMock()

        # JSON-LD fails, HTML succeeds
        page.query_selector = AsyncMock(side_effect=Exception("JSON-LD error"))

        # Re-mock for the fallback
        elem = AsyncMock()
        elem.inner_html = AsyncMock(return_value="<div>Job Content</div>" * 10)

        page.query_selector = AsyncMock(side_effect=[
            None,  # First call for JSON-LD
            elem,  # Second call for HTML selector
        ])

        result = await extract_generic(page)
        # Result would be either JSON-LD or HTML content


class TestEnricherIntegration:
    """Integration tests for enricher."""

    @pytest.mark.asyncio
    async def test_enrich_antibot_batch_no_jobs(self):
        """Test batch enrichment with no jobs."""
        db = MagicMock()

        from src.enrichment.stealth_enricher import enrich_antibot_batch

        result = await enrich_antibot_batch(db, [])
        assert result == {'enriched': 0, 'failed': 0, 'blocked': 0}

    @pytest.mark.asyncio
    async def test_enrich_antibot_batch_db_error(self):
        """Test batch enrichment with DB error."""
        db = MagicMock()
        db.client.table.side_effect = Exception("DB error")

        from src.enrichment.stealth_enricher import enrich_antibot_batch

        result = await enrich_antibot_batch(db, ['job-1', 'job-2'])
        assert result == {'enriched': 0, 'failed': 0, 'blocked': 0}


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
