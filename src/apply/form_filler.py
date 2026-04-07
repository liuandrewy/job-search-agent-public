"""Generic Greenhouse form toolkit — scanner + actuators for Claude to orchestrate.

Python handles: connecting, scanning, filling individual fields, screenshots.
Claude handles: deciding what to fill, what answers to use, reviewing results.

Every function is independently callable, verbose, and returns structured results.

Usage (from Claude Code via Bash):
    python -c "
    from src.apply.form_filler import FormFiller
    import asyncio, json
    ff = FormFiller()
    result = asyncio.run(ff.navigate('https://job-boards.greenhouse.io/company/jobs/123'))
    print(json.dumps(result, indent=2))
    "
"""

import asyncio
import logging
import os
import re
from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Dict, List, Optional, Any

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)-8s %(message)s', datefmt='%H:%M:%S')


@dataclass
class FieldInfo:
    """One form field's full state."""
    id: str
    name: str
    label: str
    field_type: str  # text, combobox, file, textarea, checkbox, tel
    role: str
    required: bool
    value: str  # current text value
    select_display: str  # React Select displayed text (e.g., "Yes", "Bachelor's Degree")
    is_multi_select: bool
    visible: bool

    @property
    def is_filled(self) -> bool:
        return bool(self.value or self.select_display)

    @property
    def is_empty_required(self) -> bool:
        return self.required and not self.is_filled


@dataclass
class FillResult:
    """Result of a single fill operation."""
    field_id: str
    action: str  # fill_text, fill_react_select, skip, autofill, upload_resume
    success: bool
    value_set: str = ''
    error: str = ''

    def __str__(self):
        status = 'OK' if self.success else f'FAIL: {self.error}'
        return f'[{self.action}] {self.field_id} = "{self.value_set}" -> {status}'


class FormFiller:
    """Greenhouse form toolkit. Each method is independently callable."""

    def __init__(self):
        self._browser = None
        self._context = None
        self._page = None

    async def navigate(self, url: str) -> Dict[str, Any]:
        """Connect to Chrome CDP, close stale greenhouse tabs, navigate to URL.

        Returns: {success, url, title, error}
        """
        from playwright.async_api import async_playwright
        from src.utils.chrome_cdp import ensure_chrome_cdp

        cdp_url = ensure_chrome_cdp()
        logger.info(f"CDP ready at {cdp_url}")

        self._pw = await async_playwright().start()
        self._browser = await self._pw.chromium.connect_over_cdp(cdp_url)
        self._context = self._browser.contexts[0] if self._browser.contexts else await self._browser.new_context()

        # Close stale greenhouse tabs
        closed = 0
        for pg in self._context.pages:
            if 'greenhouse' in pg.url:
                await pg.close()
                closed += 1
        if closed:
            logger.info(f"Closed {closed} stale greenhouse tab(s)")
        await asyncio.sleep(1)

        self._page = await self._context.new_page()
        try:
            await self._page.goto(url, wait_until='domcontentloaded', timeout=60000)
            await asyncio.sleep(4)  # SPA hydration
            title = await self._page.title()
            logger.info(f"Navigated: {title}")
            return {'success': True, 'url': self._page.url, 'title': title, 'error': ''}
        except Exception as e:
            logger.error(f"Navigation failed: {e}")
            return {'success': False, 'url': url, 'title': '', 'error': str(e)}

    async def click_autofill(self) -> FillResult:
        """Click 'Autofill with MyGreenhouse' button. Returns result."""
        page = self._page
        try:
            btns = page.locator("button")
            count = await btns.count()
            for i in range(count):
                btn = btns.nth(i)
                text = await btn.inner_text()
                if "Autofill" in text:
                    await btn.click()
                    logger.info(f"Clicked: {text}")
                    await asyncio.sleep(5)
                    # Verify something got filled
                    fn = await page.locator('input#first_name').input_value()
                    if fn:
                        logger.info(f"Autofill success — first_name: {fn}")
                        return FillResult('autofill', 'autofill', True, f'first_name={fn}')
                    else:
                        logger.warning("Autofill clicked but first_name still empty")
                        return FillResult('autofill', 'autofill', False, error='first_name empty after click')
            logger.warning("Autofill button not found")
            return FillResult('autofill', 'autofill', False, error='button not found')
        except Exception as e:
            logger.error(f"Autofill failed: {e}")
            return FillResult('autofill', 'autofill', False, error=str(e))

    async def scan_fields(self) -> List[Dict]:
        """Scan all visible form fields. Returns list of field dicts.

        Each field has: id, name, label, field_type, role, required, value,
        select_display, is_multi_select, visible
        """
        page = self._page
        fields = await page.evaluate("""() => {
            var results = [];
            document.querySelectorAll('input:not([type=hidden]), select, textarea').forEach(el => {
                if (el.offsetParent === null) return;

                // Find label by walking up DOM
                var label = '';
                var p = el;
                for (var i = 0; i < 8 && p; i++) {
                    p = p.parentElement;
                    if (p) {
                        var lbl = p.querySelector(':scope > div:first-child, :scope > label');
                        if (lbl && lbl.innerText) {
                            var t = lbl.innerText.split('\\n')[0].trim();
                            if (t.length > 1 && t.length < 200) { label = t; break; }
                        }
                    }
                }

                // Check React Select display value
                var selectDisplay = '';
                var isMulti = false;
                var container = el.closest('[class*="select"]');
                if (container) {
                    var sv = container.querySelector('[class*="single-value"]');
                    if (sv) selectDisplay = sv.innerText;
                    isMulti = container.className.includes('is-multi');
                }

                // Check required
                var required = el.required || el.hasAttribute('aria-required');
                if (!required && label.includes('*')) required = true;

                results.push({
                    id: el.id || '',
                    name: el.name || '',
                    label: label.substring(0, 120),
                    field_type: el.type || el.tagName.toLowerCase(),
                    role: el.getAttribute('role') || '',
                    required: required,
                    value: el.value ? el.value.substring(0, 80) : '',
                    select_display: selectDisplay,
                    is_multi_select: isMulti,
                    visible: true,
                });
            });
            return results;
        }""")

        # Log summary
        filled = sum(1 for f in fields if f['value'] or f['select_display'])
        empty_req = sum(1 for f in fields if f['required'] and not f['value'] and not f['select_display'] and f['field_type'] != 'file')
        logger.info(f"Scanned {len(fields)} fields: {filled} filled, {empty_req} empty required")

        # Check resume
        has_resume = await page.evaluate(
            '() => document.body.innerText.includes(".pdf") || document.body.innerText.includes(".doc")'
        )
        logger.info(f"Resume detected: {has_resume}")

        return fields

    async def upload_resume(self, path: str) -> FillResult:
        """Upload resume file if not already uploaded."""
        page = self._page
        # Check if already uploaded
        has = await page.evaluate(
            '() => document.body.innerText.includes(".pdf") || document.body.innerText.includes(".doc")'
        )
        if has:
            logger.info("Resume already uploaded")
            return FillResult('resume', 'upload_resume', True, 'already uploaded')

        if not os.path.isfile(path):
            return FillResult('resume', 'upload_resume', False, error=f'file not found: {path}')

        try:
            file_input = page.locator('input[type="file"]').first
            await file_input.set_input_files(path)
            await asyncio.sleep(2)
            fname = os.path.basename(path)
            logger.info(f"Uploaded resume: {fname}")
            return FillResult('resume', 'upload_resume', True, fname)
        except Exception as e:
            logger.error(f"Resume upload failed: {e}")
            return FillResult('resume', 'upload_resume', False, error=str(e))

    async def fill_text(self, field_id: str, value: str) -> FillResult:
        """Type a value into a text input by ID."""
        page = self._page
        try:
            loc = page.locator(f'#{field_id}') if not field_id[0].isdigit() else None
            if loc is None or not await self._safe_visible(loc):
                # Numeric ID — use JS
                exists = await page.evaluate(f"() => !!document.getElementById('{field_id}')")
                if not exists:
                    return FillResult(field_id, 'fill_text', False, error='element not found')
                await page.evaluate(f"""() => {{
                    var el = document.getElementById('{field_id}');
                    el.focus();
                    el.value = '';
                }}""")
                await page.keyboard.type(value, delay=50)
                # Trigger React change event
                await page.evaluate(f"""() => {{
                    var el = document.getElementById('{field_id}');
                    el.dispatchEvent(new Event('input', {{bubbles: true}}));
                    el.dispatchEvent(new Event('change', {{bubbles: true}}));
                }}""")
            else:
                await loc.scroll_into_view_if_needed()
                await asyncio.sleep(0.2)
                await loc.click()
                await loc.fill('')
                await loc.type(value, delay=50)

            logger.info(f"fill_text({field_id}) = '{value}' -> OK")
            return FillResult(field_id, 'fill_text', True, value)
        except Exception as e:
            logger.error(f"fill_text({field_id}) failed: {e}")
            return FillResult(field_id, 'fill_text', False, error=str(e))

    async def fill_react_select(self, field_id: str, search_text: str,
                                 match_text: Optional[str] = None) -> FillResult:
        """Fill a React Select dropdown.

        Clicks select__control parent div, focuses combobox, types search,
        clicks option matching match_text (or first option if None).

        Works for both CSS-safe IDs and numeric IDs.
        """
        page = self._page
        match_text = match_text or search_text

        try:
            # Step 1: Find the element and its select__control parent
            is_numeric = field_id[0].isdigit()

            if is_numeric:
                # Can't use CSS # selector — use JS to scroll and click
                await page.evaluate(f"""() => {{
                    var el = document.getElementById('{field_id}');
                    if (!el) return;
                    var p = el;
                    for (var i = 0; i < 10 && p; i++) {{
                        p = p.parentElement;
                        if (p && p.className && p.className.includes('select__control')) {{
                            p.scrollIntoView({{block: 'center'}});
                            p.dispatchEvent(new MouseEvent('mousedown', {{bubbles: true}}));
                            return;
                        }}
                    }}
                }}""")
            else:
                combo = page.locator(f'#{field_id}[role="combobox"], #{field_id}.select__input')
                if not await self._safe_visible(combo):
                    combo = page.locator(f'#{field_id}')
                control = combo.locator("xpath=ancestor::div[contains(@class, 'select__control')][1]")
                await control.scroll_into_view_if_needed()
                await asyncio.sleep(0.3)
                await control.click()

            await asyncio.sleep(0.8)

            # Step 2: Focus the combobox and type search text
            await page.evaluate(f"""() => {{
                var el = document.getElementById('{field_id}');
                if (el) {{ el.focus(); el.value = ''; }}
            }}""")
            await asyncio.sleep(0.2)
            await page.keyboard.type(search_text, delay=40)
            await asyncio.sleep(1.2)

            # Step 3: Read options and click match
            result = await page.evaluate(f"""() => {{
                var menus = document.querySelectorAll('[class*="select__menu"]');
                if (!menus.length) return {{error: 'no menu', options: []}};
                var last = menus[menus.length - 1];
                var opts = Array.from(last.querySelectorAll('[class*="option"]'));
                var optTexts = opts.map(o => o.innerText);

                // Try exact match first
                for (var o of opts) {{
                    if (o.innerText.includes('{match_text.replace("'", "\\'")}')) {{
                        o.click();
                        return {{selected: o.innerText, options: optTexts.slice(0, 10)}};
                    }}
                }}
                // No match — do NOT select anything, return options for Claude to decide
                return {{error: 'no matching option', options: optTexts.slice(0, 10)}};
            }}""")

            if 'error' in result:
                logger.warning(f"fill_react_select({field_id}, '{search_text}') ->{result}")
                await page.keyboard.press('Escape')
                return FillResult(field_id, 'fill_react_select', False,
                                  error=f"{result['error']} options={result.get('options', [])}")

            selected = result.get('selected', '')
            logger.info(f"fill_react_select({field_id}, '{search_text}') ->'{selected}'")
            await asyncio.sleep(0.3)
            return FillResult(field_id, 'fill_react_select', True, selected)

        except Exception as e:
            logger.error(f"fill_react_select({field_id}) failed: {e}")
            await page.keyboard.press('Escape')
            return FillResult(field_id, 'fill_react_select', False, error=str(e))

    async def screenshot(self, label: str = 'form') -> str:
        """Take a full-page screenshot. Returns file path."""
        page = self._page
        os.makedirs('_apply_screenshots', exist_ok=True)
        safe = re.sub(r'[^\w\-]', '_', label)[:30]
        ts = datetime.now().strftime('%Y%m%d_%H%M%S')
        path = f'_apply_screenshots/{safe}_{ts}.png'

        await page.evaluate('window.scrollTo(0, 0)')
        await asyncio.sleep(0.3)
        await page.screenshot(path=path, full_page=True)
        logger.info(f"Screenshot: {path}")
        return path

    async def click_submit(self) -> Dict[str, Any]:
        """Click submit button, wait, detect success or error.

        Returns: {success, url, confirmation_text, errors, screenshot}
        """
        page = self._page
        try:
            btn = page.locator('button[type="submit"], button:has-text("Submit application")')
            await btn.scroll_into_view_if_needed()
            await asyncio.sleep(0.5)
            await btn.click()
            logger.info("Submit clicked")
            await asyncio.sleep(5)

            url = page.url
            body = await page.evaluate('() => document.body.innerText.substring(0, 1000)')
            body_lower = body.lower()

            # Check success
            success = False
            confirmation = ''
            for pattern in ['thank you for applying', 'thank you for your application',
                           'application received', 'application has been submitted',
                           'successfully submitted', 'we have received your application']:
                if pattern in body_lower:
                    success = True
                    confirmation = pattern
                    break
            for u in ['/confirmation', '/thank-you', '/thank_you', '/success']:
                if u in url.lower():
                    success = True
                    confirmation = confirmation or f'url:{u}'
                    break

            # Check errors
            errors = await page.evaluate("""() => {
                var e = [];
                document.querySelectorAll('[class*="error"], [role="alert"]').forEach(el => {
                    if (el.offsetParent && el.innerText.trim()) e.push(el.innerText.trim().substring(0, 100));
                });
                return e;
            }""")

            ss = await self.screenshot('post_submit')

            result = {
                'success': success,
                'url': url,
                'confirmation_text': confirmation,
                'errors': errors,
                'screenshot': ss,
            }
            if success:
                logger.info(f"Submit SUCCESS: {confirmation}")
            else:
                logger.warning(f"Submit uncertain: errors={errors} url={url}")
            return result

        except Exception as e:
            logger.error(f"Submit failed: {e}")
            return {'success': False, 'url': '', 'confirmation_text': '', 'errors': [str(e)], 'screenshot': ''}

    async def fix_name_casing(self) -> FillResult:
        """Fix first_name ALL CAPS from MyGreenhouse autofill (e.g. JANE -> Jane)."""
        page = self._page
        try:
            fn_loc = page.locator('input#first_name')
            current = await fn_loc.input_value()
            if not current:
                return FillResult('first_name', 'fix_name', True, 'empty, skipped')
            proper = current.title()
            if current == proper:
                return FillResult('first_name', 'fix_name', True, f'already correct: {current}')
            await fn_loc.click()
            await fn_loc.fill('')
            await fn_loc.type(proper, delay=50)
            logger.info(f"fix_name: {current} -> {proper}")
            return FillResult('first_name', 'fix_name', True, f'{current} -> {proper}')
        except Exception as e:
            logger.error(f"fix_name failed: {e}")
            return FillResult('first_name', 'fix_name', False, error=str(e))

    async def check_checkboxes(self) -> List[FillResult]:
        """Find and click all visible unchecked checkboxes. Returns results per checkbox."""
        page = self._page
        results = []
        checkboxes = await page.evaluate("""() => {
            var results = [];
            document.querySelectorAll('input[type="checkbox"]').forEach(el => {
                if (el.offsetParent === null) return;
                var label = '';
                var p = el;
                for (var i = 0; i < 5 && p; i++) {
                    p = p.parentElement;
                    if (p) {
                        var lbl = p.querySelector('label, span');
                        if (lbl && lbl.innerText && lbl.innerText.length > 3) {
                            label = lbl.innerText.substring(0, 100);
                            break;
                        }
                    }
                }
                results.push({id: el.id, checked: el.checked, label: label});
            });
            return results;
        }""")

        # Only auto-check consent/privacy/CCPA checkboxes — leave others for Claude
        CONSENT_KEYWORDS = {'consent', 'privacy', 'acknowledge', 'agree', 'ccpa', 'gdpr', 'terms', 'confirm'}

        for cb in checkboxes:
            if cb['checked']:
                results.append(FillResult(cb['id'], 'checkbox', True, f"already checked: {cb['label']}"))
                continue
            label_lower = cb['label'].lower()
            is_consent = any(kw in label_lower for kw in CONSENT_KEYWORDS)
            if not is_consent:
                results.append(FillResult(cb['id'], 'checkbox', True, f"SKIPPED (not consent): {cb['label']}"))
                logger.info(f"Skipped non-consent checkbox: {cb['id']} ({cb['label'][:50]})")
                continue
            try:
                # Use Playwright click(force=True) — JS .checked=true does NOT trigger React validation
                loc = page.locator(f'[id="{cb["id"]}"]')
                await loc.scroll_into_view_if_needed()
                await asyncio.sleep(0.2)
                await loc.click(force=True)
                await asyncio.sleep(0.3)
                verified = await page.evaluate(
                    f'() => {{ var el = document.getElementById("{cb["id"]}"); return el ? el.checked : null; }}'
                )
                if verified:
                    logger.info(f"Checked: {cb['id']} ({cb['label']})")
                    results.append(FillResult(cb['id'], 'checkbox', True, cb['label']))
                else:
                    logger.warning(f"Checkbox click didn't stick: {cb['id']}")
                    results.append(FillResult(cb['id'], 'checkbox', False, error='click did not stick'))
            except Exception as e:
                logger.error(f"Checkbox {cb['id']} failed: {e}")
                results.append(FillResult(cb['id'], 'checkbox', False, error=str(e)))

        logger.info(f"Checkboxes: {len(checkboxes)} found, {sum(1 for r in results if r.success)} checked")
        return results

    async def scrape_salary(self) -> Dict[str, Any]:
        """Scrape salary/compensation info from the page text.

        Returns: {found: bool, lines: list[str], summary: str}
        """
        page = self._page
        lines = await page.evaluate(r"""() => {
            var text = document.body.innerText;
            var allLines = text.split('\n');
            var matched = [];
            for (var i = 0; i < allLines.length; i++) {
                var l = allLines[i].trim();
                if (!l) continue;
                if (l.match(/\$[\d,]+/) ||
                    l.toLowerCase().includes('salary') ||
                    l.toLowerCase().includes('compensation') ||
                    l.toLowerCase().includes('pay range') ||
                    l.toLowerCase().includes('base pay') ||
                    l.toLowerCase().includes('on-target')) {
                    matched.push(l);
                }
            }
            return matched.slice(0, 10);
        }""")

        # Extract dollar amounts for summary — filter to realistic salary range ($30K-$1M)
        summary = ''
        if lines:
            import re as _re
            all_amounts = []
            for line in lines:
                all_amounts.extend(_re.findall(r'\$[\d,]+(?:\.[\d]+)?', line))
            # Filter to salary-range amounts (30K-1M), ignore funding/revenue
            salary_amounts = []
            for amt in all_amounts:
                num = float(amt.replace('$', '').replace(',', ''))
                if 30_000 <= num <= 1_000_000:
                    salary_amounts.append(amt)
            if len(salary_amounts) >= 2:
                summary = f"{salary_amounts[0]} - {salary_amounts[1]}"
            elif salary_amounts:
                summary = salary_amounts[0]

        result = {'found': bool(lines), 'lines': lines, 'summary': summary}
        if lines:
            logger.info(f"Salary found: {summary or lines[0][:80]}")
        else:
            logger.info("No salary info found on page")
        return result

    async def list_options(self, field_id: str) -> List[str]:
        """Open a React Select dropdown, read all options, close WITHOUT selecting.

        Returns list of option texts. Use this to inspect before filling.
        """
        page = self._page
        try:
            # Try Playwright click on select__control first (works on all variants)
            is_numeric = field_id[0].isdigit()
            if is_numeric:
                await page.evaluate("""(id) => {
                    var el = document.getElementById(id);
                    if (!el) return;
                    var p = el;
                    for (var i = 0; i < 10 && p; i++) {
                        p = p.parentElement;
                        if (p && p.className && p.className.includes('select__control')) {
                            p.scrollIntoView({block: 'center'});
                            break;
                        }
                    }
                }""", field_id)
                await asyncio.sleep(0.2)
            combo = page.locator(f'[id="{field_id}"]') if is_numeric else page.locator(f'#{field_id}')
            control = combo.locator("xpath=ancestor::div[contains(@class, 'select__control')][1]")
            if await self._safe_visible(control):
                await control.scroll_into_view_if_needed()
                await asyncio.sleep(0.2)
                await control.click()
            else:
                # Fallback: JS mousedown
                await page.evaluate("""(id) => {
                    var el = document.getElementById(id);
                    if (!el) return;
                    var p = el;
                    for (var i = 0; i < 10 && p; i++) {
                        p = p.parentElement;
                        if (p && p.className && p.className.includes('select__control')) {
                            p.dispatchEvent(new MouseEvent('mousedown', {bubbles: true}));
                            return;
                        }
                    }
                }""", field_id)
            await asyncio.sleep(0.8)

            # Read options
            options = await page.evaluate("""() => {
                var menus = document.querySelectorAll('[class*="select__menu"]');
                if (!menus.length) return [];
                var last = menus[menus.length - 1];
                return Array.from(last.querySelectorAll('[class*="option"]')).map(function(o) {
                    return o.innerText;
                });
            }""")

            # Close without selecting
            await page.keyboard.press('Escape')
            await asyncio.sleep(0.3)

            logger.info(f"list_options({field_id}): {len(options)} options")
            return options
        except Exception as e:
            logger.error(f"list_options({field_id}) failed: {e}")
            await page.keyboard.press('Escape')
            return []

    async def get_field_context(self, field_id: str) -> Dict[str, str]:
        """Get the full parent text context for a field, useful for understanding ambiguous labels."""
        page = self._page
        return await page.evaluate("""(id) => {
            var el = document.getElementById(id);
            if (!el) return {error: 'not found'};
            var p = el;
            for (var i = 0; i < 10 && p; i++) {
                p = p.parentElement;
                if (p && p.innerText && p.innerText.length > 10 && p.innerText.length < 500) {
                    return {id: id, context: p.innerText.substring(0, 300), tag: el.tagName, type: el.type || ''};
                }
            }
            return {id: id, context: '', tag: el.tagName, type: el.type || ''};
        }""", field_id)

    async def post_fill_checklist(self) -> Dict[str, Any]:
        """Run the mandatory post-fill checklist: fix name, check checkboxes, scrape salary.

        Returns: {name: FillResult, checkboxes: [FillResult], salary: dict}
        """
        logger.info("=== POST-FILL CHECKLIST ===")
        name_result = await self.fix_name_casing()
        checkbox_results = await self.check_checkboxes()
        salary = await self.scrape_salary()
        logger.info("=== CHECKLIST COMPLETE ===")
        return {
            'name': name_result,
            'checkboxes': checkbox_results,
            'salary': salary,
        }

    async def disconnect(self):
        """Disconnect from Chrome CDP (does NOT close Chrome)."""
        if self._browser:
            try:
                await self._browser.close()
            except Exception:
                pass
        if self._pw:
            await self._pw.stop()

    async def _safe_visible(self, locator, timeout=1000) -> bool:
        """Check if a locator is visible without raising."""
        try:
            return await locator.is_visible(timeout=timeout)
        except Exception:
            return False
