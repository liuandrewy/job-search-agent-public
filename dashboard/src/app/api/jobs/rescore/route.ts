import { createClient } from '@supabase/supabase-js'
import { NextRequest, NextResponse } from 'next/server'

function getSupabase() {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL
  const key = process.env.SUPABASE_SERVICE_KEY || process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY
  if (!url || !key) throw new Error('Supabase credentials not configured')
  return createClient(url, key)
}

/**
 * PATCH /api/jobs/rescore
 *
 * Flag a job for rescoring. Sets flagged_for_rescore = true.
 */
export async function PATCH(request: NextRequest) {
  try {
    const body = await request.json()
    const { jobId } = body

    if (!jobId) {
      return NextResponse.json({ error: 'jobId required' }, { status: 400 })
    }

    const db = getSupabase()

    const { data, error } = await db
      .from('jobs')
      .update({ flagged_for_rescore: true })
      .eq('id', jobId)
      .select('id, flagged_for_rescore')
      .single()

    if (error) {
      return NextResponse.json({ error: error.message }, { status: 500 })
    }

    return NextResponse.json({
      success: true,
      job: data,
    })
  } catch (error: any) {
    console.error('Rescore flag error:', error)
    return NextResponse.json({ error: error.message }, { status: 500 })
  }
}
