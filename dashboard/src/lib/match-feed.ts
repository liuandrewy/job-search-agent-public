import { Job } from '@/lib/types'

export type MatchTrack = 'all' | 'strategy_ops' | 'pm_agent_builder' | 'other'

export interface MatchFeedCursorV1 {
  v: 1
  score: number
  updated_at: string
  id: string
  snapshot_updated_at: string
  judge_rank?: number  // Added in 066: sort by judge verdict rank
}

export interface MatchFeedRequest {
  minScore?: number  // Optional (was required) — prefer triageFilter
  triageFilter?: 'pass' | 'fail'  // New: preferred over minScore
  pageSize?: number
  cursor?: string | null
  includeTotal?: boolean
  locationBucket?: 'austin' | 'sf_ny' | 'seattle' | 'remote'
  track?: MatchTrack
  companyQ?: string
  include?: string[]  // Sidecar data: 'matches', 'judges', 'stages'
}

export interface MatchFeedResponse {
  items: Job[]
  next_cursor: string | null
  has_more: boolean
  total_count?: number
  // Sidecar data (present when include param used)
  requirement_matches?: Record<string, { coverage: number; industry_fit: string | null; model: string }>
  judge_reviews?: Record<string, { verdict: string; confidence: number; adjusted_coverage: number; one_liner: string | null }>
  application_stages?: Record<string, string>
}

function encodeBase64(value: string): string {
  if (typeof window !== 'undefined' && typeof window.btoa === 'function') {
    return window.btoa(value)
  }
  return Buffer.from(value, 'utf8').toString('base64')
}

function decodeBase64(value: string): string {
  if (typeof window !== 'undefined' && typeof window.atob === 'function') {
    return window.atob(value)
  }
  return Buffer.from(value, 'base64').toString('utf8')
}

export function encodeMatchFeedCursor(cursor: MatchFeedCursorV1): string {
  return encodeBase64(JSON.stringify(cursor))
}

export function decodeMatchFeedCursor(value: string): MatchFeedCursorV1 | null {
  try {
    const parsed = JSON.parse(decodeBase64(value)) as Partial<MatchFeedCursorV1>
    if (
      parsed.v !== 1 ||
      typeof parsed.score !== 'number' ||
      typeof parsed.updated_at !== 'string' ||
      typeof parsed.id !== 'string' ||
      typeof parsed.snapshot_updated_at !== 'string'
    ) {
      return null
    }
    // judge_rank is optional (backward compat with pre-066 cursors)
    if (parsed.judge_rank != null && typeof parsed.judge_rank !== 'number') {
      return null
    }
    return parsed as MatchFeedCursorV1
  } catch {
    return null
  }
}

function buildMatchFeedParams(req: MatchFeedRequest): URLSearchParams {
  const p = new URLSearchParams()
  if (req.triageFilter) {
    p.set('triage_filter', req.triageFilter)
  } else if (req.minScore != null) {
    p.set('min_score', String(req.minScore))
  } else {
    p.set('triage_filter', 'pass')  // Default to triage PASS
  }
  p.set('page_size', String(req.pageSize ?? 200))
  if (req.cursor) p.set('cursor', req.cursor)
  if (req.includeTotal) p.set('include_total', 'true')
  if (req.locationBucket) p.set('location_bucket', req.locationBucket)
  if (req.track && req.track !== 'all') p.set('track', req.track)
  if (req.companyQ) p.set('company_q', req.companyQ)
  if (req.include && req.include.length > 0) p.set('include', req.include.join(','))
  return p
}

export async function fetchMatchFeedPage(req: MatchFeedRequest): Promise<MatchFeedResponse> {
  const params = buildMatchFeedParams(req)
  const res = await fetch(`/api/jobs/match-feed?${params.toString()}`)
  if (!res.ok) {
    const errText = await res.text().catch(() => 'Unknown error')
    throw new Error(`match-feed request failed (${res.status}): ${errText}`)
  }
  return res.json() as Promise<MatchFeedResponse>
}

export async function fetchAllMatchFeed(
  req: Omit<MatchFeedRequest, 'cursor' | 'includeTotal'> & { maxRows?: number; includeTotal?: boolean; startCursor?: string | null }
): Promise<MatchFeedResponse> {
  const maxRows = req.maxRows ?? 5000
  let cursor: string | null = req.startCursor ?? null
  let totalCount: number | undefined
  const items: Job[] = []
  const allMatches: Record<string, { coverage: number; industry_fit: string | null; model: string }> = {}
  const allJudges: Record<string, { verdict: string; confidence: number; adjusted_coverage: number; one_liner: string | null }> = {}
  const allStages: Record<string, string> = {}

  while (items.length < maxRows) {
    const page = await fetchMatchFeedPage({
      ...req,
      cursor,
      includeTotal: cursor === null ? req.includeTotal : false,
    })

    if (typeof page.total_count === 'number' && totalCount == null) {
      totalCount = page.total_count
    }

    if (page.requirement_matches) Object.assign(allMatches, page.requirement_matches)
    if (page.judge_reviews) Object.assign(allJudges, page.judge_reviews)
    if (page.application_stages) Object.assign(allStages, page.application_stages)

    items.push(...page.items)
    if (!page.has_more || !page.next_cursor) {
      return {
        items: items.slice(0, maxRows),
        next_cursor: page.next_cursor,
        has_more: page.has_more && items.length >= maxRows,
        total_count: totalCount,
        ...(Object.keys(allMatches).length > 0 ? { requirement_matches: allMatches } : {}),
        ...(Object.keys(allJudges).length > 0 ? { judge_reviews: allJudges } : {}),
        ...(Object.keys(allStages).length > 0 ? { application_stages: allStages } : {}),
      }
    }

    cursor = page.next_cursor
  }

  return {
    items: items.slice(0, maxRows),
    next_cursor: cursor,
    has_more: true,
    total_count: totalCount,
    ...(Object.keys(allMatches).length > 0 ? { requirement_matches: allMatches } : {}),
    ...(Object.keys(allJudges).length > 0 ? { judge_reviews: allJudges } : {}),
    ...(Object.keys(allStages).length > 0 ? { application_stages: allStages } : {}),
  }
}
