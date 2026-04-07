import { supabase } from '@/lib/supabase'
import { scrapeIndeed } from '@/lib/indeed-scraper'
import { filterAndClassifyJobs } from '@/lib/job-filters'
import { NextResponse } from 'next/server'

export const maxDuration = 300

/* eslint-disable @typescript-eslint/no-explicit-any */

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

export async function POST() {
  try {
    // Check if a run is already in progress
    const { data: existing } = await supabase
      .from('source_parameters')
      .select('parameter_value')
      .eq('source', 'indeed')
      .eq('parameter_key', 'run_progress')
      .single()

    if (existing?.parameter_value) {
      const prev = typeof existing.parameter_value === 'string'
        ? JSON.parse(existing.parameter_value)
        : existing.parameter_value
      if (prev.status === 'scraping' || prev.status === 'upserting' || prev.status === 'scoring') {
        // Check if it's been running for more than 10 minutes (stale)
        const startedAt = prev.started_at ? new Date(prev.started_at).getTime() : 0
        if (Date.now() - startedAt < 10 * 60 * 1000) {
          return NextResponse.json(
            { success: false, error: 'A scrape is already in progress. Close and reopen the modal to see progress.' },
            { status: 409 }
          )
        }
      }
    }

    // Load cookies from source_parameters
    const { data: cookieRow, error: cookieError } = await supabase
      .from('source_parameters')
      .select('parameter_value')
      .eq('source', 'indeed')
      .eq('parameter_key', 'cookies_json')
      .single()

    if (cookieError || !cookieRow) {
      return NextResponse.json(
        { success: false, error: 'No Indeed cookies found. Configure cookies first.' },
        { status: 400 }
      )
    }

    let cookies = cookieRow.parameter_value
    if (typeof cookies === 'string') {
      try {
        cookies = JSON.parse(cookies)
      } catch {
        return NextResponse.json(
          { success: false, error: 'Invalid cookies in database' },
          { status: 400 }
        )
      }
    }

    if (!cookies || typeof cookies !== 'object' || Object.keys(cookies).length === 0) {
      return NextResponse.json(
        { success: false, error: 'Empty cookies in database' },
        { status: 400 }
      )
    }

    const startedAt = new Date().toISOString()

    // Phase 1: Scrape
    await updateProgress({
      status: 'scraping',
      started_at: startedAt,
      paths_completed: 0,
      total_paths: 0,
      current_path: '',
      current_page: 0,
      pages_fetched: 0,
      jobs_found: 0,
      new_jobs: 0,
      existing_jobs: 0,
      scored: 0,
      scoring_total: 0,
      errors: [],
    })

    const result = await scrapeIndeed(
      cookies as Record<string, string>,
      async (p) => {
        await updateProgress({
          status: 'scraping',
          started_at: startedAt,
          paths_completed: p.paths_completed,
          total_paths: p.total_paths,
          current_path: p.current_path,
          current_page: p.current_page,
          pages_fetched: p.pages_fetched,
          jobs_found: p.jobs_found,
          new_jobs: 0,
          existing_jobs: 0,
          scored: 0,
          scoring_total: 0,
          errors: [],
        })
      }
    )

    // Filter jobs using two-pass title filter
    const { passed: filteredJobs, stats: filterStats } = filterAndClassifyJobs(result.jobs)

    if (filteredJobs.length === 0) {
      await updateProgress({
        status: 'done',
        started_at: startedAt,
        completed_at: new Date().toISOString(),
        pages_fetched: result.pages_fetched,
        jobs_found: result.jobs.length,
        filtered_out: filterStats.filtered_out,
        jobs_after_filter: 0,
        new_jobs: 0,
        existing_jobs: 0,
        errors: result.errors,
        sample_titles: [],
      })
      return NextResponse.json({ success: true })
    }

    // Phase 2: Upsert
    await updateProgress({
      status: 'upserting',
      started_at: startedAt,
      pages_fetched: result.pages_fetched,
      jobs_found: result.jobs.length,
      filtered_out: filterStats.filtered_out,
      jobs_after_filter: filteredJobs.length,
      new_jobs: 0,
      existing_jobs: 0,
      scored: 0,
      scoring_total: 0,
      errors: result.errors,
    })

    // Pre-fetch existing canonical_urls
    const urls = filteredJobs.map((j) => j.canonical_url).filter(Boolean)
    const existingUrls = new Set<string>()

    for (let i = 0; i < urls.length; i += 100) {
      const batch = urls.slice(i, i + 100)
      const { data: existingData } = await supabase
        .from('jobs')
        .select('canonical_url')
        .in('canonical_url', batch)

      if (existingData) {
        for (const row of existingData) {
          existingUrls.add(row.canonical_url)
        }
      }
    }

    // Upsert each job, collect new job URLs for scoring
    let newJobs = 0
    let existingJobs = 0
    const upsertErrors: string[] = []
    const newJobUrls: string[] = []

    for (const job of filteredJobs) {
      if (!job.canonical_url) continue

      const isNew = !existingUrls.has(job.canonical_url)

      const { error } = await supabase.from('jobs').upsert(
        {
          canonical_url: job.canonical_url,
          source: 'indeed',
          title: job.title,
          company_name: job.company_name,
          location: job.location,
          description_snippet: job.description_snippet,
          description_html: job.description_html || null,
          department: job.department || null,
          posted_at: job.posted_at || null,
          salary_min: job.salary_min,
          salary_max: job.salary_max,
          salary_currency: job.salary_currency,
          salary_text: job.salary_text,
          is_remote: job.is_remote,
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
        newJobUrls.push(job.canonical_url)
      } else {
        existingJobs++
      }
    }

    const allErrors = [...result.errors, ...upsertErrors]

    const sampleTitles = filteredJobs
      .slice(0, 5)
      .map((j) => `${j.title} @ ${j.company_name}`)

    // Phase 3: Done
    await updateProgress({
      status: 'done',
      started_at: startedAt,
      completed_at: new Date().toISOString(),
      pages_fetched: result.pages_fetched,
      jobs_found: result.jobs.length,
      filtered_out: filterStats.filtered_out,
      jobs_after_filter: filteredJobs.length,
      new_jobs: newJobs,
      existing_jobs: existingJobs,
      errors: allErrors,
      sample_titles: sampleTitles,
    })

    return NextResponse.json({ success: true })
  } catch (e: unknown) {
    const msg = e instanceof Error ? e.message : String(e)
    console.error('Indeed run error:', msg)

    // Write error state so the modal can show it
    await updateProgress({
      status: 'error',
      error: msg,
      completed_at: new Date().toISOString(),
    }).catch(() => {})

    return NextResponse.json({ success: false, error: msg }, { status: 500 })
  }
}
