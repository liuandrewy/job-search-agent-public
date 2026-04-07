# Austin Tech Companies Scraper Prompt

Use this prompt with Claude, GPT, or another AI assistant to discover Austin tech companies with job boards.

---

## Prompt

```
I need to build a list of Austin, Texas tech companies that have job boards on Greenhouse, Lever, or Ashby.

For each company, I need:
1. Company name
2. ATS provider (greenhouse, lever, or ashby)
3. ATS token/identifier (the subdomain used in their job board URL)
4. Careers page URL (optional)

## ATS URL Patterns

- Greenhouse: `https://boards.greenhouse.io/{token}` or `https://job-boards.greenhouse.io/{token}`
- Lever: `https://jobs.lever.co/{token}`
- Ashby: `https://jobs.ashbyhq.com/{token}`

## Sources to Check

Please search these sources for Austin tech companies:

1. **BuiltIn Austin** - https://www.builtinaustin.com/companies
2. **Austin Chamber of Commerce** tech company lists
3. **Austin Technology Council** member directory
4. **Capital Factory** portfolio companies
5. **Austin Inno** company coverage
6. **Crunchbase** - filter by Austin headquarters
7. **LinkedIn** - Austin tech companies
8. **Inc 5000** Austin companies
9. **Austin Business Journal** tech lists
10. **Y Combinator** companies based in Austin

## Target Company Types

Focus on:
- Software/SaaS companies
- Fintech
- Healthcare tech
- E-commerce/marketplaces
- AI/ML companies
- Developer tools
- Enterprise software
- Consumer tech

Company size: 50-5000 employees (most likely to have Strategy/Ops roles)

## Output Format

Return as CSV with these columns:
```csv
name,ats_provider,ats_token,careers_url
Dell Technologies,greenhouse,dell,https://jobs.dell.com
Atlassian,lever,atlassian,https://www.atlassian.com/company/careers
```

## Verification

For each company found, verify the job board URL actually works by confirming the pattern:
- Greenhouse: Check if `https://boards.greenhouse.io/{token}` returns jobs
- Lever: Check if `https://jobs.lever.co/{token}` returns jobs
- Ashby: Check if `https://jobs.ashbyhq.com/{token}` returns jobs

## Companies to Skip

- Companies with <50 employees (unlikely to have ops roles)
- Recruiting/staffing agencies
- Companies without a working ATS job board
- Companies already in this list: [paste existing companies here]

Please find at least 50 new companies.
```

---

## Usage

1. Copy the prompt above
2. Paste your existing company list in the "Companies to Skip" section
3. Run with web search enabled (Claude with web search, GPT with browsing, or Perplexity)
4. Import results into Supabase using:

```sql
INSERT INTO companies (name, ats_provider, ats_token, careers_url, is_active)
VALUES
  ('Company Name', 'greenhouse', 'token', 'https://careers.example.com', true),
  -- more rows...
ON CONFLICT (ats_provider, ats_token) DO NOTHING;
```

---

## Alternative: Direct Web Search Queries

If the AI can't search, use these Google queries manually:

```
site:boards.greenhouse.io Austin
site:jobs.lever.co Austin
site:jobs.ashbyhq.com Austin
"Austin" "careers" site:greenhouse.io
"Austin, TX" "we're hiring" site:lever.co
```

---

## Known Austin Tech Companies (Starting List)

| Company | ATS | Token |
|---------|-----|-------|
| Indeed | greenhouse | indeed |
| Procore | greenhouse | procore |
| Dialpad | greenhouse | dialpad |
| Faire | lever | faire |
| Verkada | greenhouse | verkada |
| Stytch | ashby | stytch |
| Mercury | ashby | mercury |
| Ramp | ashby | ramp |
| Webflow | greenhouse | webflow |
| Figma | greenhouse | figma |
| Notion | greenhouse | notion |
| Plaid | lever | plaid |
| Stripe | greenhouse | stripe |
| Datadog | greenhouse | datadog |
| Cloudflare | greenhouse | cloudflare |
