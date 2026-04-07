import { createClient } from '@supabase/supabase-js'
import { NextRequest, NextResponse } from 'next/server'
import { decodeMatchFeedCursor, encodeMatchFeedCursor, MatchTrack } from '@/lib/match-feed'

function getSupabase() {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL
  const key = process.env.SUPABASE_SERVICE_KEY || process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY
  if (!url || !key) throw new Error('Supabase credentials not configured')
  return createClient(url, key)
}

function parseTrack(value: string | null): MatchTrack {
  if (value === 'strategy_ops' || value === 'pm_agent_builder' || value === 'other') {
    return value
  }
  return 'all'
}

function parsePageSize(value: string | null): number {
  const n = parseInt(value || '200', 10)
  if (Number.isNaN(n)) return 200
  return Math.max(1, Math.min(300, n))
}

export async function GET(request: NextRequest) {
  try {
    const db = getSupabase()
    const p = request.nextUrl.searchParams

    const minScoreRaw = p.get('min_score')
    const triageFilter = p.get('triage_filter') // 'pass', 'fail', or null (= use min_score)

    const pageSize = parsePageSize(p.get('page_size'))
    const includeTotal = p.get('include_total') === 'true'
    const track = parseTrack(p.get('track'))
    const locationBucket = p.get('location_bucket')
    const companyQ = p.get('company_q')?.trim()

    const cursorParam = p.get('cursor')
    const cursor = cursorParam ? decodeMatchFeedCursor(cursorParam) : null
    if (cursorParam && !cursor) {
      return NextResponse.json({ error: 'Invalid cursor' }, { status: 400 })
    }

    const snapshotUpdatedAt = cursor?.snapshot_updated_at || new Date().toISOString()

    // Build RPC params — uses ROW() comparison for keyset pagination
    // instead of OR conditions, enabling index pushdown (2600x faster).
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const rpcParams: Record<string, any> = { p_limit: pageSize }

    if (triageFilter === 'pass') {
      rpcParams.p_triage = 'PASS'
    } else if (triageFilter === 'fail') {
      rpcParams.p_triage = 'FAIL'
    } else if (minScoreRaw) {
      const minScore = Number(minScoreRaw)
      if (!Number.isFinite(minScore)) {
        return NextResponse.json({ error: 'min_score must be a number' }, { status: 400 })
      }
      rpcParams.p_triage = null
      rpcParams.p_min_score = minScore
    } else {
      rpcParams.p_triage = 'PASS'
    }

    if (locationBucket === 'austin' || locationBucket === 'sf_ny' || locationBucket === 'seattle' || locationBucket === 'remote') {
      rpcParams.p_location = locationBucket
    }

    if (track === 'strategy_ops' || track === 'pm_agent_builder') {
      rpcParams.p_track = track
    } else if (track === 'other') {
      rpcParams.p_title_only = false
    }

    if (companyQ) {
      rpcParams.p_company = companyQ
    }

    rpcParams.p_snapshot_ts = snapshotUpdatedAt

    if (cursor) {
      rpcParams.p_cursor_score = cursor.score
      rpcParams.p_cursor_ts = cursor.updated_at
      rpcParams.p_cursor_id = cursor.id
      if (cursor.judge_rank != null) {
        rpcParams.p_cursor_judge_rank = cursor.judge_rank
      }
    }

    // Run main query (and optional count) in parallel
    const mainQuery = db.rpc('match_feed_page', rpcParams)
    const countQuery = includeTotal
      ? db.rpc('match_feed_count', {
          p_triage: rpcParams.p_triage ?? null,
          p_min_score: rpcParams.p_min_score ?? null,
          p_location: rpcParams.p_location ?? null,
          p_track: rpcParams.p_track ?? null,
          p_title_only: rpcParams.p_title_only ?? null,
          p_company: rpcParams.p_company ?? null,
        })
      : null

    const [mainResult, countResult] = await Promise.all([
      mainQuery,
      countQuery ?? Promise.resolve(null),
    ])

    const { data, error } = mainResult
    const count = countResult?.data ?? null

    if (error) {
      return NextResponse.json({ error: error.message }, { status: 500 })
    }

    const rows = (data || []) as Array<Record<string, unknown>>
    const hasMore = rows.length > pageSize
    const items = hasMore ? rows.slice(0, pageSize) : rows

    const last = items.length > 0 ? items[items.length - 1] : null
    const nextCursor = hasMore && last
      ? encodeMatchFeedCursor({
          v: 1,
          score: Number(last.resume_fit_score || 0),
          updated_at: String(last.updated_at),
          id: String(last.id),
          snapshot_updated_at: snapshotUpdatedAt,
          judge_rank: typeof last.judge_sort_rank === 'number' ? last.judge_sort_rank : undefined,
        })
      : null

    // Sidecar data: include=matches,judges,stages
    const includeParam = p.get('include') || ''
    const includes = new Set(includeParam.split(',').map(s => s.trim()).filter(Boolean))
    const jobIds = items.map((j: Record<string, unknown>) => j.id as string)
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const sidecar: Record<string, any> = {}

    if (jobIds.length > 0 && includes.size > 0) {
      const sidecarQueries: Promise<void>[] = []

      if (includes.has('matches')) {
        sidecarQueries.push((async () => {
          const { data: matches } = await db.from('requirement_matches')
            .select('job_id, model, strong_match_count, match_count, partial_count, gap_count, industry_fit')
            .in('job_id', jobIds)
          const MODEL_PREF = ['opus', 'sonnet', 'kimi', 'sonnet-compact', 'haiku']
          const INDUSTRY_ADJ: Record<string, number> = { strong: 0, moderate: 0, weak: 0 }
          const byJob = new Map<string, typeof matches>()
          for (const m of (matches || [])) {
            if (!byJob.has(m.job_id)) byJob.set(m.job_id, [])
            byJob.get(m.job_id)!.push(m)
          }
          const result: Record<string, { coverage: number; industry_fit: string | null; model: string }> = {}
          for (const [jid, jobMatches] of byJob) {
            let best = null
            for (const pref of MODEL_PREF) {
              best = jobMatches!.find(m => m.model === pref) || null
              if (best) break
            }
            if (!best && jobMatches!.length > 0) best = jobMatches![0]
            if (best) {
              const total = best.strong_match_count + best.match_count + best.partial_count + best.gap_count
              const raw = total > 0 ? (best.strong_match_count * 1.0 + best.match_count * 0.75 + best.partial_count * 0.4) / total * 100 : 0
              const adj = best.industry_fit ? (INDUSTRY_ADJ[best.industry_fit] ?? 0) : 0
              result[jid] = {
                coverage: Math.max(0, Math.min(100, Math.round(raw + adj))),
                industry_fit: best.industry_fit,
                model: best.model,
              }
            }
          }
          sidecar.requirement_matches = result
        })())
      }

      if (includes.has('judges')) {
        sidecarQueries.push((async () => {
          const { data: reviews } = await db.from('judge_reviews')
            .select('job_id, verdict, confidence, adjusted_coverage, one_liner')
            .in('job_id', jobIds)
          const result: Record<string, { verdict: string; confidence: number; adjusted_coverage: number; one_liner: string | null }> = {}
          for (const r of (reviews || [])) {
            result[r.job_id] = { verdict: r.verdict, confidence: r.confidence, adjusted_coverage: r.adjusted_coverage, one_liner: r.one_liner }
          }
          sidecar.judge_reviews = result
        })())
      }

      if (includes.has('stages')) {
        sidecarQueries.push((async () => {
          const { data: apps } = await db.from('applications')
            .select('job_id, stage')
            .in('job_id', jobIds)
          const result: Record<string, string> = {}
          for (const a of (apps || [])) {
            if (a.job_id) result[a.job_id] = a.stage
          }
          sidecar.application_stages = result
        })())
      }

      await Promise.all(sidecarQueries)
    }

    return NextResponse.json({
      items,
      next_cursor: nextCursor,
      has_more: hasMore,
      ...(includeTotal ? { total_count: typeof count === 'number' ? count : 0 } : {}),
      ...sidecar,
    })
  } catch (error: unknown) {
    const message = error instanceof Error ? error.message : 'Unknown error'
    return NextResponse.json({ error: message }, { status: 500 })
  }
}
