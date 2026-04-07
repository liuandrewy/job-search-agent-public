# CUSTOMIZE: Replace the PROFILE dict and ANSWER_PATTERNS reasoning strings
# below with your own career details, education, and work history.

"""Structured answer profile for auto-apply form questions.

Maps question patterns to answers with reasoning. Python can match against these
to auto-fill known answers and flag unknowns for Claude/user review.

Usage:
    from src.apply.answer_profile import match_answer
    answer = match_answer("Are you legally authorized to work in the United States?")
    # Returns: {"answer": "Yes", "confidence": "high", "reasoning": "..."}
"""

import re
from typing import Optional, Dict

# --- Profile facts (from resume + user confirmations) ---
PROFILE = {
    "name": "YOUR_NAME",
    "preferred_name": "YOUR_PREFERRED_NAME",
    "email": "your@email.com",
    "phone": "5551234567",
    "phone_intl": "+15551234567",
    "linkedin": "https://www.linkedin.com/in/yourprofile",
    "github": "https://github.com/yourprofile",
    "website": "www.yourwebsite.com",
    "location": "Austin, TX",
    "state": "Texas",
    "state_abbrev": "TX",
    "current_company": "CurrentCompany",
    "current_title": "Your Current Title",
    "school": "Your University",
    "degree": "Bachelor's Degree",
    "desired_salary": "$200K",
    "years_experience_total": "8",  # Update with your total years
    "years_pm": "0",  # Update if you have PM experience
    "years_strategy_ops": "5",  # Update with your strategy/ops years
    "years_consulting": "3",  # Update with your consulting years
    "years_engineering": "0",  # Update if you have engineering experience
    "people_managed": "6",  # Update with number of direct reports
    "us_work_auth": True,
    "requires_sponsorship": False,
    "us_citizen_or_pr": True,  # Update based on your status
    "has_hardware_experience": False,
    "has_nonprofit_experience": False,
    "is_veteran": False,
    "has_disability": False,
    "previous_convictions": False,
    "how_heard": "I built a custom AI agent that scrapes roles and scores fit semantically. I review every application before it goes out.",
    "how_heard_dropdown_fallback": "Other",
    "referred_by_employee": "N/A",
    "business_interests_conflicts": "NA",
    "has_vehicle_license": True,
    "gender": "Male",
    "race": "Asian",
    "hispanic_latino": False,
    "veteran": False,
    "disability": False,
}


# --- Question pattern matching ---
# Each entry: (compiled regex, answer, confidence, reasoning)
# confidence: "high" = auto-fill, "medium" = fill but flag, "low" = ask user
ANSWER_PATTERNS = [
    # Work authorization
    (re.compile(r'(legally )?authorized to work.*(united states|U\.?S\.?)', re.I),
     "Yes", "high", "Authorized to work in US, no sponsorship required"),

    (re.compile(r'(require|need).*(sponsor|visa|immigration|H-1B)', re.I),
     "No", "high", "User confirmed: does not require sponsorship"),

    (re.compile(r'will you.*(require|need).*(sponsor|visa)', re.I),
     "No", "high", "User confirmed: does not require sponsorship"),

    # What kind/type of sponsorship (conditional on sponsorship=No → N/A)
    (re.compile(r'(what|which).*(kind|type).*(sponsorship|visa)|if yes.*(kind|type).*(sponsorship|visa)', re.I),
     "N/A (No Sponsorship Required)", "high", "Does not require sponsorship — select N/A"),

    # Work eligibility (broader than "authorized")
    (re.compile(r'eligible to work.*(U\.?S\.?|united states)', re.I),
     "Yes", "high", "US citizen, eligible to work"),

    # US citizen / ITAR
    (re.compile(r'U\.?S\.? citizen|green card|permanent resident|protected individual', re.I),
     "Yes", "high", "US citizen confirmed"),

    # Confirm email
    (re.compile(r'confirm.*(email|e-mail)', re.I),
     PROFILE["email"], "high", "User email confirmed"),

    # Preferred name (but NOT "preferred last name" — that's handled separately)
    (re.compile(r'(?!.*last)preferred.*name|nickname', re.I),
     PROFILE["name"].split()[0], "high", "User preferred name"),

    # Geographic location for compensation
    (re.compile(r'(geographic|geo).*(location|area|region)|where.*(located|based|live).*compensation', re.I),
     PROFILE["location"], "high", "User lives in Austin, TX"),

    # Location
    (re.compile(r'(where|what).*(currently|presently).*(located|based|reside)', re.I),
     PROFILE["location"], "high", "User lives in Austin, TX"),

    # Where are you located/based (without "currently/presently")
    (re.compile(r'where are you (located|based|physically based)', re.I),
     PROFILE["location"], "high", "User lives in Austin, TX"),

    # "Where are you physically based" variant
    (re.compile(r'where.*physically\s+based', re.I),
     PROFILE["location"], "high", "User lives in Austin, TX"),

    # City and state together (must precede state-only pattern)
    (re.compile(r'(city and state|city.*state|city.*province)', re.I),
     PROFILE["location"], "high", "User lives in Austin, TX"),

    (re.compile(r'(which )?state.*(reside|live|located)', re.I),
     PROFILE["state"], "high", "User lives in Austin, TX"),

    (re.compile(r'(local to|based in|willing to relocate).*(austin)', re.I),
     "Yes", "high", "User lives in Austin"),

    # Local to other cities — willing to relocate for SF/NY roles
    (re.compile(r'(local to|based in).*(nyc|new york|san francisco|bay area)', re.I),
     "No", "medium", "User is in Austin but applies to SF/NY roles — answer honestly"),

    # Willing to relocate (general)
    (re.compile(r'(willing|open) to (relocate|move)', re.I),
     "Yes", "medium", "User open to relocation for right role"),

    # Full legal name
    (re.compile(r'full legal name', re.I),
     PROFILE["name"], "high", "User's full legal name"),

    # Employer restrictions / non-compete / conflict of interest (must precede employer-name pattern)
    (re.compile(r'(employer|company).*(restriction|non.?compete|conflict|prevent|prohibit)|restriction.*(work|employ|ability)', re.I),
     "No", "high", "No restrictions from current or prior employers"),

    # Current / most recent company / employer
    (re.compile(r'(current|most recent|previous) (company|employer|organization)|employer name|list your.*(employer|company)', re.I),
     PROFILE["current_company"], "high", "Current employer"),

    # Direct reports (must precede current title pattern — "current position" would match title regex)
    (re.compile(r'(how many|number of)\s*(direct reports?|people|employees)\s*(do you|you)\s*.*(manage|supervise|lead|oversee|have)', re.I),
     "6", "medium", "6 direct reports in most recent role"),

    # Direct reports — simpler phrasing ("manage direct reports" / "have direct reports")
    (re.compile(r'direct reports?.*(current|manage|supervise)|manage.*(direct reports?)', re.I),
     "6", "medium", "6 direct reports in most recent role"),

    # Current / previous title
    (re.compile(r'(current|most recent|previous) (title|role|position|job title)|what is your.*(title|role)', re.I),
     PROFILE["current_title"], "high", "Current title"),

    # Completed education level (Bachelor's)
    (re.compile(r'completed.*(bachelor|degree|education level)', re.I),
     "Yes", "high", "Bachelor's degree completed"),

    # Authorized to work in location/country you reside
    (re.compile(r'authorized to work.*(location|country|region).*(reside|live|currently)', re.I),
     "Yes", "high", "US citizen, authorized to work in Texas"),

    # "If you selected other" / conditional follow-up
    (re.compile(r'if you selected (other|yes|no)|if (yes|no).*(above|previous)|please (include|provide) more details', re.I),
     "N/A", "high", "Not applicable — no other selection"),

    # Your location (city, state)
    (re.compile(r'your (location|city)|location.*city.*state', re.I),
     PROFILE["location"], "high", "User lives in Austin, TX"),

    # Google Scholar / academic profiles
    (re.compile(r'google scholar|arxiv|research.*profile|academic.*profile|publications', re.I),
     "N/A", "high", "No academic profile — industry background"),

    # Worked with us / at this company before
    (re.compile(r'worked (with|at|for) (us|this company|our company|here)|applied (to|with|at|for) (us|this|our)|previously worked.*(us|this company|our company|here)', re.I),
     "No", "high", "No prior affiliation"),

    # State to work from
    (re.compile(r'(which |what |from what )state.*(work|plan to work)', re.I),
     PROFILE["state"], "high", "User works from Austin, TX"),

    # LinkedIn URL / profile (standalone — simple "LinkedIn" or "LinkedIn URL" fields)
    (re.compile(r'^(?!.*(portfolio|website|other)).*\blinkedin\b', re.I),
     PROFILE["linkedin"], "high", "LinkedIn profile URL"),

    # Portfolio / website (standalone — no LinkedIn in question)
    (re.compile(r'^(?!.*linkedin).*(portfolio|personal website|website.*url|website.*portfolio|\bwebsite\b)', re.I),
     PROFILE["website"], "high", "Personal website / portfolio"),

    # LinkedIn / portfolio / website (combined field — LinkedIn mentioned)
    (re.compile(r'linkedin.*(portfolio|website|other|profile)|portfolio.*(linkedin|website)|(website|url).*(linkedin|profile)', re.I),
     PROFILE["linkedin"], "high", "LinkedIn profile"),

    # Engaged through contractor / staffing agency
    (re.compile(r'engaged.*(through|via|by).*(hws|contractor|staffing|agency|third.party)', re.I),
     "No", "high", "Never contracted through staffing for this company"),

    # Safe/inclusive environment consent
    (re.compile(r'(safe|inclusive).*(environment|workplace).*(consent|acknowledge|agree|candidate)', re.I),
     "Yes", "high", "Standard workplace consent"),

    # How did you hear (allow words between "you" and "hear")
    (re.compile(r'how did you.*?(hear|find|learn)', re.I),
     PROFILE["how_heard"], "high", "Default answer for how-did-you-hear questions"),

    # Salary (either order: "salary expectations" or "desired salary")
    (re.compile(r'(salary|compensation|pay).*(expectation|requirement|desired|range)|(desired|expected|target).*(salary|compensation|pay)', re.I),
     PROFILE["desired_salary"], "high", "User minimum desired salary"),

    # Current salary
    (re.compile(r'current salary|present salary', re.I),
     PROFILE["desired_salary"], "high", "User salary expectation"),

    # Years of experience
    (re.compile(r'(total|overall).*(years|yrs).*(experience|relevant)', re.I),
     PROFILE["years_experience_total"], "high", "Total years confirmed"),

    # Referral
    (re.compile(r'refer(red|ral).*(employee|current)', re.I),
     "N/A", "high", "Not referred"),

    # Previous employee
    (re.compile(r'(previously|ever).*(employed|worked|applied)', re.I),
     "No", "medium", "Default no — but check company name"),

    # Vehicle / driver's license
    (re.compile(r'(vehicle|driver|driving|license|insur)', re.I),
     "Yes", "high", "User has valid license"),

    # Business interests / conflicts
    (re.compile(r'(business interest|revenue.generating|conflict)', re.I),
     "NA", "high", "User default"),

    # Age
    (re.compile(r'(18|twenty.?one|21).*(years|age|older)', re.I),
     "Yes", "high", "User is over 18"),

    # Government official
    (re.compile(r'government official', re.I),
     "No", "high", "No government affiliation"),

    # Family at company
    (re.compile(r'(family|relative).*(currently|employed|working)', re.I),
     "No", "high", "No family connections"),

    # Non-compete / restrictive covenant
    (re.compile(r'(restrictive covenant|non.?compete|non.?solicitation|non.?disclosure agreement)', re.I),
     "No", "high", "Not subject to any restrictive covenant or non-compete"),

    # Restrictive agreement — broader phrasing (e.g. "Do you have an agreement...restrict")
    (re.compile(r'agreement.*(restrict|limit|prevent).*(ability|employment|work|offer|accept)', re.I),
     "No", "high", "No restrictive employment agreements"),

    # Nonimmigrant visa
    (re.compile(r'nonimmigrant visa|F-1|H-1B visa|OPT|CPT|currently on.*visa', re.I),
     "No", "high", "US citizen — not on any visa"),

    # Unrestricted authorization to work
    (re.compile(r'unlimited.*(unrestricted|authorization)|unrestricted.*(authorization|right)', re.I),
     "Yes", "high", "US citizen, unrestricted work authorization"),

    # Utility / demand response / energy industry
    (re.compile(r'(deregulated|regulated).*(utility|energy)|demand response|grid operator|ISO|RTO', re.I),
     "No", "high", "No energy/utility industry experience"),

    # Criminal / export control
    (re.compile(r'(indicted|convicted|criminal|violation|ineligible|debarred)', re.I),
     "No", "high", "Clean record"),

    # Mailing address / street address — SKIP (PII, too invasive for application)
    (re.compile(r'mailing address|street address|home address|shipping address|permanent address', re.I),
     None, "low", "SKIP — too invasive for initial application, requires user's home address"),

    # Non-profit experience
    (re.compile(r'non.?profit experience', re.I),
     "No", "high", "No nonprofit roles on resume"),

    # People management
    (re.compile(r'(people|direct report|manage).*(experience|years)', re.I),
     None, "medium", "Limited people management experience — check exact question for years threshold"),

    # Client facing
    (re.compile(r'client.?facing', re.I),
     "Yes", "high", "Consulting background = client-facing experience"),

    # Travel
    (re.compile(r'(comfortable|willing).*(travel|traveling)', re.I),
     "Yes", "medium", "Likely yes but check frequency requirements"),

    # Hybrid / in-office / on-site schedule (willing to work on-site N days, Monday-Friday, etc.)
    (re.compile(r'(willing|open|able|comfortable).*(work|come).*(on.?site|in.?office|in.?person|hybrid)', re.I),
     "Yes", "medium", "Open to on-site/hybrid for right role — confirm city before answering"),

    # On-site days per week (how many days, 3 days, 5 days, Monday-Friday)
    (re.compile(r'(on.?site|in.?office|hybrid).*(days|monday|tuesday|requirement)', re.I),
     "Yes", "medium", "Open to on-site — confirm specific schedule before answering"),

    # Consent to follow-up communications
    (re.compile(r'consent.*(follow.up|communication|contact|text|sms|call)', re.I),
     "Yes", "high", "Standard communication consent"),

    # Privacy / terms acknowledgment
    (re.compile(r'(acknowledge|agree|confirm).*(privacy|terms|accurate|complete|notice)', re.I),
     "Yes", "high", "Standard consent"),

    # Aligned with salary range
    (re.compile(r'aligned with.*(hiring range|posted range|salary range)', re.I),
     "Yes", "medium", "Check actual range against salary floor first"),

    # PM experience thresholds
    (re.compile(r'(\d+)\+?\s*years?.*(product manage|PM)', re.I),
     None, "low", "Limited PM experience — check exact threshold"),

    # Engineering experience thresholds
    (re.compile(r'(\d+)\+?\s*years?.*(engineer)', re.I),
     None, "low", "No engineering roles — check exact question"),

    # Strategy / ops experience thresholds
    (re.compile(r'(\d+)\+?\s*years?.*(strateg|operations|bizops)', re.I),
     None, "medium", "~5 years strategy/ops — check threshold against your actual experience"),

    # Healthcare / EHR / clinical experience
    (re.compile(r'(EHR|electronic health record|clinical|hospital|health system|redox|healthcare data|HIPAA|HL7|FHIR)', re.I),
     "No", "high", "No healthcare/clinical/EHR experience"),

    # Hardware experience
    (re.compile(r'hardware', re.I),
     "No", "high", "No physical product / hardware experience"),

    # Marketplace / ecommerce
    (re.compile(r'marketplace|e.?commerce', re.I),
     None, "medium", "Limited marketplace experience — check exact question"),

    # Eastern time / timezone — CST is 1hr behind EST, close enough
    (re.compile(r'eastern (time|standard|hours)', re.I),
     "Yes", "medium", "Austin is Central (1hr behind EST) — generally compatible"),

    # Standalone work authorization (no country specified)
    (re.compile(r'^work authorization\b', re.I),
     "Yes", "high", "US citizen, authorized to work"),

    # Live in the United States
    (re.compile(r'(live|reside|located).*(united states|U\.?S\.?)|currently live in the', re.I),
     "Yes", "high", "US citizen, lives in Austin TX"),

    # Legally entitled to work in US/Canada
    (re.compile(r'legally entitled to work.*(canada|US|united states)', re.I),
     "Yes", "high", "US citizen"),

    # SMS / text message consent
    (re.compile(r'(sms|text|mobile).*(consent|agree|opt)', re.I),
     "Yes", "high", "Standard SMS consent"),

    # Timezone
    (re.compile(r'(time ?zone|timezone).*(located|currently|operate)', re.I),
     "Central Time (US)", "medium", "User is in Austin TX = Central"),

    # Currently employed by client/partner/competitor of [company]
    (re.compile(r'currently employed.*(client|partner|competitor|vendor|supplier)', re.I),
     "No", "high", "Not employed by a client, partner, or competitor"),

    # Currently employed by/at [specific company] (not a general employment status question)
    (re.compile(r'(currently|presently) (employed|work(ing|ed)?).*(by|at|for) ', re.I),
     "No", "high", "Not currently employed at the company being applied to"),

    # Previously worked at [company]
    (re.compile(r'(previously|ever|formerly) (worked|employed).*(at|for|with) ', re.I),
     "No", "high", "No prior employment at the company"),

    # Currently employed (standalone — general employment status)
    (re.compile(r'currently employed|presently employed', re.I),
     "Yes", "high", "Currently employed"),

    # Start date / availability
    (re.compile(r'(start date|earliest.*start|available to start|when.*start|when.*begin)', re.I),
     "In 2-3 weeks", "high", "Update with your actual availability date"),

    # Notice period
    (re.compile(r'notice period|how much notice', re.I),
     "2-3 weeks", "high", "Standard notice period"),

    # Perform essential functions (ADA)
    (re.compile(r'perform.*(essential|all).*(function|duties|requirement)', re.I),
     "Yes", "high", "Can perform essential functions"),

    # Open to relocating (generic)
    (re.compile(r'open to (relocat|moving|working).*(near|from|to)', re.I),
     "Yes", "medium", "Open to relocation for right role"),

    # GDPR consent
    (re.compile(r'GDPR|data protection', re.I),
     "Yes", "high", "Standard GDPR consent"),

    # Certify information is accurate
    (re.compile(r'certify.*(information|above|accurate|true)', re.I),
     "Yes", "high", "Standard certification"),

    # Country of residence
    (re.compile(r'country.*(reside|live|located|citizenship)|citizenship.*country', re.I),
     "United States", "high", "US citizen in Austin TX"),

    # Built/scaled teams
    (re.compile(r'(built|scaled|grown).*(team|org)', re.I),
     "Yes", "high", "Built and scaled teams at prior companies"),

    # Startup / fast-paced environment
    (re.compile(r'(startup|fast.?paced|high.?growth).*(environment|experience|company)', re.I),
     "Yes", "high", "Prior startup experience"),

    # Years of experience in analytics/strategy/consulting/FP&A (must precede generic data/analytics pattern)
    (re.compile(r'(how many|years).*(experience|background).*(analytics|strategy|consulting|FP&A|related field)|'
                r'(how many|years).*(analytics|strategy|consulting|FP&A).*(experience|background)', re.I),
     PROFILE["years_experience_total"], "high", "Total years across consulting + strategy/ops experience"),

    # Data / analytics experience
    (re.compile(r'(data|analytics).*(experience|background|comfort|proficien)', re.I),
     "Yes", "high", "Data/analytics experience from consulting and ops roles"),

    # Fluent in English
    (re.compile(r'fluent.*(english)\b(?!.*spanish)(?!.*french)(?!.*german)', re.I),
     "Yes", "high", "Native English speaker"),

    # Security clearance — eligibility (must come before holding pattern)
    (re.compile(r'(eligible|able|can).*(obtain|get|receive|maintain).*security clearance', re.I),
     "Yes", "high", "US citizen — eligible to obtain security clearance"),

    # Security clearance — currently holding
    (re.compile(r'security clearance', re.I),
     "No", "high", "No active security clearance"),

    # Agentic AI product / feature shipped
    (re.compile(r'(descri|tell).*(agentic|AI|agent).*(product|feature|ship)', re.I),
     "Built an autonomous job search agent that discovers roles across multiple ATS platforms "
     "(Greenhouse, Lever, Ashby), uses Claude to triage and score fit against a candidate profile, "
     "orchestrates a 3-stage evaluation pipeline (title triage, JD requirement extraction + grading, "
     "blind judge review), and auto-applies to matching roles via browser automation — handling form "
     "detection, field classification, and adaptive form filling with human-in-the-loop review before "
     "submission.",
     "medium", "Describes this job search bot project — customize with your own AI project experience"),

    # Years of AI product experience
    (re.compile(r'(how many|years).*(AI|artificial|machine learning).*(product|experience|ship)', re.I),
     "<1", "medium", "Update with your actual AI product experience"),

    # --- Patterns added from 2026-03-25 auto-apply session ---

    # Preferred first name
    (re.compile(r'preferred first name|preferred name.*first', re.I),
     PROFILE["name"].split()[0], "high", "Preferred name = legal name"),

    # Preferred last name — must match before generic "preferred name"
    (re.compile(r'preferred last name|preferred name.*last', re.I),
     PROFILE["name"].split()[-1], "high", "Preferred name = legal name"),

    # Most recent employer
    (re.compile(r'(most recent|current)\s*(employer|company)|employer name', re.I),
     PROFILE["current_company"], "high", "Current employer"),

    # Most recent job title
    (re.compile(r'(most recent|current)\s*(job title|title|role|position)', re.I),
     PROFILE["current_title"], "high", "Current title"),

    # Timezone
    (re.compile(r'time\s*zone|timezone', re.I),
     "Central Time", "high", "Austin TX = Central Time"),

    # Based in USA / confirm USA
    (re.compile(r'(based|located|reside).*(USA|United States|U\.?S\.?)|confirm.*based.*(USA|U\.?S\.?)', re.I),
     "Yes", "high", "Based in Austin, TX"),

    # Salary range comfort / alignment (generic "are you comfortable with this range")
    (re.compile(r'(comfortable|comfortable moving forward|feel comfortable).*(range|opportunity|compensation)', re.I),
     "Yes", "medium", "Check actual range against your salary floor first"),

    # Non-compete / non-solicitation / confidentiality agreements
    (re.compile(r'(non.?compete|non.?solicitation|confidentiality agreement).*(impact|affect|impede)', re.I),
     "No", "high", "Not subject to any restrictive agreements"),

    # Growth stage startup experience
    (re.compile(r'(growth.?stage|series [A-C]|high.?growth).*(startup|company|experience)', re.I),
     "Yes", "high", "Prior growth-stage startup experience"),

    # Privacy notice / data processing confirmation
    (re.compile(r'(confirm|read|acknowledge).*(privacy|data processing|privacy notice)', re.I),
     "Yes", "high", "Standard privacy consent"),

    # Information accuracy / truthfulness confirmation
    (re.compile(r'(confirm|certify).*(information|application).*(true|correct|accurate)', re.I),
     "Yes", "high", "Standard accuracy confirmation"),

    # AI use policy acknowledgment
    (re.compile(r'(AI|artificial intelligence).*(use|policy|guideline|tool).*(interview|hiring|process)', re.I),
     "Yes", "medium", "Acknowledge AI policy — review specific terms before confirming"),

    # TurboCheck / background check / candidate verification
    (re.compile(r'(turbocheck|candidate verification|background check).*(acknowledge|consent)', re.I),
     "Yes", "high", "Standard verification consent"),

    # Willing/able to come into office / commit to HQ / onsite N days/week
    (re.compile(r'(willing|able|comfortable|commit).*(come into|commute|work in|work from|report to).*(office|on.?site|hq|headquarters)', re.I),
     "Yes", "high", "Open to relocation — will commit to onsite"),

    # "commit to [city] HQ" / "able to be in [city] office" pattern
    (re.compile(r'(able|willing|commit|open).*(to our|to the|to .{1,20})?\s*(hq|headquarters|office)', re.I),
     "Yes", "high", "Open to relocation — will commit to onsite"),

    # Privacy notice / data privacy (standalone dropdown label, no verb)
    (re.compile(r'(data )?privacy (notice|policy|statement)|applicant.*(data|privacy).*(notice|policy)', re.I),
     "Acknowledge", "high", "Standard privacy notice acknowledgment dropdown"),

    # Background check consent
    (re.compile(r'(background|criminal).*(check|screen|investigation).*(consent|agree|authorize|willing)', re.I),
     "Yes", "high", "Standard background check consent"),

    # Background check consent — reversed word order
    (re.compile(r'(consent|agree|authorize).*(background|criminal).*(check|screen|investigation)', re.I),
     "Yes", "high", "Standard background check consent"),

    # Located in X and/or willing to relocate (combined relocation + location check)
    (re.compile(r'located in.*and.*(willing|open) to (relocat|mov)', re.I),
     "Yes", "medium", "Not currently there but willing to relocate — flag for review"),

    # Open to working in [timezone] hours
    (re.compile(r'(open|willing|able).*(work|operat).*(eastern|pacific|central|EST|PST|CST|GMT).*(time|hour|zone)', re.I),
     "Yes", "medium", "Austin is CST — check if timezone is compatible"),

    # Open to relocating here / relocating to [city] (generic "relocating here/there")
    (re.compile(r'(open|willing) to (relocat|mov).*(here|there|this|that)', re.I),
     "Yes", "medium", "Open to relocation for right role — confirm city"),

    # --- Patterns added from 2026-03-25 auto-apply session (batch 2) ---

    # Dashboard tools (Looker, Tableau, Power BI, etc.)
    (re.compile(r'(dashboard|reporting).*(tool|using|experience|built).*(looker|tableau|power\s?bi|data\s?studio|metabase)|'
                r'(looker|tableau|power\s?bi).*(dashboard|reporting|experience|built)', re.I),
     "Yes", "high", "Built dashboards at prior roles"),

    # Current location (simple "what is your current location" phrasing)
    (re.compile(r'(what is your|what\'?s your) current location', re.I),
     PROFILE["location"], "high", "Lives in Austin TX"),

    # GitHub profile
    (re.compile(r'github', re.I),
     PROFILE["github"], "high", "User GitHub profile"),

    # --- Basic contact/identity fields (Ashby forms, no MyGreenhouse autofill) ---
    # These are placed AFTER all work-related patterns so they don't shadow
    # more specific questions like "preferred name", "company name", "confirm email", etc.

    # Full name / Your name / Name (standalone label)
    # Negative lookbehind avoids "company name", "preferred name", etc.
    (re.compile(r'(?<!\bcompany )(?<!\bpreferred )(?<!\blegal )\b(full name|your name)\b|^name$', re.I),
     PROFILE["name"], "high", "User full name"),

    # First name (standalone)
    (re.compile(r'^first name$|^your first name$|(?<!\bpreferred )\bfirst name\b(?!.*last)', re.I),
     PROFILE["name"].split()[0], "high", "User first name"),

    # Last name (standalone)
    (re.compile(r'^last name$|^your last name$|\blast name\b(?!.*first)', re.I),
     PROFILE["name"].split()[-1], "high", "User last name"),

    # Email / Email address (standalone — not "confirm email" which is matched earlier)
    (re.compile(r'^(?!.*confirm).*\b(email address|your email|e-?mail)\b', re.I),
     PROFILE["email"], "high", "User email address"),

    # Phone number / Phone / Mobile / Contact number
    # Use +1 international format to avoid country-code misdetection (e.g. 512 → Peru +51)
    (re.compile(r'\b(phone number|phone|mobile|cell|contact number|telephone)\b', re.I),
     PROFILE["phone_intl"], "high", "User phone number (+1 format)"),

    # Location (standalone label — common on Ashby forms)
    (re.compile(r'^location$|^your location$|^current location$', re.I),
     PROFILE["location"], "high", "User location"),

    # --- EEO / Demographic patterns (answers never change) ---
    # Ordering matters: more specific patterns must precede broader ones.

    # Voluntary self-identification of disability (federal form CC-305) — MUST precede generic disability
    (re.compile(r'voluntary self.identification of disability|form CC.?305', re.I),
     "I do not want to answer", "high", "Federal CC-305 form — declining is standard practice"),

    # Transgender status — MUST precede gender identity (both match "gender identity")
    (re.compile(r'transgender|trans identity|gender identity.*differ.*birth', re.I),
     "No", "high", "User confirmed: not transgender"),

    # Gender identity
    (re.compile(r'gender identity|what is your gender|(?<!\S)gender(?!\S)', re.I),
     PROFILE["gender"], "high", "User confirmed: Male"),

    # Race/Ethnicity
    (re.compile(r'race|ethnicity|racial|ethnic', re.I),
     PROFILE["race"], "high", "User confirmed: Asian"),

    # Hispanic/Latino
    (re.compile(r'hispanic|latino|latina|latinx', re.I),
     "No", "high", "User confirmed: not Hispanic/Latino"),

    # Sexual orientation
    (re.compile(r'sexual orientation', re.I),
     "I don't wish to answer", "high", "Decline to self-identify"),

    # Disability (general — yes/no questions; CC-305 voluntary form matched above)
    (re.compile(r'disability|disabled|chronic condition|impairment', re.I),
     "No", "high", "User confirmed: no disability"),

    # Veteran status — full phrasing
    (re.compile(r'protected veteran|veteran status|veteran classification', re.I),
     "I am not a protected veteran", "high", "User confirmed: not a veteran"),

    # Veteran — simple yes/no
    (re.compile(r'veteran|military|armed forces|active duty', re.I),
     "No", "high", "User confirmed: not a veteran"),
]


def parse_snapshot_fields(snapshot_text: str) -> list:
    """Extract form fields from a Playwright MCP snapshot.

    Parses textbox, combobox, radio, and button (Yes/No toggle) fields.
    Returns list of {ref, label, field_type, value} dicts.
    """
    fields = []
    lines = snapshot_text.split('\n')

    for line in lines:
        stripped = line.strip()

        # textbox "Label" [ref=eXXX]: optional_value
        m = re.search(
            r'textbox\s+"([^"]+)"\s+\[ref=([^\]]+)\]'
            r'(?:\s*\[cursor=pointer\])?'
            r'(?:\s*:\s*(.+))?',
            stripped,
        )
        if m:
            label, ref, val = m.group(1), m.group(2), (m.group(3) or '').strip()
            # Skip placeholder lines and already-filled fields
            if val and not val.startswith('/placeholder'):
                existing = val.strip('"')
            else:
                existing = ''
            fields.append({
                'ref': ref, 'label': label, 'field_type': 'textbox',
                'value': existing,
            })
            continue

        # combobox "Label" [ref=eXXX]
        m = re.search(
            r'combobox\s+"([^"]+)"\s+\[ref=([^\]]+)\]',
            stripped,
        )
        if m:
            label, ref = m.group(1), m.group(2)
            fields.append({
                'ref': ref, 'label': label, 'field_type': 'combobox',
                'value': '',
            })
            continue

        # button "Yes" / button "No"  (Ashby toggle buttons)
        m = re.search(
            r'button\s+"(Yes|No)"\s+\[ref=([^\]]+)\]',
            stripped,
        )
        if m:
            btn_text, ref = m.group(1), m.group(2)
            fields.append({
                'ref': ref, 'label': btn_text, 'field_type': 'button_toggle',
                'value': '',
                '_btn_text': btn_text,
            })
            continue

        # radio "Option text" [ref=eXXX]
        m = re.search(
            r'radio\s+"([^"]+)"\s+\[ref=([^\]]+)\]',
            stripped,
        )
        if m:
            label, ref = m.group(1), m.group(2)
            fields.append({
                'ref': ref, 'label': label, 'field_type': 'radio',
                'value': '',
            })
            continue

    return fields


def _group_toggle_buttons(fields: list) -> list:
    """Group consecutive Yes/No button toggles into question fields.

    In Ashby forms, toggle questions appear as:
        generic: "Question text?"
          button "Yes" [ref=e1]
          button "No"  [ref=e2]

    We can't get the parent question from the snapshot reliably, but we pair
    Yes/No buttons so the caller knows they belong together.
    """
    grouped = []
    i = 0
    while i < len(fields):
        f = fields[i]
        if (f['field_type'] == 'button_toggle'
                and f.get('_btn_text') == 'Yes'
                and i + 1 < len(fields)
                and fields[i + 1]['field_type'] == 'button_toggle'
                and fields[i + 1].get('_btn_text') == 'No'):
            grouped.append({
                'yes_ref': f['ref'],
                'no_ref': fields[i + 1]['ref'],
                'field_type': 'yes_no_toggle',
                'label': '',  # caller must set from parent generic text
            })
            i += 2
        else:
            grouped.append(f)
            i += 1
    return grouped


def build_fill_plan(snapshot_text: str, question_labels: list = None) -> Dict:
    """Parse a snapshot and build a fill plan using classify_questions.

    Args:
        snapshot_text: Raw Playwright MCP snapshot text
        question_labels: Optional list of {"ref": str, "text": str} for
            custom questions whose labels can't be parsed from the snapshot
            (e.g. parent generic text for Yes/No toggles).
            If provided, these REPLACE any auto-parsed fields with matching refs.

    Returns:
        {
            "fill": [{"ref", "value", "field_type", "confidence", "reasoning"}],
            "flag": [{"ref", "label", "value", "field_type", "reasoning"}],
            "skip": [{"ref", "label", "reason"}],
            "unknown": [{"ref", "label", "field_type"}],
        }

    The caller (Claude) executes "fill" directly, reviews "flag", and handles "unknown".
    """
    raw_fields = parse_snapshot_fields(snapshot_text)

    # Build question list for classify_questions
    # Use question_labels overrides if provided, otherwise use parsed labels
    override_map = {}
    if question_labels:
        for ql in question_labels:
            override_map[ql['ref']] = ql['text']

    # Group Yes/No toggle pairs — only keep the "Yes" button ref,
    # drop the "No" button (caller clicks Yes ref or No ref based on answer)
    yes_no_pairs = {}  # yes_ref -> no_ref
    i = 0
    while i < len(raw_fields):
        f = raw_fields[i]
        if (f['field_type'] == 'button_toggle'
                and f.get('_btn_text') == 'Yes'
                and i + 1 < len(raw_fields)
                and raw_fields[i + 1]['field_type'] == 'button_toggle'
                and raw_fields[i + 1].get('_btn_text') == 'No'):
            yes_no_pairs[f['ref']] = raw_fields[i + 1]['ref']
            i += 2
        else:
            i += 1

    # Set of "No" refs to skip (they're paired with a "Yes")
    no_refs = set(yes_no_pairs.values())

    questions = []
    for f in raw_fields:
        ref = f['ref']
        # Skip "No" buttons that are paired with a "Yes"
        if ref in no_refs:
            continue
        label = override_map.get(ref, f['label'])
        # Strip trailing asterisk from required field labels
        label = re.sub(r'\s*\*\s*$', '', label)
        # Skip fields that are already filled
        if f.get('value') and f['field_type'] == 'textbox':
            continue
        # Skip file upload buttons, Submit buttons, etc.
        if f['field_type'] == 'button_toggle' and f.get('_btn_text') not in ('Yes', 'No'):
            continue
        # Store the no_ref for Yes/No pairs so caller knows which to click
        extra = {}
        if ref in yes_no_pairs:
            extra['_no_ref'] = yes_no_pairs[ref]
        questions.append({'id': ref, 'text': label, '_field': {**f, **extra}})

    classified = classify_questions([{'id': q['id'], 'text': q['text']} for q in questions])

    plan = {'fill': [], 'flag': [], 'skip': [], 'unknown': []}

    # Map classified results back to fields
    q_map = {q['id']: q for q in questions}

    for item in classified['auto']:
        f = q_map[item['id']]['_field']
        entry = {
            'ref': item['id'],
            'value': item['match']['answer'],
            'field_type': f['field_type'],
            'label': item['text'],
            'confidence': 'high',
            'reasoning': item['match']['reasoning'],
        }
        if f.get('_no_ref'):
            entry['no_ref'] = f['_no_ref']
        plan['fill'].append(entry)

    for item in classified['flag']:
        f = q_map[item['id']]['_field']
        entry = {
            'ref': item['id'],
            'value': item['match']['answer'],
            'field_type': f['field_type'],
            'label': item['text'],
            'confidence': 'medium',
            'reasoning': item['match']['reasoning'],
        }
        if f.get('_no_ref'):
            entry['no_ref'] = f['_no_ref']
        plan['flag'].append(entry)

    for item in classified['ask']:
        f = q_map[item['id']]['_field']
        plan['skip'].append({
            'ref': item['id'],
            'label': item['text'],
            'field_type': f['field_type'],
            'reason': item['match']['reasoning'] if item.get('match') else 'No match',
        })

    for item in classified['unknown']:
        f = q_map[item['id']]['_field']
        plan['unknown'].append({
            'ref': item['id'],
            'label': item['text'],
            'field_type': f['field_type'],
        })

    return plan


def match_answer(question_text: str) -> Optional[Dict]:
    """Match a question against known patterns.

    Returns: {answer, confidence, reasoning, pattern} or None if no match.
    """
    for pattern, answer, confidence, reasoning in ANSWER_PATTERNS:
        if pattern.search(question_text):
            return {
                "answer": answer,
                "confidence": confidence,
                "reasoning": reasoning,
                "pattern": pattern.pattern,
            }
    return None


def classify_questions(questions: list) -> Dict[str, list]:
    """Classify a list of questions into auto-fill, flag, and ask-user buckets.

    Args:
        questions: list of {"id": str, "text": str} dicts

    Returns:
        {"auto": [...], "flag": [...], "ask": [...], "unknown": [...]}
    """
    result = {"auto": [], "flag": [], "ask": [], "unknown": []}

    for q in questions:
        match = match_answer(q["text"])
        if match is None:
            result["unknown"].append({**q, "match": None})
        elif match["answer"] is None:
            result["ask"].append({**q, "match": match})
        elif match["confidence"] == "high":
            result["auto"].append({**q, "match": match})
        elif match["confidence"] == "medium":
            result["flag"].append({**q, "match": match})
        else:
            result["ask"].append({**q, "match": match})

    return result


# ---------------------------------------------------------------------------
# Salary strategy: JD-aware salary answer
# ---------------------------------------------------------------------------

def salary_answer(jd_salary_top: Optional[int] = None) -> str:
    """Return the salary answer to use for a form field.

    Strategy:
    - If JD posts a range → always use top of posted range.
    - If no JD salary info → use $200K (profile target).

    Args:
        jd_salary_top: Highest salary value extracted from JD text, or None.

    Returns:
        Salary string like "$230,000" or "$200,000".
    """
    if jd_salary_top is not None:
        return f"${jd_salary_top:,}"
    return f"${200_000:,}"
