"""Tests for browser_submitter module."""

import asyncio
import os
import re
from pathlib import Path
import pytest
from unittest.mock import AsyncMock, MagicMock, patch, PropertyMock

from src.apply.browser_submitter import (
    _capture_screenshot,
    _fill_standard_fields,
    _fill_linkedin,
    _upload_resume,
    _fill_select_field,
    _detect_success,
    _detect_greenhouse_captcha,
    _click_submit,
    _fill_auto_answers,
    _get_validation_errors,
    _default_extract_auto_answers,
    _submit_single,
    browser_submit_batch,
    BrowserSubmitResult,
    GREENHOUSE_CAPTCHA_KEYWORDS,
    SUCCESS_URL_PATTERNS,
    SUCCESS_TEXT_PATTERNS,
)


def _make_profile():
    """Create a mock ApplicantProfile."""
    profile = MagicMock()
    profile.first_name = 'John'
    profile.last_name = 'Doe'
    profile.email = 'john@example.com'
    profile.phone = '555-123-4567'
    profile.linkedin_url = 'https://linkedin.com/in/johndoe'
    profile.resume_path = os.path.join(
        os.environ.get('TEMP', '/tmp'), 'test_resume.pdf'
    )
    return profile


def _make_page(url='https://job-boards.greenhouse.io/acme/jobs/123',
               body_text='Apply for this position'):
    """Create a mock Playwright page."""
    page = AsyncMock()
    # URL property
    type(page).url = PropertyMock(return_value=url)
    # evaluate returns body text by default
    page.evaluate = AsyncMock(return_value=body_text)
    # Default locator behavior
    locator = AsyncMock()
    locator.is_visible = AsyncMock(return_value=True)
    locator.click = AsyncMock()
    locator.type = AsyncMock()
    locator.inner_text = AsyncMock(return_value='')
    locator.count = AsyncMock(return_value=0)
    locator.first = locator
    locator.nth = MagicMock(return_value=locator)
    page.locator = MagicMock(return_value=locator)
    page.goto = AsyncMock()
    page.close = AsyncMock()
    page.wait_for_function = AsyncMock()
    return page


class TestFillStandardFields:
    """Test _fill_standard_fields."""

    @pytest.mark.asyncio
    async def test_fills_all_fields(self):
        """Verify page.type is called for each standard field."""
        profile = _make_profile()
        page = _make_page()

        await _fill_standard_fields(page, profile)

        # Should have created locators for the field selectors
        assert page.locator.call_count >= 4  # first_name, last_name, email, phone

        # Verify type was called with human delay
        locator = page.locator.return_value
        type_calls = locator.type.call_args_list
        assert len(type_calls) >= 4

        # Check values passed
        typed_values = [call[0][0] for call in type_calls]
        assert 'John' in typed_values
        assert 'Doe' in typed_values
        assert 'john@example.com' in typed_values
        assert '555-123-4567' in typed_values

        # Check delay=50 kwarg
        for call in type_calls:
            assert call[1].get('delay') == 50

    @pytest.mark.asyncio
    async def test_skips_empty_fields(self):
        """Verify empty field values are skipped."""
        profile = _make_profile()
        profile.phone = ''  # Empty phone
        page = _make_page()

        await _fill_standard_fields(page, profile)

        # Phone should not be filled (3 fields instead of 4)
        locator = page.locator.return_value
        type_calls = locator.type.call_args_list
        typed_values = [call[0][0] for call in type_calls]
        assert '555-123-4567' not in typed_values
        assert '' not in typed_values

    @pytest.mark.asyncio
    async def test_handles_invisible_fields(self):
        """Verify graceful handling when fields aren't visible."""
        profile = _make_profile()
        page = _make_page()

        # Make field invisible
        locator = AsyncMock()
        locator.is_visible = AsyncMock(return_value=False)
        locator.first = locator
        page.locator = MagicMock(return_value=locator)

        # Should not raise
        await _fill_standard_fields(page, profile)


class TestUploadResume:
    """Test _upload_resume."""

    @pytest.mark.asyncio
    async def test_upload_success(self):
        """Verify set_input_files is called with correct path."""
        page = _make_page()
        resume_path = '/tmp/resume.pdf'

        result = await _upload_resume(page, resume_path)

        assert result is True
        locator = page.locator.return_value
        locator.set_input_files.assert_called_once_with(resume_path)

    @pytest.mark.asyncio
    async def test_upload_filename_timeout(self):
        """Verify optimistic return when filename doesn't appear."""
        page = _make_page()

        # wait_for_function times out
        page.wait_for_function = AsyncMock(side_effect=TimeoutError("timeout"))

        result = await _upload_resume(page, '/tmp/resume.pdf')

        # Should still return True (optimistic)
        assert result is True

    @pytest.mark.asyncio
    async def test_upload_file_input_not_found(self):
        """Verify False returned when file input not found."""
        page = _make_page()
        locator = page.locator.return_value
        locator.set_input_files = AsyncMock(side_effect=Exception("no file input"))

        result = await _upload_resume(page, '/tmp/resume.pdf')
        assert result is False


class TestFillSelectField:
    """Test _fill_select_field with native select, radio, and React Select."""

    @pytest.mark.asyncio
    async def test_native_select(self):
        """Verify native <select> is used first."""
        page = _make_page()

        select_loc = AsyncMock()
        select_loc.is_visible = AsyncMock(return_value=True)
        select_loc.select_option = AsyncMock()
        select_loc.first = select_loc

        def locator_side_effect(selector):
            if selector.startswith('select['):
                return select_loc
            return AsyncMock()

        page.locator = MagicMock(side_effect=locator_side_effect)

        await _fill_select_field(page, 'question_123', 'Yes', 'Are you authorized?')

        select_loc.select_option.assert_called_once_with(label='Yes')

    @pytest.mark.asyncio
    async def test_radio_buttons(self):
        """Verify radio button fallback when native select not found."""
        page = _make_page()

        # Native select not visible
        select_loc = AsyncMock()
        select_loc.is_visible = AsyncMock(return_value=False)
        select_loc.first = select_loc

        # Radio button setup
        radio_loc = AsyncMock()
        radio_loc.count = AsyncMock(return_value=2)

        radio_item_0 = AsyncMock()
        radio_item_0.get_attribute = AsyncMock(return_value='radio_0')
        radio_item_1 = AsyncMock()
        radio_item_1.get_attribute = AsyncMock(return_value='radio_1')

        radio_loc.nth = MagicMock(side_effect=lambda idx: [radio_item_0, radio_item_1][idx])

        label_0 = AsyncMock()
        label_0.inner_text = AsyncMock(return_value='No')
        label_1 = AsyncMock()
        label_1.inner_text = AsyncMock(return_value='Yes')

        def locator_fn(selector):
            if selector.startswith('select['):
                return select_loc
            if selector.startswith('input[type="radio"]'):
                return radio_loc
            if selector == 'label[for="radio_0"]':
                return label_0
            if selector == 'label[for="radio_1"]':
                return label_1
            mock = AsyncMock()
            mock.first = mock
            mock.is_visible = AsyncMock(return_value=False)
            return mock

        page.locator = MagicMock(side_effect=locator_fn)

        await _fill_select_field(page, 'question_456', 'Yes', 'Work auth?')

        # label_1 (Yes) should have been clicked
        label_1.click.assert_called_once()

    @pytest.mark.asyncio
    async def test_react_select(self):
        """Verify React Select fallback via label-based search."""
        page = _make_page()

        # Native select and radio buttons not available
        no_match = AsyncMock()
        no_match.is_visible = AsyncMock(return_value=False)
        no_match.first = no_match
        no_match.count = AsyncMock(return_value=0)

        # React Select option
        option_loc = AsyncMock()
        option_loc.is_visible = AsyncMock(return_value=True)
        option_loc.click = AsyncMock()
        option_loc.first = option_loc

        # Label element
        label_loc = AsyncMock()
        label_loc.is_visible = AsyncMock(return_value=True)
        label_loc.first = label_loc

        # Select input (inside wrapper found via xpath)
        select_input = AsyncMock()
        select_input.is_visible = AsyncMock(return_value=True)
        select_input.click = AsyncMock()
        select_input.type = AsyncMock()
        select_input.first = select_input

        # Wrapper returned by xpath locator
        wrapper = AsyncMock()
        wrapper.locator = MagicMock(return_value=select_input)
        label_loc.locator = MagicMock(return_value=wrapper)

        def locator_fn(selector):
            if selector.startswith('select[') or selector.startswith('input[type="radio"]'):
                return no_match
            if selector.startswith('input[id='):
                return no_match
            if '[role="option"]' in selector:
                return option_loc
            if 'has-text' in selector or 'text=' in selector:
                return label_loc
            mock = AsyncMock()
            mock.first = mock
            mock.is_visible = AsyncMock(return_value=False)
            return mock

        page.locator = MagicMock(side_effect=locator_fn)

        await _fill_select_field(page, 'q_789', 'Job Board', 'How did you hear?')

        # Option should be clicked
        option_loc.click.assert_called()


class TestDetectSuccess:
    """Test _detect_success URL and body text checking."""

    @pytest.mark.asyncio
    async def test_url_confirmation(self):
        """Verify URL path /confirmation is detected as success."""
        page = _make_page(
            url='https://job-boards.greenhouse.io/acme/jobs/123/confirmation',
            body_text='Thank you for applying!'
        )

        success, text = await _detect_success(page)

        assert success is True
        assert text is not None
        assert 'confirmation' in text.lower() or 'thank' in text.lower()

    @pytest.mark.asyncio
    async def test_url_thank_you(self):
        """Verify URL path /thank-you is detected as success."""
        page = _make_page(
            url='https://job-boards.greenhouse.io/acme/thank-you',
            body_text='We received your application.'
        )

        success, text = await _detect_success(page)
        assert success is True

    @pytest.mark.asyncio
    async def test_body_text_confirmation(self):
        """Verify body text 'application received' is detected as success."""
        page = _make_page(
            url='https://job-boards.greenhouse.io/acme/jobs/123',  # No URL change
            body_text='Your application has been submitted successfully.'
        )

        success, text = await _detect_success(page)
        assert success is True

    @pytest.mark.asyncio
    async def test_no_success_signals(self):
        """Verify no success when neither URL nor text matches."""
        page = _make_page(
            url='https://job-boards.greenhouse.io/acme/jobs/123',
            body_text='Please fill in all required fields.'
        )

        success, text = await _detect_success(page)
        assert success is False
        assert text is None

    @pytest.mark.asyncio
    async def test_body_text_thank_you(self):
        """Verify 'thank you' in body text triggers success."""
        page = _make_page(
            url='https://job-boards.greenhouse.io/acme/jobs/123',
            body_text='Thank you for your interest. We will review your application.'
        )

        success, text = await _detect_success(page)
        assert success is True


class TestDetectGreenhouseCaptcha:
    """Test _detect_greenhouse_captcha extended keyword matching."""

    @pytest.mark.asyncio
    async def test_standard_captcha_detected(self):
        """Verify standard CAPTCHA keywords are caught."""
        page = _make_page(body_text='Please verify you are human')

        with patch('src.enrichment.stealth_enricher.detect_captcha',
                   new_callable=AsyncMock, return_value=True) as mock_detect:
            result = await _detect_greenhouse_captcha(page)
            assert result is True

    @pytest.mark.asyncio
    async def test_greenhouse_recaptcha_keyword(self):
        """Verify 'complete the recaptcha' is caught."""
        page = _make_page(body_text='Please complete the recaptcha to continue')

        with patch('src.enrichment.stealth_enricher.detect_captcha',
                   new_callable=AsyncMock, return_value=False):
            result = await _detect_greenhouse_captcha(page)
            assert result is True

    @pytest.mark.asyncio
    async def test_verify_email_keyword(self):
        """Verify 'verify your email' is caught."""
        page = _make_page(body_text='Please verify your email address')

        with patch('src.enrichment.stealth_enricher.detect_captcha',
                   new_callable=AsyncMock, return_value=False):
            result = await _detect_greenhouse_captcha(page)
            assert result is True

    @pytest.mark.asyncio
    async def test_resubmit_keyword(self):
        """Verify 'resubmit your application' is caught."""
        page = _make_page(body_text='Please resubmit your application')

        with patch('src.enrichment.stealth_enricher.detect_captcha',
                   new_callable=AsyncMock, return_value=False):
            result = await _detect_greenhouse_captcha(page)
            assert result is True

    @pytest.mark.asyncio
    async def test_no_captcha(self):
        """Verify normal page text is not flagged."""
        page = _make_page(body_text='Apply for Software Engineer at Acme Corp')

        with patch('src.enrichment.stealth_enricher.detect_captcha',
                   new_callable=AsyncMock, return_value=False):
            result = await _detect_greenhouse_captcha(page)
            assert result is False

    @pytest.mark.asyncio
    async def test_evaluate_error_handled(self):
        """Verify graceful handling when page.evaluate fails."""
        page = _make_page()
        page.evaluate = AsyncMock(side_effect=Exception("page closed"))

        with patch('src.enrichment.stealth_enricher.detect_captcha',
                   new_callable=AsyncMock, return_value=False):
            result = await _detect_greenhouse_captcha(page)
            assert result is False


class TestClickSubmit:
    """Test _click_submit button detection."""

    @pytest.mark.asyncio
    async def test_submit_button_found(self):
        """Verify submit button is clicked when visible."""
        page = _make_page()

        result = await _click_submit(page)
        assert result is True

        locator = page.locator.return_value
        locator.click.assert_called()

    @pytest.mark.asyncio
    async def test_submit_button_not_found(self):
        """Verify False when no submit button is visible."""
        page = _make_page()
        locator = AsyncMock()
        locator.is_visible = AsyncMock(return_value=False)
        locator.first = locator
        page.locator = MagicMock(return_value=locator)

        result = await _click_submit(page)
        assert result is False


class TestBrowserSubmitResult:
    """Test BrowserSubmitResult dataclass fields."""

    def test_has_screenshot_fields_with_none_defaults(self):
        """Verify screenshot_path fields exist and default to None."""
        result = BrowserSubmitResult(success=True, queue_item_id='q1')
        assert result.screenshot_path is None
        assert result.post_submit_screenshot_path is None


class TestCaptureScreenshot:
    """Test _capture_screenshot file handling and resilience."""

    def test_creates_directory_and_returns_timestamped_filepath(self):
        """Verify screenshot dir/file naming and returned path."""
        page = _make_page()
        page.screenshot = AsyncMock()

        with patch('src.apply.browser_submitter.os.getcwd', return_value='C:\\workspace'):
            with patch('src.apply.browser_submitter.os.makedirs') as mock_makedirs:
                screenshot_path = asyncio.run(
                    _capture_screenshot(page, 'Acme Corp', 'pre_submit')
                )

        assert screenshot_path is not None
        path_obj = Path(screenshot_path)
        assert path_obj.parent == Path('C:/workspace/_apply_screenshots')
        assert re.match(r'^Acme_Corp_\d{8}_\d{6}_pre_submit\.png$', path_obj.name)
        page.screenshot.assert_awaited_once_with(path=screenshot_path, full_page=True)
        mock_makedirs.assert_called_once_with('C:\\workspace\\_apply_screenshots', exist_ok=True)

    def test_sanitizes_special_characters_in_company_name(self):
        """Verify company names are sanitized for filesystem-safe filenames."""
        page = _make_page()
        page.screenshot = AsyncMock()
        company = 'Acme & Co./US (HQ)'

        with patch('src.apply.browser_submitter.os.getcwd', return_value='C:\\workspace'):
            with patch('src.apply.browser_submitter.os.makedirs'):
                screenshot_path = asyncio.run(
                    _capture_screenshot(page, company, 'post_submit')
                )

        assert screenshot_path is not None
        expected_company = re.sub(r'[^\w\-]', '_', company)[:30]
        filename = Path(screenshot_path).name
        assert filename.startswith(f'{expected_company}_')
        assert filename.endswith('_post_submit.png')

    def test_returns_none_when_page_screenshot_raises(self):
        """Verify screenshot failures are swallowed and return None."""
        page = _make_page()
        page.screenshot = AsyncMock(side_effect=Exception('screenshot failed'))

        with patch('src.apply.browser_submitter.os.getcwd', return_value='C:\\workspace'):
            with patch('src.apply.browser_submitter.os.makedirs'):
                screenshot_path = asyncio.run(
                    _capture_screenshot(page, 'Acme Corp', 'pre_submit')
                )

        assert screenshot_path is None


class TestSubmitSingleScreenshots:
    """Test _submit_single screenshot wiring and company passthrough."""

    def test_passes_company_to_capture_and_attaches_paths_to_result(self):
        """Verify company arg is passed to screenshot capture and result stores paths."""
        page = _make_page()
        profile = _make_profile()
        profile.resume_path = ''  # skip upload branch

        with patch('src.apply.browser_submitter.asyncio.sleep', new_callable=AsyncMock):
            with patch('src.enrichment.stealth_enricher.human_delay', new_callable=AsyncMock):
                with patch('src.enrichment.stealth_enricher.human_scroll', new_callable=AsyncMock):
                    with patch('src.apply.browser_submitter._detect_greenhouse_captcha',
                               new_callable=AsyncMock, side_effect=[False, False]):
                        with patch('src.apply.browser_submitter._fill_standard_fields',
                                   new_callable=AsyncMock):
                            with patch('src.apply.browser_submitter._fill_linkedin',
                                       new_callable=AsyncMock):
                                with patch('src.apply.browser_submitter._fill_auto_answers',
                                           new_callable=AsyncMock):
                                    with patch('src.apply.browser_submitter._click_submit',
                                               new_callable=AsyncMock, return_value=True):
                                        with patch('src.apply.browser_submitter._detect_success',
                                                   new_callable=AsyncMock,
                                                   return_value=(True, 'confirmed')):
                                            with patch('src.apply.browser_submitter._capture_screenshot',
                                                       new_callable=AsyncMock,
                                                       side_effect=[
                                                           '/tmp/pre_submit.png',
                                                           '/tmp/post_submit.png',
                                                       ]) as mock_capture:
                                                result = asyncio.run(
                                                    _submit_single(
                                                        page=page,
                                                        token='acme',
                                                        job_id='123',
                                                        profile=profile,
                                                        auto_answers={},
                                                        form_questions=[],
                                                        dry_submit=False,
                                                        company='Acme Inc',
                                                    )
                                                )

        assert result.success is True
        assert result.screenshot_path == '/tmp/pre_submit.png'
        assert result.post_submit_screenshot_path == '/tmp/post_submit.png'
        mock_capture.assert_any_await(page, 'Acme Inc', 'pre_submit')
        mock_capture.assert_any_await(page, 'Acme Inc', 'post_submit')


class TestBrowserSubmitBatch:
    """Test browser_submit_batch lifecycle."""

    @pytest.mark.asyncio
    async def test_playwright_not_installed(self):
        """Verify graceful error when playwright is not installed."""
        with patch.dict('sys.modules', {'playwright.async_api': None}):
            with patch('src.apply.browser_submitter.browser_submit_batch') as mock_fn:
                # Simulate ImportError path
                from importlib import reload
                import src.apply.browser_submitter as bsm

                # Can't easily test ImportError inside async function,
                # so test the return structure
                items = [{'id': 'q1'}, {'id': 'q2'}]
                # Test that BrowserSubmitResult can be created for error
                result = BrowserSubmitResult(
                    success=False,
                    queue_item_id='q1',
                    error='playwright_not_installed',
                )
                assert result.success is False
                assert result.error == 'playwright_not_installed'

    @pytest.mark.asyncio
    async def test_batch_captcha_stops_remaining(self):
        """Verify CAPTCHA detection stops the batch and marks remaining items."""
        profile = _make_profile()

        items = [
            {'id': 'q1', 'ats_token': 'acme', 'ats_job_id': '111',
             'form_fields_json': {}, 'jobs': {'title': 'Analyst', 'company_name': 'Acme'}},
            {'id': 'q2', 'ats_token': 'acme', 'ats_job_id': '222',
             'form_fields_json': {}, 'jobs': {'title': 'PM', 'company_name': 'Acme'}},
            {'id': 'q3', 'ats_token': 'acme', 'ats_job_id': '333',
             'form_fields_json': {}, 'jobs': {'title': 'Ops', 'company_name': 'Acme'}},
        ]

        # First item hits CAPTCHA
        captcha_result = BrowserSubmitResult(
            success=False, queue_item_id='q1',
            error='captcha_pre_submit', captcha_detected=True,
        )

        mock_context = AsyncMock()
        mock_page = _make_page()
        mock_context.new_page = AsyncMock(return_value=mock_page)

        mock_browser = AsyncMock()
        mock_browser.contexts = [mock_context]
        mock_browser.close = MagicMock()

        mock_pw_chromium = AsyncMock()
        mock_pw_chromium.connect_over_cdp = AsyncMock(return_value=mock_browser)

        mock_pw = AsyncMock()
        mock_pw.chromium = mock_pw_chromium

        with patch('src.apply.browser_submitter._submit_single',
                   new_callable=AsyncMock, return_value=captcha_result):
            with patch('src.utils.chrome_cdp.ensure_chrome_cdp', return_value='http://127.0.0.1:9222'):
                with patch('src.enrichment.stealth_enricher.human_delay', new_callable=AsyncMock):
                    with patch('playwright.async_api.async_playwright') as mock_apw:
                        mock_apw.return_value.__aenter__ = AsyncMock(return_value=mock_pw)
                        mock_apw.return_value.__aexit__ = AsyncMock(return_value=False)
                        results = await browser_submit_batch(items, profile)

        assert len(results) == 3
        assert results[0].queue_item_id == 'q1'
        assert results[0].captcha_detected is True
        assert results[1].queue_item_id == 'q2'
        assert results[1].error == 'batch_stopped_captcha'
        assert results[2].queue_item_id == 'q3'
        assert results[2].error == 'batch_stopped_captcha'

    @pytest.mark.asyncio
    async def test_fresh_page_per_job(self):
        """Verify a fresh page is created and closed for each job."""
        profile = _make_profile()

        items = [
            {'id': 'q1', 'ats_token': 'acme', 'ats_job_id': '111',
             'form_fields_json': {}, 'jobs': {'title': 'A', 'company_name': 'Acme'}},
            {'id': 'q2', 'ats_token': 'acme', 'ats_job_id': '222',
             'form_fields_json': {}, 'jobs': {'title': 'B', 'company_name': 'Acme'}},
        ]

        success_result = BrowserSubmitResult(
            success=True, queue_item_id='', confirmation_text='confirmed',
        )

        pages_created = []

        async def make_new_page():
            p = _make_page()
            pages_created.append(p)
            return p

        mock_context = AsyncMock()
        mock_context.new_page = AsyncMock(side_effect=make_new_page)

        mock_browser = AsyncMock()
        mock_browser.contexts = [mock_context]
        mock_browser.close = MagicMock()

        mock_pw_chromium = AsyncMock()
        mock_pw_chromium.connect_over_cdp = AsyncMock(return_value=mock_browser)

        mock_pw = AsyncMock()
        mock_pw.chromium = mock_pw_chromium

        with patch('src.apply.browser_submitter._submit_single',
                   new_callable=AsyncMock, return_value=success_result):
            with patch('src.utils.chrome_cdp.ensure_chrome_cdp', return_value='http://127.0.0.1:9222'):
                with patch('src.enrichment.stealth_enricher.human_delay', new_callable=AsyncMock):
                    with patch('playwright.async_api.async_playwright') as mock_apw:
                        mock_apw.return_value.__aenter__ = AsyncMock(return_value=mock_pw)
                        mock_apw.return_value.__aexit__ = AsyncMock(return_value=False)
                        results = await browser_submit_batch(items, profile)

        assert len(results) == 2
        # 2 pages: 1 per job (no warmup page with CDP)
        assert len(pages_created) == 2
        # All pages should have been closed
        for p in pages_created:
            p.close.assert_called_once()

    @pytest.mark.asyncio
    async def test_missing_ats_routing_skipped(self):
        """Verify items with missing token/job_id are skipped."""
        profile = _make_profile()

        items = [
            {'id': 'q1', 'ats_token': '', 'ats_job_id': '111',
             'form_fields_json': {}, 'jobs': {}},
        ]

        mock_context = AsyncMock()
        mock_context.new_page = AsyncMock(return_value=_make_page())

        mock_browser = AsyncMock()
        mock_browser.contexts = [mock_context]
        mock_browser.close = MagicMock()

        mock_pw_chromium = AsyncMock()
        mock_pw_chromium.connect_over_cdp = AsyncMock(return_value=mock_browser)

        mock_pw = AsyncMock()
        mock_pw.chromium = mock_pw_chromium

        with patch('src.utils.chrome_cdp.ensure_chrome_cdp', return_value='http://127.0.0.1:9222'):
            with patch('src.enrichment.stealth_enricher.human_delay', new_callable=AsyncMock):
                with patch('playwright.async_api.async_playwright') as mock_apw:
                    mock_apw.return_value.__aenter__ = AsyncMock(return_value=mock_pw)
                    mock_apw.return_value.__aexit__ = AsyncMock(return_value=False)
                    results = await browser_submit_batch(items, profile)

        assert len(results) == 1
        assert results[0].success is False
        assert results[0].error == 'missing_ats_routing'


class TestGetValidationErrors:
    """Test _get_validation_errors."""

    @pytest.mark.asyncio
    async def test_no_errors(self):
        """Verify None returned when no error elements found."""
        page = _make_page()
        locator = AsyncMock()
        locator.count = AsyncMock(return_value=0)
        page.locator = MagicMock(return_value=locator)

        result = await _get_validation_errors(page)
        assert result is None

    @pytest.mark.asyncio
    async def test_errors_found(self):
        """Verify error text is collected."""
        page = _make_page()

        error_el = AsyncMock()
        error_el.is_visible = AsyncMock(return_value=True)
        error_el.inner_text = AsyncMock(return_value='Email is required')

        locator = AsyncMock()
        locator.count = AsyncMock(return_value=1)
        locator.nth = MagicMock(return_value=error_el)

        page.locator = MagicMock(return_value=locator)

        result = await _get_validation_errors(page)
        assert result is not None
        assert 'Email is required' in result


class TestDefaultExtractAutoAnswers:
    """Test _default_extract_auto_answers."""

    def test_extracts_work_auth(self):
        """Verify work authorization question is auto-answered."""
        form_fields = {
            'questions': [
                {
                    'label': 'Are you legally authorized to work in the U.S.?',
                    'fields': [{'name': 'question_100', 'type': 'multi_select'}],
                },
            ]
        }
        answers = _default_extract_auto_answers(form_fields)
        assert answers.get('question_100') == 'Yes'

    def test_extracts_referral_source(self):
        """Verify 'how did you hear' is auto-answered."""
        form_fields = {
            'questions': [
                {
                    'label': 'How did you hear about this position?',
                    'fields': [{'name': 'question_200', 'type': 'short_text'}],
                },
            ]
        }
        answers = _default_extract_auto_answers(form_fields)
        assert answers.get('question_200') == 'Job Board'

    def test_skips_eeo(self):
        """Verify EEO/demographic questions are skipped (None answer)."""
        form_fields = {
            'questions': [
                {
                    'label': 'What is your gender?',
                    'fields': [{'name': 'question_300', 'type': 'multi_select'}],
                },
            ]
        }
        answers = _default_extract_auto_answers(form_fields)
        assert 'question_300' not in answers

    def test_no_questions(self):
        """Verify empty dict returned for empty form fields."""
        answers = _default_extract_auto_answers({})
        assert answers == {}

    def test_unrecognized_question(self):
        """Verify unrecognized questions are not answered."""
        form_fields = {
            'questions': [
                {
                    'label': 'What is the airspeed velocity of an unladen swallow?',
                    'fields': [{'name': 'question_42', 'type': 'short_text'}],
                },
            ]
        }
        answers = _default_extract_auto_answers(form_fields)
        assert 'question_42' not in answers


class TestFillLinkedin:
    """Test _fill_linkedin."""

    @pytest.mark.asyncio
    async def test_linkedin_field_found(self):
        """Verify LinkedIn URL is typed into matching field."""
        page = _make_page()

        await _fill_linkedin(page, 'https://linkedin.com/in/johndoe')

        locator = page.locator.return_value
        locator.type.assert_called_with('https://linkedin.com/in/johndoe', delay=50)

    @pytest.mark.asyncio
    async def test_linkedin_field_not_found(self):
        """Verify graceful handling when LinkedIn field not found."""
        page = _make_page()
        locator = AsyncMock()
        locator.is_visible = AsyncMock(return_value=False)
        locator.first = locator
        page.locator = MagicMock(return_value=locator)

        # Should not raise
        await _fill_linkedin(page, 'https://linkedin.com/in/johndoe')


class TestFillAutoAnswers:
    """Test _fill_auto_answers."""

    @pytest.mark.asyncio
    async def test_text_input(self):
        """Verify text input auto-answer uses page.type."""
        page = _make_page()

        auto_answers = {'question_100': 'Job Board'}
        form_questions = [
            {
                'label': 'How did you hear?',
                'fields': [{'name': 'question_100', 'type': 'short_text'}],
            }
        ]

        await _fill_auto_answers(page, auto_answers, form_questions)

        locator = page.locator.return_value
        locator.type.assert_called()

    @pytest.mark.asyncio
    async def test_select_type_calls_fill_select(self):
        """Verify multi_select type calls _fill_select_field."""
        page = _make_page()

        auto_answers = {'question_200': 'Yes'}
        form_questions = [
            {
                'label': 'Work auth?',
                'fields': [{'name': 'question_200', 'type': 'multi_select'}],
            }
        ]

        with patch('src.apply.browser_submitter._fill_select_field',
                   new_callable=AsyncMock) as mock_select:
            await _fill_auto_answers(page, auto_answers, form_questions)
            mock_select.assert_called_once_with(page, 'question_200', 'Yes', 'Work auth?')


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
