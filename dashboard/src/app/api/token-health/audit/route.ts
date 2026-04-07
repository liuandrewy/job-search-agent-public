import { supabase } from '@/lib/supabase'
import { NextResponse } from 'next/server'

const GREENHOUSE_BOARD_URL = 'https://boards-api.greenhouse.io/v1/boards/'
const MATCH_THRESHOLD = 0.4

/**
 * Simple fuzzy match: check substring containment and character overlap.
 */
function fuzzyMatchScore(nameA: string, nameB: string): number {
  const a = nameA.toLowerCase().trim()
  const b = nameB.toLowerCase().trim()

  if (a === b) return 1.0
  if (a.includes(b) || b.includes(a)) return 0.9

  // Bigram similarity
  const bigramsA = new Set<string>()
  const bigramsB = new Set<string>()
  for (let i = 0; i < a.length - 1; i++) bigramsA.add(a.slice(i, i + 2))
  for (let i = 0; i < b.length - 1; i++) bigramsB.add(b.slice(i, i + 2))

  if (bigramsA.size === 0 || bigramsB.size === 0) return 0

  let intersection = 0
  for (const bg of bigramsA) {
    if (bigramsB.has(bg)) intersection++
  }
  return (2 * intersection) / (bigramsA.size + bigramsB.size)
}

interface AuditResult {
  token: string
  company_name: string
  company_id: string
  issue: 'token_mismatch' | 'token_dead'
  board_name: string | null
  match_score: number
}

/**
 * POST /api/token-health/audit
 * Triggers a Greenhouse token audit and writes results to pipeline_errors.
 * Returns audit stats and flagged tokens.
 */
export async function POST() {
  try {
    // Fetch active Greenhouse companies
    const { data: companies, error: companiesError } = await supabase
      .from('companies')
      .select('id, name, ats_token')
      .eq('ats_provider', 'greenhouse')
      .eq('is_active', true)

    if (companiesError) {
      return NextResponse.json({ error: companiesError.message }, { status: 500 })
    }

    const stats = { checked: 0, matched: 0, mismatched: 0, dead: 0, errors: 0 }
    const results: AuditResult[] = []

    // Audit each company (sequentially to be respectful of Greenhouse API)
    for (const company of (companies || [])) {
      stats.checked++

      try {
        const resp = await fetch(`${GREENHOUSE_BOARD_URL}${company.ats_token}`, {
          signal: AbortSignal.timeout(10000),
        })

        if (resp.status === 404) {
          stats.dead++
          results.push({
            token: company.ats_token,
            company_name: company.name,
            company_id: company.id,
            issue: 'token_dead',
            board_name: null,
            match_score: 0,
          })
        } else if (resp.ok) {
          const data = await resp.json()
          const boardName = data.name || ''
          const score = fuzzyMatchScore(company.name, boardName)

          if (score >= MATCH_THRESHOLD) {
            stats.matched++
          } else {
            stats.mismatched++
            results.push({
              token: company.ats_token,
              company_name: company.name,
              company_id: company.id,
              issue: 'token_mismatch',
              board_name: boardName,
              match_score: Math.round(score * 1000) / 1000,
            })
          }
        } else {
          stats.errors++
        }
      } catch {
        stats.errors++
      }

      // Small delay between requests
      await new Promise(resolve => setTimeout(resolve, 100))
    }

    // Clear previous audit errors and write new ones
    await supabase
      .from('pipeline_errors')
      .delete()
      .eq('source', 'token_audit')

    if (results.length > 0) {
      // Get latest run_id for FK constraint
      const { data: latestRun } = await supabase
        .from('pipeline_runs')
        .select('id')
        .order('started_at', { ascending: false })
        .limit(1)

      const runId = latestRun?.[0]?.id
      if (runId) {
        const errorRows = results.map(r => ({
          run_id: runId,
          source: 'token_audit',
          identifier: r.token,
          error_type: r.issue,
          message: r.issue === 'token_dead'
            ? `Token "${r.token}" returns 404 — board does not exist`
            : `Board name "${r.board_name}" does not match company "${r.company_name}" (score=${r.match_score})`,
        }))

        await supabase.from('pipeline_errors').insert(errorRows)
      }
    }

    return NextResponse.json({ stats, results })
  } catch (error: unknown) {
    const message = error instanceof Error ? error.message : 'Unknown error'
    return NextResponse.json({ error: message }, { status: 500 })
  }
}
