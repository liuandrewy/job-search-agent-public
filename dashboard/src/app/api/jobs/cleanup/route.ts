import { createClient } from '@supabase/supabase-js'
import { NextRequest, NextResponse } from 'next/server'

function getSupabase() {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL
  const key = process.env.SUPABASE_SERVICE_KEY || process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY
  if (!url || !key) throw new Error('Supabase credentials not configured')
  return createClient(url, key)
}

/**
 * POST /api/jobs/cleanup
 *
 * Auto-hide jobs that are low-scored or stale.
 * - Low score: resume_fit_score <= threshold (default 2)
 * - Stale: updated_at older than N days (default 30)
 * - Never hides applied jobs or jobs in the pipeline
 */
export async function POST(request: NextRequest) {
  try {
    const body = await request.json().catch(() => ({}))
    const scoreThreshold = body.scoreThreshold ?? 2
    const staleDays = body.staleDays ?? 30

    const db = getSupabase()

    // 1. Hide low-scored jobs
    const { data: lowScoreData, error: lowScoreErr } = await db
      .from('jobs')
      .update({ is_hidden: true })
      .eq('is_hidden', false)
      .eq('is_applied', false)
      .is('application_id', null)
      .lte('resume_fit_score', scoreThreshold)
      .select('id')

    if (lowScoreErr) {
      return NextResponse.json({ error: `Low-score hide failed: ${lowScoreErr.message}` }, { status: 500 })
    }

    // 2. Hide stale jobs
    const cutoff = new Date(Date.now() - staleDays * 24 * 60 * 60 * 1000).toISOString()
    const { data: staleData, error: staleErr } = await db
      .from('jobs')
      .update({ is_hidden: true })
      .eq('is_hidden', false)
      .eq('is_applied', false)
      .is('application_id', null)
      .lt('updated_at', cutoff)
      .select('id')

    if (staleErr) {
      return NextResponse.json({ error: `Stale hide failed: ${staleErr.message}` }, { status: 500 })
    }

    const lowScore = lowScoreData?.length ?? 0
    const stale = staleData?.length ?? 0
    const total = lowScore + stale

    return NextResponse.json({
      message: total > 0
        ? `Hidden ${total} jobs: ${lowScore} low-score (≤${scoreThreshold}), ${stale} stale (>${staleDays}d)`
        : 'No jobs to clean up',
      lowScore,
      stale,
      total,
      scoreThreshold,
      staleDays,
    })
  } catch (error: any) {
    console.error('Cleanup error:', error)
    return NextResponse.json({ error: error.message }, { status: 500 })
  }
}

/**
 * GET /api/jobs/cleanup
 *
 * Preview: how many jobs would be hidden by cleanup.
 */
export async function GET() {
  try {
    const db = getSupabase()

    // Count low-scored candidates
    const { count: lowScoreCount, error: lsErr } = await db
      .from('jobs')
      .select('id', { count: 'exact', head: true })
      .eq('is_hidden', false)
      .eq('is_applied', false)
      .is('application_id', null)
      .lte('resume_fit_score', 2)

    if (lsErr) {
      return NextResponse.json({ error: lsErr.message }, { status: 500 })
    }

    // Count stale candidates (>30 days)
    const cutoff = new Date(Date.now() - 30 * 24 * 60 * 60 * 1000).toISOString()
    const { count: staleCount, error: stErr } = await db
      .from('jobs')
      .select('id', { count: 'exact', head: true })
      .eq('is_hidden', false)
      .eq('is_applied', false)
      .is('application_id', null)
      .lt('updated_at', cutoff)

    if (stErr) {
      return NextResponse.json({ error: stErr.message }, { status: 500 })
    }

    return NextResponse.json({
      lowScore: lowScoreCount ?? 0,
      stale: staleCount ?? 0,
      total: (lowScoreCount ?? 0) + (staleCount ?? 0),
    })
  } catch (error: any) {
    return NextResponse.json({ error: error.message }, { status: 500 })
  }
}
