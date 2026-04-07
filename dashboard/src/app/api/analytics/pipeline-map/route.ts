import { supabase } from '@/lib/supabase'
import { NextResponse } from 'next/server'
import type { PipelineMapData, SourceNodeData, ProcessingStage, StorageTarget, RunSummary } from '@/lib/pipeline-map-types'
import { SOURCE_LABELS } from '@/lib/analytics'

export async function GET(request: Request) {
  const { searchParams } = new URL(request.url)
  const days = parseInt(searchParams.get('days') || '7')

  try {
    const cutoff = new Date(Date.now() - days * 86400000).toISOString()

    // Fetch all data in parallel
    const [runsResult, companiesResult, jobsCountResult, rawJobsCountResult, jobSourcesCountResult, scoredCountResult] = await Promise.all([
      // Pipeline runs with source_stats
      supabase
        .from('pipeline_runs')
        .select('id, status, started_at, completed_at, error_message, source_stats')
        .gte('started_at', cutoff)
        .order('started_at', { ascending: false })
        .limit(20),

      // Companies by provider
      supabase
        .from('companies')
        .select('ats_provider, is_active'),

      // Jobs count
      supabase
        .from('jobs')
        .select('*', { count: 'exact', head: true }),

      // Raw jobs count
      supabase
        .from('raw_jobs')
        .select('*', { count: 'exact', head: true }),

      // Job sources count
      supabase
        .from('job_sources')
        .select('*', { count: 'exact', head: true }),

      // Scored jobs count
      supabase
        .from('jobs')
        .select('*', { count: 'exact', head: true })
        .not('resume_fit_score', 'is', null),
    ])

    if (runsResult.error) {
      return NextResponse.json({ error: runsResult.error.message }, { status: 500 })
    }

    const runs = runsResult.data || []
    const completedRuns = runs.filter(r => r.status === 'completed')
    const failedRuns = runs.filter(r => r.status === 'failed')

    // Aggregate source stats from pipeline runs
    const sourceAgg: Record<string, { raw_found: number; new_to_db: number; errors: number; last_success: string | null }> = {}
    const funnel = {
      total_raw: 0,
      after_dedup: 0,
      passed_location: 0,
      passed_title_exclusion: 0,
      passed_title_inclusion: 0,
    }

    for (const run of completedRuns) {
      const stats = run.source_stats as Record<string, Record<string, number>> | null
      if (!stats) continue

      for (const [source, data] of Object.entries(stats)) {
        if (source === 'scoring' || source === 'filters') continue
        if (!sourceAgg[source]) {
          sourceAgg[source] = { raw_found: 0, new_to_db: 0, errors: 0, last_success: null }
        }
        sourceAgg[source].raw_found += data.raw_found || 0
        sourceAgg[source].new_to_db += data.new_to_db || 0
        sourceAgg[source].errors += data.errors || 0
        if (!sourceAgg[source].last_success) {
          sourceAgg[source].last_success = run.started_at
        }
      }

      // Filter funnel
      const f = stats.filters as Record<string, number> | undefined
      if (f) {
        funnel.after_dedup += f.total_before_filters || 0
        funnel.passed_location += f.passed_location || 0
        funnel.passed_title_exclusion += f.passed_title_exclusion || 0
        funnel.passed_title_inclusion += f.passed_title_inclusion || 0
      }

      // Sum total raw across sources
      for (const [source, data] of Object.entries(stats)) {
        if (source === 'scoring' || source === 'filters') continue
        funnel.total_raw += data.raw_found || 0
      }
    }

    // Company counts by provider
    const companiesByProvider: Record<string, number> = {}
    let totalCompanies = 0
    let activeCompanies = 0
    for (const company of (companiesResult.data || [])) {
      totalCompanies++
      if (company.is_active) activeCompanies++
      const provider = company.ats_provider
      if (provider) {
        // Map provider name to source key (companies table uses 'greenhouse', sources use 'greenhouse_api')
        const sourceKey = provider === 'greenhouse' || provider === 'lever' || provider === 'ashby' || provider === 'workday'
          ? `${provider}_api`
          : provider
        companiesByProvider[sourceKey] = (companiesByProvider[sourceKey] || 0) + 1
      }
    }

    // Build source nodes
    const sources: SourceNodeData[] = Object.entries(sourceAgg)
      .map(([name, data]) => {
        let status: SourceNodeData['status'] = 'no_data'
        if (data.raw_found > 0) status = 'active'
        else if (data.errors > 0) status = 'error'

        return {
          name,
          label: SOURCE_LABELS[name] || name,
          status,
          raw_found: data.raw_found,
          new_to_db: data.new_to_db,
          companies_queried: companiesByProvider[name] || 0,
          errors: data.errors,
          last_success: data.last_success,
        }
      })
      .sort((a, b) => b.raw_found - a.raw_found)

    // Build processing stages
    const processing: ProcessingStage[] = [
      {
        name: 'dedup',
        label: 'Deduplication',
        input: funnel.total_raw,
        output: funnel.after_dedup,
        pass_rate: funnel.total_raw > 0 ? Math.round((funnel.after_dedup / funnel.total_raw) * 100) : 0,
      },
      {
        name: 'location',
        label: 'Location Filter',
        input: funnel.after_dedup,
        output: funnel.passed_location,
        pass_rate: funnel.after_dedup > 0 ? Math.round((funnel.passed_location / funnel.after_dedup) * 100) : 0,
      },
      {
        name: 'title_exclusion',
        label: 'Title Exclusion',
        input: funnel.passed_location,
        output: funnel.passed_title_exclusion,
        pass_rate: funnel.passed_location > 0 ? Math.round((funnel.passed_title_exclusion / funnel.passed_location) * 100) : 0,
      },
      {
        name: 'title_inclusion',
        label: 'Title Inclusion',
        input: funnel.passed_title_exclusion,
        output: funnel.passed_title_inclusion,
        pass_rate: funnel.passed_title_exclusion > 0 ? Math.round((funnel.passed_title_inclusion / funnel.passed_title_exclusion) * 100) : 0,
      },
      {
        name: 'enrichment',
        label: 'Enrichment',
        input: funnel.passed_title_inclusion,
        output: funnel.passed_title_inclusion,
        pass_rate: 100,
        detail: 'Not instrumented',
      },
    ]

    // Build storage targets
    const storage: StorageTarget[] = [
      {
        name: 'raw_jobs',
        label: 'Raw Jobs',
        row_count: rawJobsCountResult.count || 0,
      },
      {
        name: 'jobs',
        label: 'Canonical Jobs',
        row_count: jobsCountResult.count || 0,
        scored_count: scoredCountResult.count || 0,
      },
      {
        name: 'companies',
        label: 'Companies',
        row_count: totalCompanies,
      },
      {
        name: 'job_sources',
        label: 'Job Sources',
        row_count: jobSourcesCountResult.count || 0,
      },
    ]

    // Build run summaries (last 10)
    const recent_runs: RunSummary[] = runs.slice(0, 10).map(run => {
      const stats = run.source_stats as Record<string, Record<string, number>> | null
      let jobs_discovered = 0
      let jobs_new = 0
      if (stats) {
        for (const [source, data] of Object.entries(stats)) {
          if (source === 'scoring' || source === 'filters') continue
          jobs_discovered += data.raw_found || 0
          jobs_new += data.new_to_db || 0
        }
      }

      const duration = run.completed_at && run.started_at
        ? Math.round((new Date(run.completed_at).getTime() - new Date(run.started_at).getTime()) / 1000)
        : null

      return {
        id: run.id,
        status: run.status,
        started_at: run.started_at,
        completed_at: run.completed_at,
        duration_seconds: duration,
        jobs_discovered,
        jobs_new,
        error_message: run.error_message,
      }
    })

    // Total jobs discovered in period
    const totalJobsDiscovered = Object.values(sourceAgg).reduce((sum, s) => sum + s.raw_found, 0)

    const lastRun = runs[0] || null
    const lastRunDuration = lastRun?.completed_at && lastRun?.started_at
      ? Math.round((new Date(lastRun.completed_at).getTime() - new Date(lastRun.started_at).getTime()) / 1000)
      : null

    const result: PipelineMapData = {
      sources,
      processing,
      storage,
      recent_runs,
      summary: {
        last_run_at: lastRun?.started_at || null,
        last_run_duration: lastRunDuration,
        last_run_status: lastRun?.status || null,
        runs_completed: completedRuns.length,
        runs_failed: failedRuns.length,
        total_sources_active: sources.filter(s => s.status === 'active').length,
        total_jobs_discovered: totalJobsDiscovered,
        total_jobs_in_db: jobsCountResult.count || 0,
      },
    }

    return NextResponse.json(result, {
      headers: { 'Cache-Control': 'public, s-maxage=300, stale-while-revalidate=600' },
    })
  } catch (error: unknown) {
    const message = error instanceof Error ? error.message : 'Unknown error'
    return NextResponse.json({ error: message }, { status: 500 })
  }
}
