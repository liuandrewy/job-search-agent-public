"""Submit Greenhouse applications via browser automation (Chrome CDP).

Fallback for Greenhouse boards that return 401 on API submissions.
Connects to the shared JobSearchBot Chrome instance via CDP for a real
browser profile with persistent cookies.  Human-like typing, scrolling,
and CAPTCHA detection.

Usage:
    from src.apply.browser_submitter import browser_submit_batch
    results = asyncio.run(browser_submit_batch(queue_items, profile))
"""

import asyncio
import logging
import os
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# Greenhouse-specific CAPTCHA keywords (checked in addition to stealth_enricher's)
GREENHOUSE_CAPTCHA_KEYWORDS = [
    'complete the recaptcha',
    'verify your email',
    'resubmit your application',
]

# Standard field selectors for Greenhouse forms
STANDARD_FIELD_SELECTORS = {
    'first_name': [
        'input[name="first_name"]',
        'input[id="first_name"]',
        'input[aria-label="First Name"]',
        'input[autocomplete="given-name"]',
    ],
    'last_name': [
        'input[name="last_name"]',
        'input[id="last_name"]',
        'input[aria-label="Last Name"]',
        'input[autocomplete="family-name"]',
    ],
    'email': [
        'input[name="email"]',
        'input[id="email"]',
        'input[aria-label="Email"]',
        'input[type="email"]',
        'input[autocomplete="email"]',
    ],
    'phone': [
        'input[name="phone"]',
        'input[id="phone"]',
        'input[aria-label="Phone"]',
        'input[autocomplete="tel"]',
    ],
}

LINKEDIN_SELECTORS = [
    'input[name*="linkedin"]',
    'input[id*="linkedin"]',
    'input[placeholder*="linkedin" i]',
    'input[name*="url"][name*="linkedin" i]',
]

SUBMIT_SELECTORS = [
    'button[type="submit"]',
    'button:has-text("Submit")',
    'button:has-text("Submit Application")',
    'input[type="submit"]',
]

# URL patterns indicating successful submission
SUCCESS_URL_PATTERNS = ['/confirmation', '/thank-you', '/thank_you', '/success', '/applied']
SUCCESS_TEXT_PATTERNS = [
    'thank you for applying',
    'thank you for your application',
    'thank you for your interest',
    'thanks for applying',
    'application received',
    'application has been submitted',
    'application has been received',
    'successfully submitted',
    'we have received your application',
    'your application has been received',
    'if there is a fit, someone will be getting back to you',
]


@dataclass
class BrowserSubmitResult:
    """Result of a single browser form submission."""
    success: bool
    queue_item_id: str
    confirmation_text: Optional[str] = None
    error: Optional[str] = None
    captcha_detected: bool = False
    screenshot_path: Optional[str] = None
    post_submit_screenshot_path: Optional[str] = None


async def browser_submit_batch(
    queue_items: List[Dict],
    profile,
    dry_submit: bool = False,
    auto_answers_extractor=None,
) -> List[BrowserSubmitResult]:
    """Submit multiple Greenhouse apps via shared Chrome CDP, fresh page per job.

    Connects to the shared JobSearchBot Chrome instance (launched on demand).
    Chrome is always visible (headed) — the CDP profile is a real browser.

    Args:
        queue_items: List of apply_queue rows (with ats_token, ats_job_id, form_fields_json)
        profile: ApplicantProfile instance
        dry_submit: Fill forms but don't click submit
        auto_answers_extractor: Optional callable(form_fields_json) -> dict of auto answers.
            If None, uses the default _extract_auto_answers_from_cache from auto_apply.

    Returns:
        List of BrowserSubmitResult
    """
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        logger.error("Playwright not installed. Run: pip install playwright")
        return [
            BrowserSubmitResult(
                success=False,
                queue_item_id=item.get('id', ''),
                error='playwright_not_installed',
            )
            for item in queue_items
        ]

    from src.utils.chrome_cdp import ensure_chrome_cdp
    from src.enrichment.stealth_enricher import human_delay

    # Ensure Chrome is running with CDP
    cdp_url = ensure_chrome_cdp()
    logger.info(f"Connected to Chrome CDP at {cdp_url}")

    results: List[BrowserSubmitResult] = []

    async with async_playwright() as p:
        browser = await p.chromium.connect_over_cdp(cdp_url)
        context = browser.contexts[0] if browser.contexts else await browser.new_context()

        try:
            # Process each item
            for i, item in enumerate(queue_items):
                queue_item_id = item.get('id', '')
                token = item.get('ats_token', '')
                ats_job_id = item.get('ats_job_id', '')
                job_info = item.get('jobs', {}) or {}
                job_title = job_info.get('title', 'Unknown')
                company = job_info.get('company_name', 'Unknown')

                logger.info(f"  [{i+1}/{len(queue_items)}] Browser submit: "
                           f"{company} - {job_title}")

                if not token or not ats_job_id:
                    results.append(BrowserSubmitResult(
                        success=False,
                        queue_item_id=queue_item_id,
                        error='missing_ats_routing',
                    ))
                    continue

                # Extract auto-answers from cached form fields
                form_fields = item.get('form_fields_json') or {}
                auto_answers = {}
                if form_fields:
                    if auto_answers_extractor:
                        auto_answers = auto_answers_extractor(form_fields)
                    else:
                        auto_answers = _default_extract_auto_answers(form_fields)

                # Get form questions for field type info
                form_questions = form_fields.get('questions', [])

                # Create fresh page for this submission
                page = await context.new_page()
                try:
                    result = await _submit_single(
                        page, token, ats_job_id, profile,
                        auto_answers, form_questions, dry_submit,
                        company=company,
                    )
                    result.queue_item_id = queue_item_id
                    results.append(result)

                    if result.captcha_detected:
                        logger.warning("CAPTCHA detected — stopping batch")
                        # Mark remaining items
                        for remaining in queue_items[i+1:]:
                            results.append(BrowserSubmitResult(
                                success=False,
                                queue_item_id=remaining.get('id', ''),
                                error='batch_stopped_captcha',
                            ))
                        break

                    if result.success:
                        logger.info(f"    -> SUCCESS: {result.confirmation_text or 'confirmed'}")
                    else:
                        logger.warning(f"    -> FAILED: {result.error}")

                except Exception as e:
                    logger.error(f"    -> ERROR: {e}")
                    results.append(BrowserSubmitResult(
                        success=False,
                        queue_item_id=queue_item_id,
                        error=str(e),
                    ))
                finally:
                    await page.close()

                # Rate limit between submissions
                if i < len(queue_items) - 1:
                    await human_delay(5.0, 8.0)

        finally:
            # Don't close the browser — it's the shared Chrome instance
            # Just disconnect the CDP connection
            browser.close()

    return results


async def _capture_screenshot(page, company: str, suffix: str) -> Optional[str]:
    """Save a full-page screenshot and return the file path."""
    screenshot_dir = os.path.join(os.getcwd(), '_apply_screenshots')
    os.makedirs(screenshot_dir, exist_ok=True)

    safe_company = re.sub(r'[^\w\-]', '_', company)[:30]
    ts = datetime.now().strftime('%Y%m%d_%H%M%S')
    filename = f"{safe_company}_{ts}_{suffix}.png"
    filepath = os.path.join(screenshot_dir, filename)

    try:
        await page.screenshot(path=filepath, full_page=True)
        logger.info(f"    Screenshot saved: {filepath}")
        return filepath
    except Exception as e:
        logger.warning(f"    Screenshot failed: {e}")
        return None


async def _submit_single(
    page,
    token: str,
    job_id: str,
    profile,
    auto_answers: Dict[str, str],
    form_questions: List[Dict],
    dry_submit: bool = False,
    company: str = 'unknown',
) -> BrowserSubmitResult:
    """Fill and submit one Greenhouse form. Returns BrowserSubmitResult."""
    from src.enrichment.stealth_enricher import human_delay, human_scroll, detect_captcha

    url = f'https://job-boards.greenhouse.io/{token}/jobs/{job_id}'

    try:
        # Navigate
        await page.goto(url, wait_until='domcontentloaded', timeout=60000)
    except Exception as e:
        return BrowserSubmitResult(
            success=False,
            queue_item_id='',
            error=f'navigation_failed: {e}',
        )

    # Wait for Remix SPA hydration
    await human_delay(2.0, 4.0)

    # Pre-CAPTCHA check
    if await _detect_greenhouse_captcha(page):
        return BrowserSubmitResult(
            success=False,
            queue_item_id='',
            error='captcha_pre_submit',
            captcha_detected=True,
        )

    # Fill standard fields
    await _fill_standard_fields(page, profile)
    await human_delay(0.5, 1.0)

    # Fill LinkedIn
    if profile.linkedin_url:
        await _fill_linkedin(page, profile.linkedin_url, form_questions)
        await human_delay(0.3, 0.7)

    # Upload resume
    if profile.resume_path and os.path.isfile(profile.resume_path):
        uploaded = await _upload_resume(page, profile.resume_path)
        if not uploaded:
            logger.warning("Resume upload may have failed — continuing optimistically")
        await human_delay(0.5, 1.5)

    # Fill auto-answerable fields
    if auto_answers:
        await _fill_auto_answers(page, auto_answers, form_questions)
        await human_delay(0.3, 0.7)

    # Scroll to make submit button visible
    await human_scroll(page, 'down', amount=500)
    await human_delay(0.5, 1.0)

    # Pre-submit screenshot (always capture for review)
    await page.evaluate('window.scrollTo(0, 0)')
    await asyncio.sleep(0.5)
    pre_screenshot = await _capture_screenshot(page, company, 'pre_submit')

    if dry_submit:
        logger.info("    DRY-SUBMIT: form filled, skipping submit click")
        logger.info("    Pausing 120s for inspection (close browser or wait)...")
        await asyncio.sleep(120)
        return BrowserSubmitResult(
            success=False,
            queue_item_id='',
            confirmation_text='dry_submit_completed',
            error='dry_submit',
            screenshot_path=pre_screenshot,
        )

    # Click submit
    submitted = await _click_submit(page)
    if not submitted:
        return BrowserSubmitResult(
            success=False,
            queue_item_id='',
            error='submit_button_not_found',
            screenshot_path=pre_screenshot,
        )

    # Wait for response
    await human_delay(3.0, 5.0)

    # Post-submit screenshot
    post_screenshot = await _capture_screenshot(page, company, 'post_submit')

    # Post-submit CAPTCHA check
    if await _detect_greenhouse_captcha(page):
        return BrowserSubmitResult(
            success=False,
            queue_item_id='',
            error='captcha_post_submit',
            captcha_detected=True,
            screenshot_path=pre_screenshot,
            post_submit_screenshot_path=post_screenshot,
        )

    # Detect success
    success, confirmation_text = await _detect_success(page)

    if success:
        return BrowserSubmitResult(
            success=True,
            queue_item_id='',
            confirmation_text=confirmation_text,
            screenshot_path=pre_screenshot,
            post_submit_screenshot_path=post_screenshot,
        )

    # Check for validation errors
    error_text = await _get_validation_errors(page)
    if error_text:
        return BrowserSubmitResult(
            success=False,
            queue_item_id='',
            error=f'validation_error: {error_text[:200]}',
            screenshot_path=pre_screenshot,
            post_submit_screenshot_path=post_screenshot,
        )

    # No validation errors and no CAPTCHA = form likely submitted successfully
    return BrowserSubmitResult(
        success=True,
        queue_item_id='',
        confirmation_text='no_validation_errors_post_submit',
        screenshot_path=pre_screenshot,
        post_submit_screenshot_path=post_screenshot,
    )


async def _fill_standard_fields(page, profile) -> None:
    """Fill first_name, last_name, email, phone, and location with human-like typing."""
    from src.enrichment.stealth_enricher import human_delay

    fields = {
        'first_name': profile.first_name,
        'last_name': profile.last_name,
        'email': profile.email,
        'phone': profile.phone,
    }

    # Also fill location city if the field exists (built-in Greenhouse field)
    LOCATION_SELECTORS = [
        'input[aria-label*="Location" i]',
        'input[id*="location"]',
        'input[placeholder*="location" i]',
        'input[placeholder*="city" i]',
    ]
    for selector in LOCATION_SELECTORS:
        try:
            loc = page.locator(selector).first
            if await loc.is_visible(timeout=500):
                await loc.click()
                await loc.type('Austin, TX', delay=50)
                await human_delay(0.3, 0.5)
                # If it opened a suggestions dropdown, pick first option
                try:
                    option = page.locator('[role="option"]:has-text("Austin")').first
                    if await option.is_visible(timeout=2000):
                        await option.click()
                except Exception:
                    pass
                break
        except Exception:
            continue

    for field_key, value in fields.items():
        if not value:
            continue

        # Phone needs country code dropdown filled first
        if field_key == 'phone':
            await _fill_country_code(page)
            await human_delay(0.3, 0.5)

        selectors = STANDARD_FIELD_SELECTORS.get(field_key, [])
        filled = False
        for selector in selectors:
            try:
                locator = page.locator(selector).first
                if await locator.is_visible(timeout=2000):
                    await locator.click()
                    await locator.type(value, delay=50)
                    filled = True
                    break
            except Exception:
                continue

        if not filled:
            logger.debug(f"Could not fill standard field: {field_key}")


async def _fill_country_code(page, country: str = 'United States') -> None:
    """Select country code from the React Select dropdown near the phone field.

    Greenhouse renders a React Select for country code next to phone input.
    The dropdown is typically labeled "Country" and contains entries like
    "United States +1".
    """
    from src.enrichment.stealth_enricher import human_delay

    try:
        # Find the country code React Select container near "Country" or "Phone"
        # It's rendered as a div with class containing "select" near the phone section
        # Strategy: click the country dropdown, then type to search, then select
        for selector in [
            'label:has-text("Country") + div',
            'div[class*="select"]:near(input[name="phone"])',
            '#phone_country_code',
            'input[id*="country"]',
        ]:
            try:
                locator = page.locator(selector).first
                if await locator.is_visible(timeout=1000):
                    await locator.click()
                    await human_delay(0.3, 0.5)

                    # Type to search for the country
                    await page.keyboard.type('United States', delay=40)
                    await human_delay(0.3, 0.5)

                    # Click the matching option
                    option = page.locator(f'[role="option"]:has-text("{country}")').first
                    if await option.is_visible(timeout=2000):
                        await option.click()
                        logger.debug(f"Selected country code: {country}")
                        return
            except Exception:
                continue

        # Fallback: try clicking any React Select container that contains "Country"
        # and then selecting United States
        try:
            # Look for the select__control div within the phone section
            phone_section = page.locator('div:has(> input[name="phone"])').first
            select_control = phone_section.locator('div[class*="select__control"]').first
            if await select_control.is_visible(timeout=1000):
                await select_control.click()
                await human_delay(0.3, 0.5)
                await page.keyboard.type('United States', delay=40)
                await human_delay(0.3, 0.5)
                option = page.locator(f'[role="option"]:has-text("{country}")').first
                if await option.is_visible(timeout=2000):
                    await option.click()
                    logger.debug("Selected country code via phone section fallback")
                    return
        except Exception:
            pass

        logger.debug("Country code dropdown not found — may default to US")

    except Exception as e:
        logger.debug(f"Country code fill failed: {e}")


async def _fill_linkedin(page, linkedin_url: str,
                        form_questions: Optional[List[Dict]] = None) -> None:
    """Find and fill LinkedIn URL field.

    Strategy:
    1. Try direct selectors (input[name*="linkedin"] etc.)
    2. Fall back to form_questions: find question labeled "LinkedIn" and fill by its name
    3. Try aria-label containing "LinkedIn"
    """
    # Strategy 1: Direct selector match
    for selector in LINKEDIN_SELECTORS:
        try:
            locator = page.locator(selector).first
            if await locator.is_visible(timeout=1000):
                await locator.click()
                await locator.type(linkedin_url, delay=50)
                return
        except Exception:
            continue

    # Strategy 2: Find from form_questions by label (handles question_XXXXX names)
    if form_questions:
        for q in form_questions:
            label = (q.get('label') or '').lower()
            if 'linkedin' in label:
                for f in q.get('fields', []):
                    name = f.get('name', '')
                    if name:
                        try:
                            selector = f'input[name="{name}"], input[id="{name}"]'
                            locator = page.locator(selector).first
                            if await locator.is_visible(timeout=1000):
                                await locator.click()
                                await locator.type(linkedin_url, delay=50)
                                logger.debug(f"Filled LinkedIn via question name: {name}")
                                return
                        except Exception:
                            continue

    # Strategy 3: Try aria-label
    try:
        locator = page.locator('input[aria-label*="LinkedIn" i]').first
        if await locator.is_visible(timeout=1000):
            await locator.click()
            await locator.type(linkedin_url, delay=50)
            return
    except Exception:
        pass

    logger.debug("LinkedIn field not found — skipping")


async def _upload_resume(page, resume_path: str) -> bool:
    """Upload resume via file input, wait for filename to appear (10s timeout)."""
    try:
        file_input = page.locator('input[type="file"]').first
        await file_input.set_input_files(resume_path)

        # Wait for filename to appear in the page (up to 10s)
        filename = os.path.basename(resume_path)
        try:
            await page.wait_for_function(
                f'document.body.innerText.includes("{filename}")',
                timeout=10000,
            )
            return True
        except Exception:
            # Timeout waiting for filename — may still have uploaded
            logger.debug("Resume filename not visible in page text after upload")
            return True  # Optimistic — set_input_files succeeded

    except Exception as e:
        logger.warning(f"Resume upload failed: {e}")
        return False


async def _fill_auto_answers(
    page, auto_answers: Dict[str, str], form_questions: List[Dict]
) -> None:
    """Fill auto-answerable fields (selects, radios, text inputs)."""
    # Build a lookup of field name -> question info
    question_lookup = {}
    for q in form_questions:
        for f in q.get('fields', []):
            name = f.get('name', '')
            if name:
                question_lookup[name] = {
                    'label': q.get('label', ''),
                    'type': f.get('type', ''),
                    'values': f.get('values', []),
                }

    for field_name, answer in auto_answers.items():
        if not answer:
            continue

        q_info = question_lookup.get(field_name, {})
        field_type = q_info.get('type', '')
        label = q_info.get('label', '')

        if field_type in ('multi_select', 'multi_value_single_select'):
            await _fill_select_field(page, field_name, answer, label)
        elif field_type == 'long_text':
            try:
                locator = page.locator(f'textarea[name="{field_name}"]').first
                if await locator.is_visible(timeout=2000):
                    await locator.click()
                    await locator.type(answer, delay=30)
            except Exception:
                logger.debug(f"Could not fill textarea: {field_name}")
        else:
            # Default: try as text input (by name first, then by id)
            filled = False
            for selector in [f'input[name="{field_name}"]', f'input[id="{field_name}"]']:
                try:
                    locator = page.locator(selector).first
                    if await locator.is_visible(timeout=1000):
                        await locator.click()
                        await locator.type(answer, delay=50)
                        filled = True
                        break
                except Exception:
                    continue
            if not filled:
                # May be a select field disguised as short_text
                await _fill_select_field(page, field_name, answer, label)


async def _fill_select_field(
    page, field_name: str, answer: str, label: str
) -> None:
    """Handle native select, radio buttons, or React Select.

    Greenhouse uses React Select (not native <select>). The DOM structure is:
      <div class="field-wrapper">
        <label id="X-label" aria-label="Question text">Question text</label>
        <div class="select__control"> ... <input class="select__input" /> </div>
      </div>

    Strategy:
    1. Try native <select> (rare on Greenhouse)
    2. Try radio buttons
    3. React Select: find by aria-label or label text, click to open, type to search, select option
    """
    answer_lower = answer.lower()

    # 1. Try native <select>
    try:
        select_loc = page.locator(f'select[name="{field_name}"]').first
        if await select_loc.is_visible(timeout=500):
            await select_loc.select_option(label=answer)
            return
    except Exception:
        pass

    # 2. Try radio buttons
    try:
        radios = page.locator(f'input[type="radio"][name="{field_name}"]')
        count = await radios.count()
        for idx in range(count):
            radio = radios.nth(idx)
            radio_id = await radio.get_attribute('id')
            if radio_id:
                label_el = page.locator(f'label[for="{radio_id}"]')
                label_text = await label_el.inner_text()
                if answer_lower in label_text.lower():
                    await label_el.click()
                    return
            radio_value = await radio.get_attribute('value')
            if radio_value and answer_lower in radio_value.lower():
                await radio.click()
                return
    except Exception:
        pass

    # 3. React Select by field ID — Greenhouse renders select inputs with id=field_name
    #    and role="combobox", class="select__input"
    try:
        combobox = page.locator(f'input[id="{field_name}"][role="combobox"], input[id="{field_name}"].select__input').first
        if await combobox.is_visible(timeout=1000):
            await combobox.scroll_into_view_if_needed()
            await asyncio.sleep(0.3)
            await combobox.click()
            await asyncio.sleep(0.3)
            await combobox.fill('')  # clear any existing text
            await combobox.type(answer, delay=40)
            await asyncio.sleep(0.5)

            # Find exact match first, then partial match
            # Use JS to find the option with exact text match
            clicked = await page.evaluate(f'''() => {{
                const options = document.querySelectorAll('[role="option"]');
                const answer = "{answer}";
                // Exact match first
                for (const opt of options) {{
                    if (opt.textContent.trim() === answer) {{
                        opt.click();
                        return true;
                    }}
                }}
                // Starts-with match
                for (const opt of options) {{
                    if (opt.textContent.trim().toLowerCase().startsWith(answer.toLowerCase())) {{
                        opt.click();
                        return true;
                    }}
                }}
                return false;
            }}''')

            if clicked:
                logger.debug(f"Filled React Select by ID '{field_name}' = '{answer}'")
                return
            # No matching option — press Escape to close dropdown
            await page.keyboard.press('Escape')
    except Exception:
        pass

    # 4. React Select by label text (fallback)
    if label:
        if await _fill_react_select_by_label(page, label, answer):
            return

    logger.debug(f"Could not fill select field: {field_name} = {answer} (label: {label})")


async def _fill_react_select_by_label(page, label: str, answer: str) -> bool:
    """Find a React Select dropdown by its question label text and select an option.

    Greenhouse renders React Select with:
    - A label element containing the question text
    - A sibling div with class "select__control"
    - Inside that, an input with class "select__input" for type-to-search

    Returns True if successfully filled, False otherwise.
    """
    try:
        # Truncate label for matching (some have very long text)
        search_label = label[:60].replace('"', '\\"')

        # Strategy A: Find label by aria-label, then click the select control nearby
        # Greenhouse labels use aria-label attribute matching the label text
        for label_selector in [
            f'label:has-text("{search_label}")',
            f'text="{search_label}"',
        ]:
            try:
                label_el = page.locator(label_selector).first
                if not await label_el.is_visible(timeout=500):
                    continue

                # Find the parent wrapper, then find the select control within it
                # Go up to the field container and find the select input
                wrapper = label_el.locator('xpath=ancestor::div[contains(@class, "field") or contains(@class, "question") or contains(@class, "wrapper")][1]')
                select_input = wrapper.locator('input[class*="select__input"], input[role="combobox"]').first

                if await select_input.is_visible(timeout=500):
                    await select_input.click()
                    await asyncio.sleep(0.3)
                    await select_input.type(answer, delay=40)
                    await asyncio.sleep(0.5)

                    option = page.locator(f'[role="option"]:has-text("{answer}")').first
                    if await option.is_visible(timeout=2000):
                        await option.click()
                        logger.debug(f"Filled React Select '{label[:40]}' = '{answer}'")
                        return True
                    else:
                        # Typed text didn't match — press Escape and try clicking directly
                        await page.keyboard.press('Escape')

            except Exception:
                continue

        # Strategy B: Find select__control divs and check their preceding label
        controls = page.locator('div[class*="select__control"]')
        count = await controls.count()
        for idx in range(count):
            try:
                control = controls.nth(idx)
                # Check if the label text appears nearby (in the parent element)
                parent = control.locator('xpath=ancestor::div[1]')
                parent_text = await parent.inner_text()
                if label[:30].lower() in parent_text.lower():
                    await control.click()
                    await asyncio.sleep(0.3)

                    # Type to search
                    await page.keyboard.type(answer, delay=40)
                    await asyncio.sleep(0.5)

                    option = page.locator(f'[role="option"]:has-text("{answer}")').first
                    if await option.is_visible(timeout=2000):
                        await option.click()
                        logger.debug(f"Filled React Select via control scan '{label[:40]}' = '{answer}'")
                        return True

                    await page.keyboard.press('Escape')
            except Exception:
                continue

    except Exception as e:
        logger.debug(f"React Select fill failed for '{label[:40]}': {e}")

    return False


async def _click_submit(page) -> bool:
    """Click the submit button. Returns True if button was found and clicked."""
    for selector in SUBMIT_SELECTORS:
        try:
            locator = page.locator(selector).first
            if await locator.is_visible(timeout=2000):
                await locator.click()
                return True
        except Exception:
            continue

    logger.warning("Submit button not found")
    return False


async def _detect_success(page) -> Tuple[bool, Optional[str]]:
    """Check URL change (primary) + body text (secondary) for success.

    Returns:
        (success, confirmation_text)
    """
    # Primary: check URL path
    current_url = page.url
    for pattern in SUCCESS_URL_PATTERNS:
        if pattern in current_url.lower():
            # Confirmed via URL
            try:
                body = await page.evaluate('document.body.innerText')
                snippet = body[:200] if body else ''
            except Exception:
                snippet = ''
            return True, f'url:{pattern} {snippet}'.strip()

    # Secondary: check body text
    try:
        body_text = await page.evaluate('document.body.innerText')
        if body_text:
            text_lower = body_text.lower()
            for pattern in SUCCESS_TEXT_PATTERNS:
                if pattern in text_lower:
                    # Find the matching line for confirmation text
                    for line in body_text.split('\n'):
                        if pattern in line.lower():
                            return True, line.strip()[:200]
                    return True, pattern
    except Exception:
        pass

    return False, None


async def _detect_greenhouse_captcha(page) -> bool:
    """Extended CAPTCHA check: standard stealth_enricher keywords + Greenhouse-specific."""
    from src.enrichment.stealth_enricher import detect_captcha

    # Standard CAPTCHA check
    if await detect_captcha(page):
        return True

    # Greenhouse-specific patterns
    try:
        body_text = await page.evaluate('document.body.innerText')
        if body_text:
            text_lower = body_text.lower()
            for keyword in GREENHOUSE_CAPTCHA_KEYWORDS:
                if keyword in text_lower:
                    logger.warning(f"Greenhouse CAPTCHA keyword detected: {keyword}")
                    return True
    except Exception:
        pass

    return False


async def _get_validation_errors(page) -> Optional[str]:
    """Check for visible validation error messages on the page."""
    error_selectors = [
        '[class*="error"]',
        '[class*="Error"]',
        '[role="alert"]',
        '.field-error',
        '.form-error',
        '.validation-error',
    ]

    errors = []
    for selector in error_selectors:
        try:
            elements = page.locator(selector)
            count = await elements.count()
            for idx in range(min(count, 5)):  # Cap at 5 errors
                el = elements.nth(idx)
                if await el.is_visible():
                    text = await el.inner_text()
                    if text and text.strip():
                        errors.append(text.strip())
        except Exception:
            continue

    if errors:
        return '; '.join(errors[:3])
    return None


def _default_extract_auto_answers(form_fields: dict) -> dict:
    """Extract auto-answerable question responses from cached form probe data.

    This is a fallback when no external extractor is provided. It reuses the
    form_prober patterns.
    """
    from src.apply.form_prober import _get_auto_answer, _NO_MATCH

    answers = {}
    questions = form_fields.get('questions', [])
    for q in questions:
        label = (q.get('label') or '').strip()
        answer = _get_auto_answer(label)
        if answer is not _NO_MATCH and answer is not None:
            for f in q.get('fields', []):
                if f.get('name'):
                    answers[f['name']] = answer
    return answers
