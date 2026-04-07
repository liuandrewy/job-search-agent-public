import { supabase } from '@/lib/supabase'
import { NextResponse } from 'next/server'

export async function GET() {
  try {
    // Single server-side RPC for sources + funnel + bucket×verdict
    // (replaces two client queries that hit the 1000-row PostgREST limit)
    const { data: sankey, error: sankeyErr } = await supabase.rpc('get_pipeline_sankey_data')
    if (sankeyErr) throw new Error(sankeyErr.message)

    const row = sankey as Record<string, unknown>
    const int = (v: unknown) => typeof v === 'number' ? v : parseInt(String(v)) || 0

    const sourceCounts = (row.sources ?? {}) as Record<string, number>
    const buckets = (row.bucket_verdicts ?? {}) as Record<string, {
      total: number; strong_fit: number; good_fit: number
      marginal: number; poor_fit: number; unreviewed: number
    }>

    // Application stages (< 1000 rows, client query is fine)
    const { data: appRows, error: appErr } = await supabase
      .from('applications')
      .select('stage')
    if (appErr) throw new Error(appErr.message)

    const appCounts: Record<string, number> = { total: 0 }
    for (const r of appRows ?? []) {
      appCounts.total++
      const stage = (r.stage as string) || 'unknown'
      appCounts[stage] = (appCounts[stage] || 0) + 1
    }

    // "Heard back" and "Interviews" from stage history (not current stage,
    // which misses apps whose stage was reset or who withdrew after responding)
    const { data: historyRows, error: histErr } = await supabase
      .from('application_stage_history')
      .select('application_id, stage')
      .not('stage', 'in', '("saved","applied","withdrawn")')

    let heardBack = 0
    let interviewsReceived = 0
    if (!histErr && historyRows) {
      const heardSet = new Set<string>()
      const interviewSet = new Set<string>()
      for (const r of historyRows) {
        heardSet.add(r.application_id as string)
        const s = r.stage as string
        if (s === 'screening' || s === 'interview' || s === 'offer' || s === 'accepted') {
          interviewSet.add(r.application_id as string)
        }
      }
      heardBack = heardSet.size
      interviewsReceived = interviewSet.size
    }
    appCounts.heard_back = heardBack
    appCounts.interviews_received = interviewsReceived

    // Application → judge verdict distribution (cross-tabbed with outcome stage)
    const { data: appVerdictRows, error: avErr } = await supabase
      .from('applications')
      .select('stage, job_id, jobs!inner(judge_reviews(verdict))')

    const appVerdictTiers: Record<string, number> = {}
    const verdictStageMatrix: Record<string, Record<string, number>> = {}
    if (!avErr && appVerdictRows) {
      for (const r of appVerdictRows) {
        const appStage = (r as unknown as { stage: string }).stage
        const jobs = (r as unknown as { jobs: { judge_reviews: { verdict: string }[] } | null }).jobs
        const reviews = jobs?.judge_reviews
        const verdict = reviews && reviews.length > 0 ? reviews[0].verdict : null
        const tier = verdict || 'unreviewed'
        appVerdictTiers[tier] = (appVerdictTiers[tier] || 0) + 1

        if (!verdictStageMatrix[tier]) verdictStageMatrix[tier] = {}
        verdictStageMatrix[tier][appStage] = (verdictStageMatrix[tier][appStage] || 0) + 1
      }
    }

    const total = int(row.total)
    const hidden = int(row.hidden)
    const visible = total - hidden

    return NextResponse.json({
      sources: sourceCounts,
      visible,
      hidden,
      total,
      has_location: int(row.has_location),
      no_location: int(row.no_location),
      passes_title: int(row.has_location) - int(row.fails_title),
      fails_title: int(row.fails_title),
      buckets,
      applications: appCounts,
      app_verdict_tiers: appVerdictTiers,
      verdict_stage_matrix: verdictStageMatrix,
    }, {
      headers: { 'Cache-Control': 'public, s-maxage=300, stale-while-revalidate=600' },
    })
  } catch (error: unknown) {
    const message = error instanceof Error ? error.message : 'Unknown error'
    console.error('pipeline-sankey error:', message)
    return NextResponse.json({ error: message }, { status: 500 })
  }
}
