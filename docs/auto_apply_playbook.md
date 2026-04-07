# Auto-Apply Playbook — Operational Learnings

**Last updated:** 2026-03-26
**Total submitted:** 24 applications across 5 sessions

This document contains **operational learnings and known issues only**. For workflow, skip rules, and profile reference, see:
- **Orchestrator workflow:** `.claude/skills/auto-apply-orchestrator.md`
- **Per-form workflow:** `.claude/skills/auto-apply.md`

---

## Known Issues

Issues discovered during live sessions. Each one caused at least one mistake or wasted attempt.

1. **Phone country code** shows as "empty required" in scan but is actually filled (+1). False positive — the `intl-tel-input` React Select sets a display value but `el.value` stays empty.

2. **Cover letter field** present on ~76% of Greenhouse forms. Leaving it blank works for submission.

3. **Some companies don't send confirmation emails** (Allen Control Systems, StockX, Catena Clearing, Gatik AI, Glean). The `/confirmation` URL or inline success message is the primary success signal.

4. **Education sections** not surfaced by Greenhouse API probe. Must browser-inspect to discover school/degree dropdowns.

5. **Throwaway script accumulation** — temp scripts (`_fill_allen.py`, `_fix_sponsor2.py`) pile up in project root. Clean up after sessions.

6. **CCPA checkbox requires Playwright click** — JS `el.checked = true` does NOT trigger React form validation. Must use `page.locator('[id="..."]').click(force=True)`. IDs with `[]` brackets need attribute selector: `[id="question_123[]_456"]`.

7. **Some jobs have no ATS routing** — `_derive_ats_routing` returns empty token/ID (e.g., Block Renovation). Skip these.

8. **Greenhouse email verification** — 8 individual textboxes that auto-advance. Type full code via `pressSequentially` into the first box. Pre-filling a digit then typing the rest shifts by one position and fails.

9. **Location form question != only location.** A form asking "are you in City X or willing to relocate?" does NOT mean the role is only in that city. Many roles are multi-location. Always check the JD text.

10. **Salary scrape picks up funding amounts.** "$410 million" (investment round) is not salary. Filter extracted amounts to realistic salary range ($30K-$1M). Implemented in `scrape_salary()`.

11. **DB location != actual location.** The `jobs.location` field from the API can be misleading (e.g., Vay listed as "Austin, Texas" but form requires Las Vegas relocation). The form's location questions are the source of truth.

12. **`fill_react_select` must NEVER auto-select first option on no match.** Returns error with available options so Claude can decide. The old fallback caused a wrong answer on the Vay location question.

13. **`list_options()` needs Playwright click, not JS mousedown.** Some Greenhouse variants (e.g., Vay with `remix-css` classes) don't respond to JS `mousedown` events. Playwright `.click()` on `select__control` works universally.

14. **No autofill button on some Greenhouse forms** (e.g., Headway). These require manual fill of all basic fields. Deprioritize unless high-value.

15. **`check_checkboxes` is too aggressive.** It checks ALL visible unchecked checkboxes, including multi-select interest/department checkboxes (e.g., ICON had 15 department checkboxes all checked). Only auto-check consent/privacy/CCPA checkboxes (match keywords: consent, privacy, acknowledge, agree, CCPA, GDPR, terms).

16. **Ashby reCAPTCHA spam flag.** Ashby can flag automated submissions as spam. Fix: reload, refill, resubmit. Second attempt typically succeeds. First observed on Bespoke Labs 2026-03-25.

17. **Ashby "Autofill from resume"** — Ashby offers its own autofill (separate from MyGreenhouse). Not tested yet. Could auto-fill name/email/phone from uploaded PDF. Worth testing.

---

## False Positives in Field Scan

These fields show as "empty required" but are actually filled. Ignore them:

| Field | Why it's a false positive |
|-------|--------------------------|
| `country` (phone code) | `+1` is set via React Select display but `el.value` is empty |
| `candidate-location` | Shows "Austin, Texas, United States" in display |
| `gender`, `hispanic_ethnicity`, `race`, `veteran_status`, `disability_status` | EEO fields filled by autofill via React Select display |
| `school--N`, `degree--N` | After filling, display shows value but `el.value` stays empty |
| `question_*` with display text | Any React Select with a `single-value` span is filled |

**Rule:** A field is filled if EITHER `el.value` OR `select_display` (from `[class*="single-value"]`) is non-empty.

---

## What the API Probe Misses (Browser Required)

The Greenhouse `?questions=true` API returns form field metadata, but the rendered form can differ:

| Missed by API | Found in Browser |
|--------------|-----------------|
| Education sections (school + degree dropdowns) | 2+ entries with searchable school React Select |
| Custom EEO demographic section | Gender, race, orientation, transgender, disability, veteran |
| Field ordering and grouping | Important for dropdown click patterns |
| reCAPTCHA presence | Every Greenhouse form has it |
| MyGreenhouse autofill availability | Only visible when logged in |
| Hidden requiredInput fields | Alongside React Select school fields |
| CCPA/consent checkboxes | Required but not in API |

---

## Form Complexity Distribution (185 companies probed)

| Category | Count | % |
|----------|-------|---|
| Optional cover letter only (submittable) | ~80% | Our target |
| Required custom fields (some auto-answerable) | ~8% | Case-by-case |
| Required free-response / essay | ~5% | Skip for manual |
| 404 / removed | ~6% | Dead listings |
| No ATS routing (custom domains) | ~2% | Can't probe |
| True simple (no cover letter at all) | <1% | Unicorns |

---

## Essay Writing Style

- **No em dashes or regular dashes** in essay/free-response text. Restructure sentences to avoid dashes entirely.
- Keep tone conversational and direct. Lead with action ("I built...", "I use..."), not qualifiers.
- Use commas, periods, and "including" / "such as" instead of parenthetical dash clauses.

---

## Email via Resend (screenshots, reminders)

- Gmail MCP `create_draft` does NOT support attachments
- Use Resend API with `attachments` parameter for images: `resend.Emails.send({..., 'attachments': [{'filename': 'x.png', 'content': list(bytes)}]})`
- Base64 data URIs in HTML get stripped by email clients
