<!-- CUSTOMIZE: This log shows how corrections work. Replace the example company names with your own as you encounter them. -->

# answer_profile.py Corrections Log

Tracks every case where the LLM review pass caught an incorrect or missing answer from the Python `answer_profile.py` pattern matching. Each entry becomes a regression test case.

---

## Correction #1 — Competitor/Client Employment False Positive
- **Date:** 2026-03-25
- **Company:** ExampleCo
- **Question:** "Are you currently employed by a client, partner, or competitor of ExampleCo?"
- **Python answer:** Yes (matched "currently employed" pattern)
- **Correct answer:** No (current employer is not a client/partner/competitor)
- **Root cause:** Generic "currently employed" pattern was too broad -- matched any question containing those words, even when followed by "by a client/partner/competitor"
- **Fix:** Added specific patterns for competitor/client/partner employment and "employed by/at [company]" BEFORE the generic pattern. Subagent landed fix + 10 test cases passing.
- **Status:** FIXED

## Correction #2 — Security Clearance Eligibility vs Holding
- **Date:** 2026-03-25
- **Company:** DefenseTech
- **Question:** "Do you presently hold an active U.S. security clearance, or are you eligible to obtain and maintain a U.S. security clearance?"
- **Python answer:** None (matched "security clearance" = "None", meaning no active clearance)
- **Correct answer:** "Yes, I am eligible for a U.S. security Clearance" (US citizen = eligible even without holding one)
- **Root cause:** Pattern only handles "do you have a security clearance" (answer: None), not "are you eligible for one" (answer: Yes). The question asks about eligibility OR holding -- two different things.
- **Fix needed:** Split into two patterns: (1) "hold/have active security clearance" = "No" or "None", (2) "eligible for/obtain security clearance" = "Yes". The eligibility pattern should match first.
- **Status:** PENDING

## Correction #3 — Protected Individual (Export Controls)
- **Date:** 2026-03-25
- **Company:** DefenseTech
- **Question:** "Are you any of the following protected individual(s) as defined in the Immigration and Naturalization Act, 8 U.S.C. 1324b(a)(3)?"
- **Python answer:** Yes (matched "protected individual" via US citizen pattern)
- **Correct answer:** "A United States citizen or national" (specific option, not just Yes/No)
- **Root cause:** Not really a bug -- Python gave directionally correct answer (Yes), but the actual dropdown had specific options (citizen, green card, refugee, asylee, none). Pattern matching can't know dropdown option text in advance.
- **Note:** This is a limitation of the pattern approach for multi-option questions where the options aren't Yes/No. The LLM pass is the right place to handle these.
- **Status:** BY DESIGN (LLM handles)
