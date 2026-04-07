import { supabase } from '@/lib/supabase'
import { parseSalaryText } from '@/lib/indeed-scraper'
import { filterAndClassifyJobs } from '@/lib/job-filters'
import { NextRequest, NextResponse } from 'next/server'

export const maxDuration = 300

/* eslint-disable @typescript-eslint/no-explicit-any */

const CORS_HEADERS = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Methods': 'POST, OPTIONS',
  'Access-Control-Allow-Headers': 'Content-Type',
}

export async function OPTIONS() {
  return new Response(null, { status: 204, headers: CORS_HEADERS })
}

async function updateProgress(progress: Record<string, any>) {
  await supabase.from('source_parameters').upsert(
    {
      source: 'indeed',
      parameter_key: 'run_progress',
      parameter_value: progress,
    },
    { onConflict: 'source,parameter_key' }
  )
}

interface IngestedJob {
  jk: string
  title: string
  company: string
  location: string
  salary: string | null
  snippet: string
  description?: string
}

export async function POST(request: NextRequest) {
  try {
    const body = await request.json()
    const { jobs: incomingJobs, pages } = body as { jobs: IngestedJob[]; pages: number }

    if (!incomingJobs || !Array.isArray(incomingJobs) || incomingJobs.length === 0) {
      return NextResponse.json(
        { error: 'No jobs provided' },
        { status: 400, headers: CORS_HEADERS }
      )
    }

    const startedAt = new Date().toISOString()

    // Filter jobs using two-pass title filter
    const jobsWithLocation = incomingJobs.map((j) => ({
      ...j,
      location: j.location || '',
    }))
    const { passed: filteredJobs, stats: filterStats } = filterAndClassifyJobs(jobsWithLocation)

    // Phase 1: Upsert
    await updateProgress({
      status: 'upserting',
      started_at: startedAt,
      pages_fetched: pages || 0,
      jobs_found: incomingJobs.length,
      filtered_out: filterStats.filtered_out,
      jobs_after_filter: filteredJobs.length,
      new_jobs: 0,
      existing_jobs: 0,
      scored: 0,
      scoring_total: 0,
      errors: [],
    })

    // Pre-fetch existing canonical_urls
    const urls = filteredJobs
      .filter((j) => j.jk)
      .map((j) => `https://www.indeed.com/viewjob?jk=${j.jk}`)

    const existingUrls = new Set<string>()
    for (let i = 0; i < urls.length; i += 100) {
      const batch = urls.slice(i, i + 100)
      const { data } = await supabase
        .from('jobs')
        .select('canonical_url')
        .in('canonical_url', batch)

      if (data) {
        for (const row of data) existingUrls.add(row.canonical_url)
      }
    }

    let newJobs = 0
    let existingJobs = 0
    const newJobUrls: string[] = []
    const upsertErrors: string[] = []

    for (const job of filteredJobs) {
      if (!job.jk || !job.title) continue

      const canonicalUrl = `https://www.indeed.com/viewjob?jk=${job.jk}`
      const isNew = !existingUrls.has(canonicalUrl)

      // Parse salary
      const salaryData = job.salary ? parseSalaryText(job.salary) : null

      // Detect remote
      const locationLower = (job.location || '').toLowerCase()
      const isRemote = locationLower.includes('remote') || locationLower.includes('work from home')

      const { error } = await supabase.from('jobs').upsert(
        {
          canonical_url: canonicalUrl,
          source: 'indeed',
          title: job.title,
          company_name: job.company || 'Unknown',
          location: job.location || '',
          description_snippet: (job.snippet || '').slice(0, 500),
          description_html: job.description || null,
          department: null,
          posted_at: null,
          salary_min: salaryData?.salary_min ?? null,
          salary_max: salaryData?.salary_max ?? null,
          salary_currency: salaryData?.salary_min || salaryData?.salary_max ? 'USD' : null,
          salary_text: job.salary,
          is_remote: isRemote,
          role_tier: job.role_tier,
          location_bucket: job.location_bucket,
          search_track: job.search_track,
          passes_title_filter: true,
          first_seen_at: isNew ? new Date().toISOString() : undefined,
          last_seen_at: new Date().toISOString(),
        },
        { onConflict: 'canonical_url' }
      )

      if (error) {
        upsertErrors.push(`${job.title}: ${error.message}`)
      } else if (isNew) {
        newJobs++
        newJobUrls.push(canonicalUrl)
      } else {
        existingJobs++
      }
    }

    const sampleTitles = filteredJobs
      .slice(0, 5)
      .map((j) => `${j.title} @ ${j.company}`)

    // Phase 2: Done
    await updateProgress({
      status: 'done',
      started_at: startedAt,
      completed_at: new Date().toISOString(),
      pages_fetched: pages || 0,
      jobs_found: incomingJobs.length,
      filtered_out: filterStats.filtered_out,
      jobs_after_filter: filteredJobs.length,
      new_jobs: newJobs,
      existing_jobs: existingJobs,
      errors: upsertErrors,
      sample_titles: sampleTitles,
    })

    return NextResponse.json(
      {
        success: true,
        message: `${newJobs} new jobs, ${existingJobs} existing (${filterStats.filtered_out} filtered out)`,
        new_jobs: newJobs,
        existing_jobs: existingJobs,
        filtered_out: filterStats.filtered_out,
        filter_stats: filterStats,
      },
      { headers: CORS_HEADERS }
    )
  } catch (e: unknown) {
    const msg = e instanceof Error ? e.message : String(e)
    console.error('Indeed ingest error:', msg)

    await updateProgress({
      status: 'error',
      error: msg,
      completed_at: new Date().toISOString(),
    }).catch(() => {})

    return NextResponse.json(
      { error: msg },
      { status: 500, headers: CORS_HEADERS }
    )
  }
}
