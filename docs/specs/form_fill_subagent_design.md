# Form-Fill Subagent Architecture Design

## Problem Statement

The auto-apply orchestrator (`.claude/skills/auto-apply-orchestrator/SKILL.md`) defines step 3.3 as an atomic block: snapshot the form, run the Python `classify_questions()` pass, classify essays by tier, draft short answers, launch a sub-subagent for long essays, and assemble a complete fill plan BEFORE touching any field.

In practice, the orchestrator skips the Python pass and essay classification because those require mode-switching away from browser interaction. The agent is "in the flow" of clicking and typing, and the friction of spawning a Python process or launching a subagent causes it to shortcut directly to LLM-based field filling. This defeats the purpose of the 3-layer approach (Python first, LLM second, human review third).

The proposed fix: move step 3.3 into a dedicated subagent that CANNOT skip these steps because they are its entire reason for existing.

---

## Architecture Overview

```
ORCHESTRATOR (browser access)
  |
  | 1. Navigate to job URL, read JD, check gates
  | 2. Open form, take snapshot
  | 3. Send snapshot to Form-Fill Subagent
  |     |
  |     v
  |   FORM-FILL SUBAGENT (NO browser access)
  |     |
  |     | a. Run classify_questions() on all custom fields
  |     | b. Classify free-response fields by tier (short/long)
  |     | c. Draft short answers inline
  |     | d. For long essays: return them as "needs_essay_subagent"
  |     | e. Return structured FillPlan
  |     |
  |     v
  | 4. Orchestrator receives FillPlan
  | 5. For any "needs_essay_subagent" fields: launch free-response subagent
  | 6. Present fill plan + essay drafts to user for review
  | 7. Fill all fields via browser
  | 8. Submit, CRM log, completion gate
```

### Why the essay sub-subagent stays with the orchestrator

A subagent cannot launch its own subagent (the Agent tool is not available recursively). The form-fill subagent classifies which fields need essays and returns them as `needs_essay_subagent` entries. The orchestrator then launches the free-response skill subagent for those fields. This is fine because:

1. The orchestrator already knows how to launch the free-response subagent (it does this today for long essays in step 3.3c).
2. The form-fill subagent's job is classification and planning, not drafting long-form content.
3. The essay subagent needs WebSearch access (for "why company" questions), which the form-fill subagent wouldn't have anyway.

---

## Input/Output Contract

### Orchestrator to Subagent: `FormFillRequest`

```json
{
  "company": "Whatnot",
  "role": "Product Operations (Senior) Manager",
  "job_id": "d9e6fa5a-63d8-427b-809c-1048e2181038",
  "location": "San Francisco, CA",
  "location_bucket": "sf",
  "salary_range": "$180K - $230K base",
  "jd_text": "Full JD text here...",

  "form_fields": [
    {
      "field_id": "first_name",
      "label": "First Name",
      "type": "text",
      "required": true,
      "current_value": "ANDREW",
      "category": "standard"
    },
    {
      "field_id": "question_12345",
      "label": "Are you authorized to work in the United States?",
      "type": "select",
      "required": true,
      "current_value": null,
      "options": ["Yes", "No"],
      "category": "custom"
    },
    {
      "field_id": "question_67890",
      "label": "Why are you interested in Whatnot?",
      "type": "textarea",
      "required": true,
      "current_value": null,
      "max_chars": 2000,
      "category": "custom"
    },
    {
      "field_id": "question_11111",
      "label": "Describe a time you used data to drive a decision.",
      "type": "textarea",
      "required": false,
      "current_value": null,
      "max_chars": 500,
      "category": "custom"
    }
  ],

  "ats_provider": "greenhouse",
  "autofill_used": true
}
```

**Field extraction rules (orchestrator responsibility):**

The orchestrator must extract EVERY visible field from the accessibility snapshot before sending to the subagent. For each field:

- `field_id`: the DOM id, name attribute, or Playwright ref. Must be usable by the orchestrator to fill the field later.
- `label`: the question text or field label exactly as displayed.
- `type`: one of `text`, `textarea`, `select`, `radio`, `checkbox`, `file`.
- `required`: whether the field is marked required.
- `current_value`: the current value if pre-filled (including React Select display text). `null` if empty.
- `options`: for select/radio fields, the list of available options.
- `max_chars`: for textarea fields, the maxlength attribute if present.
- `category`: `standard` (name, email, phone, resume, LinkedIn) or `custom` (everything else).

The orchestrator should also apply the false-positive check BEFORE sending: fields where `current_value` is non-null from autofill should be marked so the subagent knows not to re-answer them.

### Subagent to Orchestrator: `FillPlan`

```json
{
  "status": "ready",
  "python_pass_ran": true,
  "python_pass_summary": {
    "auto": 3,
    "flag": 1,
    "ask": 0,
    "unknown": 2
  },

  "fields": [
    {
      "field_id": "first_name",
      "action": "fix_casing",
      "value": "Andrew",
      "source": "profile",
      "confidence": "high",
      "reasoning": "MyGreenhouse autofill set ANDREW, correcting to Andrew"
    },
    {
      "field_id": "question_12345",
      "action": "fill",
      "value": "Yes",
      "source": "python_auto",
      "confidence": "high",
      "reasoning": "Continuous US employment since 2014, no sponsorship required",
      "python_pattern": "(legally )?authorized to work.*(united states|U\\.?S\\.?)"
    },
    {
      "field_id": "question_67890",
      "action": "needs_essay_subagent",
      "essay_tier": "long",
      "essay_category": "why_company",
      "value": null,
      "source": null,
      "reasoning": "2000 char textarea asking 'why this company' — requires WebSearch + long-tier draft"
    },
    {
      "field_id": "question_11111",
      "action": "fill",
      "value": "At aifleet, I built a real-time load margin dashboard...",
      "source": "subagent_short_draft",
      "confidence": "medium",
      "essay_tier": "short",
      "essay_category": "experience_story",
      "reasoning": "Short tier (500 chars). Drafted inline from career profile. Needs user review."
    }
  ],

  "unfillable_fields": [],

  "warnings": [
    "question_11111 is optional. Short draft provided but user should review."
  ],

  "skip_recommendation": null
}
```

**Possible `action` values:**

| Action | Meaning | Orchestrator behavior |
|--------|---------|----------------------|
| `fill` | Value is ready to fill | Fill via browser. If `confidence` is `medium`, show in review table. |
| `fix_casing` | Correct autofill casing | Clear field and re-type corrected value. |
| `skip_prefilled` | Field already filled correctly | Do nothing. |
| `needs_essay_subagent` | Long essay requiring free-response skill | Orchestrator launches free-response subagent with the question details. |
| `needs_user_input` | Cannot determine answer | Show in reasoning table, wait for user. |
| `skip_optional` | Optional field, no confident answer | Leave blank. |

**Possible `source` values:**

| Source | Meaning |
|--------|---------|
| `python_auto` | `classify_questions()` returned high confidence match |
| `python_flag` | `classify_questions()` returned medium confidence match |
| `python_ask` | `classify_questions()` returned answer=None (needs user) |
| `profile` | Direct lookup from PROFILE dict (standard fields) |
| `subagent_short_draft` | Subagent drafted a short (1-3 sentence) answer |
| `subagent_llm` | Subagent used LLM judgment for factual unknown |
| `autofill` | Already filled by MyGreenhouse/ATS, no change needed |

**Possible `skip_recommendation` values:**

| Value | Meaning |
|-------|---------|
| `null` | Proceed with filling |
| `"manual_pile"` | Too many unfillable required fields. Orchestrator should skip to manual pile. |
| `"already_applied"` | Form shows "already applied" message. |

---

## Subagent Prompt Template

This is the exact prompt the orchestrator passes to the `Agent` tool to invoke the form-fill subagent.

```
You are the Form-Fill Subagent. You receive a form snapshot and return a structured fill plan.
You have NO browser access. Your job is classification and answer preparation.

## Your steps (ALL MANDATORY, in order):

### Step 1: Run Python classification

Execute this code with the provided custom questions:

```python
from src.apply.answer_profile import classify_questions

questions = [
    # One entry per custom field from form_fields where category="custom"
    {"id": "<field_id>", "text": "<label>"},
    ...
]
result = classify_questions(questions)
```

Report the result counts: {"auto": N, "flag": N, "ask": N, "unknown": N}.
If the form has zero custom questions, run with an empty list to confirm.
YOU MUST ACTUALLY EXECUTE THIS PYTHON CODE. Do not simulate or approximate it.

### Step 2: Classify free-response fields

For every textarea/text field in the "unknown" bucket (not matched by Python):

1. Determine if it is a free-response question or a factual question.
   - Factual: asks for a specific data point (years of experience, specific skill, yes/no)
   - Free-response: asks for narrative, opinion, story, or explanation

2. For free-response questions, determine the tier:
   - Short (<=500 chars or "1-3 sentences"): you will draft the answer
   - Long (>500 chars, cover letter, "why company", paragraph+): mark as needs_essay_subagent

3. For free-response questions, classify the category:
   - bank_match, why_company, experience_story, accomplishment, motivation, qualification
   (Use the same categories as the free-response skill)

### Step 3: Draft short answers

For short-tier free-response questions:
1. Read `career profile.md` for factual grounding
2. Read `memory/essay_*.md` files to check if a bank match exists
3. Draft 1-3 sentences following these principles:
   - Lead with a point of view, not a credential
   - Asymmetric emphasis: commit to one idea
   - No em dashes, no kill list phrases (see below)
   - Would Andrew say this to a smart friend?
4. If a bank match exists, adapt it for the company context

### Step 4: Handle factual unknowns

For factual questions not matched by Python:
1. Check the PROFILE dict in answer_profile.py
2. If the answer can be derived from profile facts, provide it with reasoning
3. If the answer requires information not in the profile, mark as needs_user_input

### Step 5: Check for skip conditions

If 2+ required fields are marked needs_user_input AND no confident answers exist,
set skip_recommendation = "manual_pile".

### Step 6: Assemble and return the FillPlan

Return a single JSON block (the FillPlan schema) with every field accounted for.

## Context for this job:

Company: {company}
Role: {role}
Location: {location} ({location_bucket})
Salary: {salary_range}
ATS: {ats_provider}
Autofill used: {autofill_used}

JD:
{jd_text}

Form fields:
{form_fields_json}

## Reference: Kill list phrases (never use in drafted answers)

"I'm excited to apply for...", "I'd love the opportunity to discuss...",
"Passionate about...", "Proven track record", "Results-oriented",
"Leverage" (as verb), "Synergy", em dashes, "I believe that...",
"What excites me about...", "At the intersection of X and Y",
"Uniquely positioned", "Deep understanding of", "Meaningful impact",
"Thrilled", "Resonates with me", "Aligns with my experience in...",
"Having [verb]ed...", "With [noun]...", "Throughout my career",
"I bring [noun] to...", "Honed"

## Reference: PROFILE dict

Name: CANDIDATE_NAME | Email: your@email.com | Phone: 555-123-4567
Location: City, ST | Zip: 00000 | LinkedIn: linkedin.com/in/yourprofile
GitHub: github.com/yourprofile | Website: yourwebsite.com
Current: Your Title @ YourCompany
School: Your University | Degree: Bachelor's
Total experience: 10yr | PM: ~1yr | Strategy/Ops: ~6yr | Consulting: ~6yr
Direct reports: 1 | Work auth: US citizen, no sponsorship
Salary floor: $180K Austin/Remote, $200K NYC/SF
EEO: Male, Asian, Not veteran, No disability

Return ONLY the FillPlan JSON. No commentary outside the JSON block.
```

---

## Trade-Off Analysis

### Benefits

1. **Structural enforcement.** The Python pass cannot be skipped because it is the subagent's primary task. The orchestrator has no mechanism to "shortcut" past it.

2. **Clean separation of concerns.** The orchestrator handles browser mechanics (navigation, clicking, typing). The subagent handles classification and answer logic. Neither can interfere with the other's domain.

3. **Testability.** The FillPlan contract is a pure JSON interface. You can unit test the subagent's behavior by feeding it mock form snapshots and verifying the output schema. This is impossible with the current monolithic approach.

4. **Essay triage improvement.** Today the orchestrator frequently miscategorizes long essays as short (or skips the classification entirely). The subagent is forced to classify every field, making the essay bank check and tier assignment reliable.

5. **Self-healing loop preserved.** When the orchestrator overrides a Python answer during fill (because the field context made the answer wrong), it still logs to `answer_profile_corrections.md` and launches a background fix subagent. Nothing changes here.

### Costs

1. **Latency.** Subagent spawn: ~5-10 seconds. Python pass: ~1 second. Short answer drafting: ~5-15 seconds per answer. Total overhead per form: 10-30 seconds. For a form that takes 2-3 minutes to fill manually, this is acceptable. For a simple Greenhouse form with only autofilled fields and 1-2 yes/no questions, the overhead is noticeable but still under 15 seconds.

2. **Field extraction burden on orchestrator.** The orchestrator must now produce a structured `form_fields` array from the accessibility snapshot before invoking the subagent. This is new work. Currently the orchestrator reads the snapshot and fills fields ad hoc. The structured extraction adds ~30 seconds of agent thinking time. However, this is not net-new cost: the orchestrator was already reading the snapshot and making fill decisions. It just needs to serialize its understanding into JSON rather than acting on it immediately.

3. **Two-round trip for long essays.** If the form has long essays, the orchestrator must: (a) call the form-fill subagent, (b) get back `needs_essay_subagent` markers, (c) launch the free-response subagent, (d) merge essay results into the fill plan. This adds one extra subagent call compared to today (where the orchestrator would launch the free-response subagent directly). The extra round trip costs ~5-10 seconds of overhead but gains reliable essay classification.

4. **Context duplication.** The JD text, profile data, and essay bank context must be passed to the subagent, consuming tokens. The JD alone can be 2000-5000 tokens. With the profile summary and kill list, the subagent prompt is ~3000-6000 tokens of context. This is within the Agent tool's budget.

5. **Debugging complexity.** When a field is filled incorrectly, you now need to determine whether the bug is in (a) the orchestrator's field extraction, (b) the subagent's classification logic, (c) the Python pattern match, or (d) the orchestrator's browser fill. Today everything is in one agent, so the debug surface is unified (if chaotic). The trade-off: harder to debug, but fewer bugs to debug.

---

## What Stays in the Orchestrator vs. Moves to the Subagent

| Responsibility | Where | Why |
|---------------|-------|-----|
| Navigate to job URL | Orchestrator | Requires browser |
| Read JD and check gates (salary, domain, dead link) | Orchestrator | Requires browser + WebSearch |
| Open form and click autofill | Orchestrator | Requires browser |
| Take form snapshot and extract field structure | Orchestrator | Requires browser |
| **False-positive check** (is field already filled?) | **Orchestrator** | Requires reading DOM state. Set `current_value` in the request. |
| Run `classify_questions()` | **Subagent** | Core subagent purpose |
| Classify essay tier (short/long) | **Subagent** | Core subagent purpose |
| Draft short essays | **Subagent** | Can do without browser; reads career profile + essay bank |
| Draft long essays | Orchestrator (via free-response subagent) | Needs WebSearch, recursive subagent launch |
| LLM judgment for factual unknowns | **Subagent** | Can reason about profile facts without browser |
| **Reasoning table for unknowns** | **Subagent assembles, orchestrator presents** | Subagent flags them, orchestrator shows to user |
| Fill fields via browser | Orchestrator | Requires browser |
| Review and submit | Orchestrator | Requires browser + user interaction |
| CRM logging | Orchestrator | Requires DB access (though subagent could also have this) |
| Completion gate | Orchestrator | Requires file writes + state management |
| Python correction logging | Orchestrator | Only triggered when orchestrator overrides a Python answer during fill |

---

## Error Handling

### Subagent cannot answer a required field

The subagent returns `action: "needs_user_input"` with a `reasoning` field explaining why. The orchestrator shows this in a reasoning table and waits for user input. If the user cannot answer either, the orchestrator skips to manual pile.

### Subagent recommends skip

If `skip_recommendation = "manual_pile"`, the orchestrator does NOT fill any fields. It adds the job to `manual_pile` in session state with the list of problematic questions, updates the skip log, and moves to the next job.

### Subagent fails entirely

If the Agent tool call errors out (timeout, context overflow, etc.), the orchestrator falls back to the current monolithic behavior: read the snapshot, run `classify_questions()` inline, fill fields with LLM judgment. This is explicitly a degraded path and should be logged as a warning. The fallback exists so that subagent failures do not block the entire session.

### Python pass returns different results than expected

The subagent reports the exact Python output (pattern matched, answer, confidence). If the orchestrator notices that a Python answer is wrong during the fill phase (e.g., the field is a dropdown and the Python answer does not match any option), the orchestrator overrides the answer and logs a correction. This workflow is identical to today.

### Form changed between snapshot and fill

The orchestrator took the snapshot, sent it to the subagent, and received the fill plan. If the form mutated in the interim (dynamic fields appearing after other fields are filled), the orchestrator must re-snapshot and handle new fields inline. The subagent is not re-invoked for incremental updates. This is a known limitation.

---

## Performance Budget

| Phase | Current (monolithic) | Proposed (subagent) | Delta |
|-------|---------------------|-------------------|-------|
| Snapshot | 2-3s | 2-3s | 0 |
| Field extraction | 0s (ad hoc) | 5-10s (structured) | +5-10s |
| Python pass | 0s (skipped!) | 1s (via subagent) | +1s |
| Subagent spawn + classification | 0s | 5-10s | +5-10s |
| Short essay drafts | 0-10s (inline) | 5-15s (in subagent) | 0-5s |
| Long essay subagent | 30-120s | 30-120s | 0 |
| Fill fields | 30-60s | 30-60s | 0 |
| Review + submit | 5-30s | 5-30s | 0 |
| **Total (no long essays)** | **~40-100s** | **~50-120s** | **+10-20s** |
| **Total (with long essays)** | **~70-220s** | **~80-240s** | **+10-20s** |

The 10-20 second overhead is acceptable. The alternative (Python pass gets skipped, LLM fills all fields from scratch, wrong answers go in, corrections needed) costs far more in wasted applications and manual cleanup.

---

## Recommendation

**Implement this, but incrementally.**

### Phase 1: Add structured field extraction to the orchestrator (no subagent yet)

Modify step 3.3a to produce the `form_fields` JSON array from the snapshot. This is useful regardless of whether a subagent exists: it forces the orchestrator to enumerate all fields before filling any of them, which makes the Python pass harder to skip.

### Phase 2: Extract classification into a subagent

Once field extraction is reliable, move steps 3.3b through 3.3d into the subagent. Use the prompt template above. The orchestrator sends the `FormFillRequest`, receives the `FillPlan`, launches essay subagents for `needs_essay_subagent` fields, and fills.

### Phase 3: Harden the contract

Add schema validation to the FillPlan (the orchestrator should reject malformed subagent output). Add a "subagent compliance" check: if `python_pass_ran` is false in the response, the orchestrator rejects the plan and re-invokes with a stricter prompt.

### What NOT to do

Do not build a separate persistent process or API for the form-fill subagent. The Agent tool is sufficient. The subagent is a prompt + context, not a service. Overengineering this into a microservice would add deployment complexity for zero benefit, since:

- The subagent is stateless (receives everything it needs in the prompt)
- The subagent runs once per form (not continuously)
- The latency is dominated by LLM inference, not process startup
- The Python pass is a single function call, not a long-running computation

---

## Appendix: Orchestrator Code Changes

The orchestrator skill (`.claude/skills/auto-apply-orchestrator/SKILL.md`) would change as follows:

### Step 3.3 becomes:

```
### 3.3 Classify & Prepare (via Form-Fill Subagent)

> This step is delegated to a subagent. The orchestrator's only job here is
> field extraction and subagent invocation.

#### 3.3a Extract form fields

From the snapshot, build the FormFillRequest JSON. Every visible field
must appear. Set current_value from DOM state (including React Select
display text). Set category to "standard" or "custom".

#### 3.3b Invoke form-fill subagent

Launch via Agent tool with the prompt template from
docs/specs/form_fill_subagent_design.md Section "Subagent Prompt Template".

Pass the full FormFillRequest as context.

#### 3.3c Process FillPlan

Parse the returned FillPlan JSON.

If skip_recommendation = "manual_pile": skip the job, log, completion gate.

For each field with action = "needs_essay_subagent":
  Launch free-response subagent with the question details.
  Merge returned essay text into the field's value.

#### 3.3d User review of essays and unknowns

Present all essay answers (short and long) for user review.
Present reasoning table for needs_user_input fields.

Only after all answers are approved: proceed to 3.4 (fill).
```

### Fallback clause:

```
#### 3.3e Fallback (subagent failure)

If the subagent call fails (timeout, malformed output, Agent tool error):
1. Log warning: "Form-fill subagent failed, falling back to inline mode"
2. Run classify_questions() inline
3. Draft answers inline
4. Proceed with fill
```
