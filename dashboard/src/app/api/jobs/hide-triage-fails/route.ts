import { createClient } from '@supabase/supabase-js'
import { NextResponse } from 'next/server'

function getSupabase() {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL
  const key = process.env.SUPABASE_SERVICE_KEY || process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY
  if (!url || !key) throw new Error('Supabase credentials not configured')
  return createClient(url, key)
}

const BATCH_SIZE = 200

/**
 * POST /api/jobs/hide-triage-fails
 *
 * Bulk-hide all visible, non-duplicate jobs with triage_verdict = 'FAIL'.
 * Also hides their dedup children (jobs pointing at a hidden root).
 * Batches updates to avoid PostgREST URL/payload limits.
 */
export async function POST() {
  try {
    const db = getSupabase()

    // 1. Find all visible triage-fail root jobs (paginate to avoid default 1000 limit)
    let allFailIds: string[] = []
    let offset = 0
    while (true) {
      const { data, error } = await db
        .from('jobs')
        .select('id')
        .eq('is_hidden', false)
        .eq('triage_verdict', 'FAIL')
        .is('duplicate_of', null)
        .range(offset, offset + 999)

      if (error) {
        return NextResponse.json({ error: error.message }, { status: 500 })
      }
      if (!data || data.length === 0) break
      allFailIds = allFailIds.concat(data.map(j => j.id))
      if (data.length < 1000) break
      offset += 1000
    }

    if (allFailIds.length === 0) {
      return NextResponse.json({ success: true, hidden_count: 0 })
    }

    // 2. Hide in batches to stay within PostgREST limits
    for (let i = 0; i < allFailIds.length; i += BATCH_SIZE) {
      const batch = allFailIds.slice(i, i + BATCH_SIZE)
      await Promise.all([
        db.from('jobs').update({ is_hidden: true }).in('id', batch),
        db.from('jobs').update({ is_hidden: true }).in('duplicate_of', batch),
      ])
    }

    return NextResponse.json({ success: true, hidden_count: allFailIds.length })
  } catch (error: any) {
    console.error('Hide triage fails error:', error)
    return NextResponse.json({ error: error.message }, { status: 500 })
  }
}
