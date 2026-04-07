import { createClient } from '@supabase/supabase-js'
import { NextRequest, NextResponse } from 'next/server'

function getSupabase() {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL
  const key = process.env.SUPABASE_SERVICE_KEY || process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY
  if (!url || !key) throw new Error('Supabase credentials not configured')
  return createClient(url, key)
}

/**
 * PATCH /api/jobs/hide
 *
 * Hide or unhide a job AND its entire dedup group.
 * When a user hides a job, all duplicates (siblings sharing the same
 * duplicate_of root) are hidden too, preventing pipeline dedup
 * re-election from resurrecting them.
 */
export async function PATCH(request: NextRequest) {
  try {
    const body = await request.json()
    const { jobId, isHidden } = body

    if (!jobId) {
      return NextResponse.json({ error: 'jobId required' }, { status: 400 })
    }

    const db = getSupabase()

    // 1. Fetch the target job to find its dedup group
    const { data: job, error: fetchError } = await db
      .from('jobs')
      .select('id, duplicate_of')
      .eq('id', jobId)
      .single()

    if (fetchError || !job) {
      return NextResponse.json(
        { error: fetchError?.message || 'Job not found' },
        { status: fetchError ? 500 : 404 },
      )
    }

    // 2. Determine the dedup group root
    //    If this job points to a primary, the root is that primary.
    //    If this job IS the primary, the root is itself.
    const groupRoot: string = job.duplicate_of || job.id

    // 3. Hide/unhide the root + all duplicates in parallel
    await Promise.all([
      db.from('jobs').update({ is_hidden: isHidden }).eq('id', groupRoot),
      db.from('jobs').update({ is_hidden: isHidden }).eq('duplicate_of', groupRoot),
    ])

    return NextResponse.json({
      success: true,
      job: { id: jobId, is_hidden: isHidden },
      group_root: groupRoot,
    })
  } catch (error: any) {
    console.error('Hide job error:', error)
    return NextResponse.json({ error: error.message }, { status: 500 })
  }
}
