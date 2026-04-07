import { supabase } from '@/lib/supabase'
import { NextResponse } from 'next/server'

export interface TokenHealthDetail {
  company_id?: string
  company_name?: string
  provider?: string
  token: string
  issue: 'token_mismatch' | 'token_dead' | 'zero_result_streak'
  message: string
  streak?: number
  source: 'audit' | 'pipeline'
}

export interface TokenHealthSummary {
  mismatched: number
  dead: number
  zero_result_streaks: number
  details: TokenHealthDetail[]
}

/**
 * GET /api/token-health
 * Returns aggregate token health summary + detail rows
 */
export async function GET() {
  try {
    // Fetch audit results, streak companies, and all companies (for lookup) in parallel
    const [auditResult, streakResult, companiesResult] = await Promise.all([
      supabase
        .from('pipeline_errors')
        .select('identifier, error_type, message')
        .eq('source', 'token_audit'),

      supabase
        .from('companies')
        .select('id, name, ats_provider, ats_token, zero_result_streak')
        .gte('zero_result_streak', 3)
        .eq('is_active', true),

      supabase
        .from('companies')
        .select('id, name, ats_provider, ats_token')
        .eq('is_active', true),
    ])

    if (auditResult.error) {
      return NextResponse.json({ error: auditResult.error.message }, { status: 500 })
    }

    const auditErrors = auditResult.data || []
    const streakCompanies = streakResult.data || []

    // Build token -> company lookup
    const tokenToCompany = new Map<string, { id: string; name: string; provider: string }>()
    for (const c of (companiesResult.data || [])) {
      tokenToCompany.set(c.ats_token, { id: c.id, name: c.name, provider: c.ats_provider })
    }

    const mismatched = auditErrors.filter(e => e.error_type === 'token_mismatch').length
    const dead = auditErrors.filter(e => e.error_type === 'token_dead').length

    // Build unified details list
    const details: TokenHealthDetail[] = []
    const auditTokens = new Set<string>()

    for (const e of auditErrors) {
      auditTokens.add(e.identifier)
      const company = tokenToCompany.get(e.identifier)
      details.push({
        company_id: company?.id,
        company_name: company?.name,
        provider: company?.provider,
        token: e.identifier,
        issue: e.error_type as TokenHealthDetail['issue'],
        message: e.message,
        source: 'audit',
      })
    }

    for (const c of streakCompanies) {
      if (auditTokens.has(c.ats_token)) continue
      details.push({
        company_id: c.id,
        company_name: c.name,
        provider: c.ats_provider,
        token: c.ats_token,
        issue: 'zero_result_streak',
        streak: c.zero_result_streak,
        message: `${c.zero_result_streak} consecutive runs with 0 relevant jobs`,
        source: 'pipeline',
      })
    }

    const summary: TokenHealthSummary = {
      mismatched,
      dead,
      zero_result_streaks: streakCompanies.length,
      details,
    }

    return NextResponse.json(summary)
  } catch (error: unknown) {
    const message = error instanceof Error ? error.message : 'Unknown error'
    return NextResponse.json({ error: message }, { status: 500 })
  }
}
