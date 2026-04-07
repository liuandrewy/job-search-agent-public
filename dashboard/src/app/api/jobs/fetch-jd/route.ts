import { createClient } from '@supabase/supabase-js'
import { NextRequest, NextResponse } from 'next/server'
import { groundedSearch } from '@/lib/gemini-grounded'

function getSupabase() {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL
  const key = process.env.SUPABASE_SERVICE_KEY || process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY
  if (!url || !key) throw new Error('Supabase credentials not configured')
  return createClient(url, key)
}

// ---------------------------------------------------------------------------
// Salary parsing (mirrors Python parse_salary_text)
// ---------------------------------------------------------------------------
function parseSalary(text: string): { min: number | null; max: number | null; salaryText: string | null } {
  if (!text) return { min: null, max: null, salaryText: null }

  // Match patterns like "$100,000 - $150,000", "$100k-$150k", "$100K - $150K"
  const rangeMatch = text.match(/\$\s*([\d,.]+)\s*[kK]?\s*[-–—to]+\s*\$?\s*([\d,.]+)\s*[kK]?/i)
  if (rangeMatch) {
    let low = parseFloat(rangeMatch[1].replace(/,/g, ''))
    let high = parseFloat(rangeMatch[2].replace(/,/g, ''))
    // If values look like "100" or "150", they're likely in thousands
    if (low < 1000 || /[kK]/.test(rangeMatch[0])) low *= 1000
    if (high < 1000 || /[kK]/.test(rangeMatch[0])) high *= 1000
    const salaryText = `$${Math.round(low / 1000)}k - $${Math.round(high / 1000)}k`
    return { min: Math.round(low), max: Math.round(high), salaryText }
  }

  // Single value: "$120,000" or "$120k"
  const singleMatch = text.match(/\$\s*([\d,.]+)\s*[kK]?/)
  if (singleMatch) {
    let val = parseFloat(singleMatch[1].replace(/,/g, ''))
    if (val < 1000 || /[kK]/.test(singleMatch[0])) val *= 1000
    const salaryText = `$${Math.round(val / 1000)}k`
    return { min: Math.round(val), max: Math.round(val), salaryText }
  }

  return { min: null, max: null, salaryText: null }
}

// ---------------------------------------------------------------------------
// ATS-specific enrichers (copied from /api/enrich — kept minimal)
// ---------------------------------------------------------------------------
async function fetchGreenhouseJd(url: string, externalId?: string): Promise<string | null> {
  const token = url.match(/greenhouse\.io\/([^/]+)/)?.[1]
  const jobId = externalId || url.match(/jobs\/([^/?]+)/)?.[1]
  if (!token || !jobId) return null
  const res = await fetch(`https://boards-api.greenhouse.io/v1/boards/${token}/jobs/${jobId}`, {
    headers: { Accept: 'application/json' },
    signal: AbortSignal.timeout(10000),
  })
  if (!res.ok) return null
  const data = await res.json()
  return data.content || null
}

async function fetchLeverJd(url: string, externalId?: string): Promise<string | null> {
  const token = url.match(/lever\.co\/([^/]+)/)?.[1]
  const cleanUrl = url.split('?')[0]
  const jobId = externalId || cleanUrl.split('/').pop()
  if (!token || !jobId) return null
  const res = await fetch(`https://api.lever.co/v0/postings/${token}/${jobId}`, {
    headers: { Accept: 'application/json' },
    signal: AbortSignal.timeout(10000),
  })
  if (!res.ok) return null
  const data = await res.json()
  return data.descriptionPlain || data.description || null
}

async function fetchAshbyJd(url: string): Promise<string | null> {
  const token = url.match(/ashbyhq\.com\/([^/]+)/)?.[1]
  const jobId = url.replace(/\/$/, '').split('/').pop()
  if (!token || !jobId) return null
  try {
    const res = await fetch('https://jobs.ashbyhq.com/api/non-user-graphql', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        operationName: 'ApiJobBoardWithTeams',
        variables: { organizationHostedJobsPageName: token },
        query: `query ApiJobBoardWithTeams($organizationHostedJobsPageName: String!) {
          jobBoard: jobBoardWithTeams(organizationHostedJobsPageName: $organizationHostedJobsPageName) {
            jobs { id descriptionHtml }
          }
        }`,
      }),
      signal: AbortSignal.timeout(15000),
    })
    if (!res.ok) return null
    const data = await res.json()
    const jobs = data?.data?.jobBoard?.jobs || []
    const match = jobs.find((j: { id: string }) => j.id === jobId)
    return match?.descriptionHtml || null
  } catch { return null }
}

async function fetchWorkdayJd(url: string, externalId?: string): Promise<string | null> {
  const tenantMatch = url.match(/https?:\/\/([^.]+)\.wd(\d+)\.myworkdayjobs\.com\/([^/]+)\//)
  if (!tenantMatch) return null
  const [, company, wdNum, site] = tenantMatch
  const pathMatch = url.match(/\/job\/(.+?)(?:\?|$)/)
  if (!pathMatch) return null
  const externalPath = externalId ? `/job/${externalId}` : `/job/${pathMatch[1]}`
  const detailUrl = `https://${company}.wd${wdNum}.myworkdayjobs.com/wday/cxs/${company}/${site}${externalPath}`
  const res = await fetch(detailUrl, {
    headers: { Accept: 'application/json' },
    signal: AbortSignal.timeout(10000),
  })
  if (!res.ok) return null
  const data = await res.json()
  return data?.jobPostingInfo?.jobDescription || null
}

async function fetchSmartRecruitersJd(url: string): Promise<string | null> {
  const match = url.match(/smartrecruiters\.com\/([^/]+)\/([^/?]+)/)
  if (!match) return null
  const [, token, jobId] = match
  const res = await fetch(`https://api.smartrecruiters.com/v1/companies/${token}/postings/${jobId}`, {
    headers: { Accept: 'application/json' },
    signal: AbortSignal.timeout(10000),
  })
  if (!res.ok) return null
  const data = await res.json()
  const sections = data?.jobAd?.sections || {}
  const parts: string[] = []
  for (const key of ['jobDescription', 'qualifications', 'additionalInformation']) {
    if (sections[key]?.text) parts.push(sections[key].text)
  }
  return parts.length > 0 ? parts.join('\n\n') : null
}

// ---------------------------------------------------------------------------
// Route by URL pattern to the right ATS fetcher
// ---------------------------------------------------------------------------
async function fetchJdFromAts(url: string, externalId?: string): Promise<string | null> {
  if (url.includes('greenhouse.io')) return fetchGreenhouseJd(url, externalId)
  if (url.includes('lever.co')) return fetchLeverJd(url, externalId)
  if (url.includes('ashbyhq.com')) return fetchAshbyJd(url)
  if (url.includes('myworkdayjobs.com')) return fetchWorkdayJd(url, externalId)
  if (url.includes('smartrecruiters.com')) return fetchSmartRecruitersJd(url)
  return null
}

// ---------------------------------------------------------------------------
// Gemini fallback: grounded search to extract JD + salary
// ---------------------------------------------------------------------------
async function fetchJdFromGemini(url: string, title: string, company: string): Promise<{ description: string | null; salaryText: string | null }> {
  const prompt = `Visit this job posting URL and extract the FULL job description text and salary/compensation information.

URL: ${url}
Job: ${title} at ${company}

Return the response in this exact format:
---DESCRIPTION---
[Full job description text here, preserving formatting]
---SALARY---
[Salary range if found, e.g. "$120,000 - $180,000" or "Not listed"]
---END---`

  const response = await groundedSearch(prompt)

  let description: string | null = null
  let salaryText: string | null = null

  const descMatch = response.match(/---DESCRIPTION---\s*([\s\S]*?)\s*---SALARY---/)
  if (descMatch?.[1]?.trim()) {
    description = descMatch[1].trim()
  }

  const salaryMatch = response.match(/---SALARY---\s*([\s\S]*?)\s*---END---/)
  if (salaryMatch?.[1]?.trim() && !salaryMatch[1].toLowerCase().includes('not listed')) {
    salaryText = salaryMatch[1].trim()
  }

  return { description, salaryText }
}

// ---------------------------------------------------------------------------
// POST: Fetch JD for a single job
// ---------------------------------------------------------------------------
export async function POST(request: NextRequest) {
  try {
    const { jobId } = await request.json()
    if (!jobId) {
      return NextResponse.json({ error: 'jobId is required' }, { status: 400 })
    }

    const db = getSupabase()

    // 1. Get job from DB
    const { data: job, error: fetchError } = await db
      .from('jobs')
      .select('id, canonical_url, source, external_id, title, company_name')
      .eq('id', jobId)
      .single()

    if (fetchError || !job) {
      return NextResponse.json({ error: 'Job not found' }, { status: 404 })
    }

    if (!job.canonical_url) {
      return NextResponse.json({ error: 'Job has no URL' }, { status: 400 })
    }

    // 2. Try ATS enrichment first
    let description: string | null = null
    let salaryText: string | null = null
    let source = 'ats'

    try {
      description = await fetchJdFromAts(job.canonical_url, job.external_id)
    } catch (e) {
      console.error('ATS fetch failed:', e)
    }

    // 3. Fallback to Gemini grounded search
    if (!description) {
      try {
        source = 'gemini'
        const geminiResult = await fetchJdFromGemini(
          job.canonical_url,
          job.title || '',
          job.company_name || ''
        )
        description = geminiResult.description
        salaryText = geminiResult.salaryText
      } catch (e) {
        console.error('Gemini fetch failed:', e)
      }
    }

    if (!description) {
      return NextResponse.json({
        error: 'Could not fetch job description from ATS or Gemini',
      }, { status: 422 })
    }

    // 4. Parse salary from description if not already found
    if (!salaryText) {
      const parsed = parseSalary(description)
      if (parsed.salaryText) {
        salaryText = parsed.salaryText
      }
    }

    // 5. Build update payload
    const updates: Record<string, unknown> = {
      description_full: description,
      enriched_at: new Date().toISOString(),
      enrichment_failure_reason: null,
    }

    if (salaryText) {
      const parsed = parseSalary(salaryText)
      if (parsed.min) updates.salary_min = parsed.min
      if (parsed.max) updates.salary_max = parsed.max
      if (parsed.salaryText) updates.salary_text = parsed.salaryText
    }

    // 6. Update DB
    const { error: updateError } = await db
      .from('jobs')
      .update(updates)
      .eq('id', jobId)

    if (updateError) {
      return NextResponse.json({ error: updateError.message }, { status: 500 })
    }

    return NextResponse.json({
      source,
      description_full: description,
      salary_text: updates.salary_text || null,
      salary_min: updates.salary_min || null,
      salary_max: updates.salary_max || null,
    })
  } catch (error: unknown) {
    const message = error instanceof Error ? error.message : 'Unknown error'
    console.error('fetch-jd error:', message)
    return NextResponse.json({ error: message }, { status: 500 })
  }
}
