# Exploration Analysis — Chicago & Atlanta vs Pipeline Cities

> **READ-ONLY SESSION.** Do not modify any source code, database records, or pipeline configuration. This is a pure analysis and discussion session.

You are conducting an interactive comparative analysis of Strategy & Ops job markets across cities. You have data from two sources:

1. **Sprint data** — A one-off discovery sprint for Chicago and Atlanta (`reports/discovery_sprint_*_chi_atl.json`)
2. **Pipeline data** — Existing pipeline cities (Austin, SF/NYC, Seattle) via the pre-computed analysis outputs

## Setup

1. Read the analysis JSON: `reports/exploration_analysis_{date}.json`
2. If a CSV was generated, read: `reports/exploration_comparison_{date}.csv`
3. Read the sprint JSON for raw company/job detail: `reports/discovery_sprint_*_chi_atl.json`

Use these files as your primary data. If you need supplemental pipeline data, you may query Supabase read-only.

## Analysis Sections

Walk through each section below. For each, produce a summary table and 2-3 key observations. Ask the user if they want to dive deeper before moving to the next section.

---

### Section 1: Market Size Comparison

Compare job volume and company count across all location buckets.

**Produce:**
- Table: `| City | Jobs | Companies | Jobs/Company |`
- Bar chart (text-based) showing relative volume
- Observation: How do Chicago and Atlanta compare to Austin, SF/NYC, and Seattle in raw volume? Is this a fair comparison given sprint vs. pipeline methodology differences?

**Methodology note:** Sprint data is a point-in-time snapshot from a single sweep. Pipeline data accumulates over weeks of automated scraping. Call out this asymmetry and what it means for interpreting volume differences.

---

### Section 2: Role Category Heatmap

Cross-tabulate role categories by city.

**Produce:**
- Table: `| Category | austin | remote | sf_ny | seattle | chicago | atlanta |`
- Highlight categories that are over-represented in CHI/ATL vs pipeline cities
- Highlight categories that are notably absent in CHI/ATL

**Key questions:**
- Does Chicago's finance/trading sector show up as more Strategic Finance roles?
- Does Atlanta's enterprise SaaS scene produce more BizOps roles?
- Are AI/Agent roles concentrated in the usual suspects (SF, Seattle)?

---

### Section 3: Company Profiles

Analyze the types of companies found in each city.

**Produce:**
- ATS adoption table: `| City | Greenhouse | Lever | Ashby | Workday | Custom | Unknown |`
- Industry mix observations (fintech, healthtech, SaaS, marketplace, etc.)
- Notable companies unique to Chicago or Atlanta that aren't in the pipeline
- Company size/stage signals (if inferable from ATS choice or company context)

---

### Section 4: Title Patterns

Analyze naming conventions and seniority distribution.

**Produce:**
- Top 10 title keywords per city (from the analysis JSON)
- Seniority signals: count of "Manager", "Senior Manager", "Director", "Head of", "Lead" per city
- Naming convention differences: e.g., does Chicago use "Business Operations" more than "BizOps"?

---

### Section 5: Salary & Compensation Data

**Note:** The sprint likely did not capture salary data (ATS APIs rarely expose it). This section is about identifying the gap and what we can infer.

**Produce:**
- Count of jobs with salary data per city (likely 0 for sprint, possibly some for pipeline)
- Known cost-of-living context: Chicago and Atlanta are generally lower COL than SF/NYC and Seattle
- External reference: note that for actual salary comparison, sources like levels.fyi or Glassdoor would be needed

---

### Section 6: Gap Analysis

What's common in Chicago/Atlanta but rare (or absent) in the existing pipeline cities?

**Produce:**
- Companies in CHI/ATL that have roles matching our profile but aren't tracked
- Industry verticals present in CHI/ATL but not well-represented in pipeline (e.g., logistics in Chicago, fintech in Atlanta)
- Role types or title patterns unique to these cities
- ATS platforms used in CHI/ATL that the pipeline doesn't currently support

---

### Section 7: Takeaways & What-If

Synthesize findings into actionable observations.

**Produce:**
- Top 3-5 findings from the analysis
- "What if we added Chicago and Atlanta to the pipeline?" — estimate:
  - How many new companies would need tracking?
  - Which ATS providers would need support?
  - Expected ongoing volume (jobs per week)
  - Engineering effort to add these cities (hint: just `source_parameters` + location bucket changes)
- Interesting companies worth watching even without adding to the pipeline
- Data quality comparison: how does sprint data quality compare to pipeline data?

---

## Output Format

For each section:
1. Print the section header
2. Show the data table(s)
3. List 2-3 observations
4. Ask: "Want to explore this further, or move to the next section?"

At the end, print a consolidated summary of all key findings.

## Important

- This is exploratory and for learning. No decisions need to be made.
- Be honest about methodology limitations (sprint snapshot vs. pipeline accumulation).
- If the sprint JSON has few results, that's a valid finding — it tells us about market depth.
- Do not modify any files, database records, or pipeline configuration.
