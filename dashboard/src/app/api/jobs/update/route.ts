import { createClient } from '@supabase/supabase-js'
import { NextRequest, NextResponse } from 'next/server'

function getSupabase() {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL
  const key = process.env.SUPABASE_SERVICE_KEY || process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY
  if (!url || !key) throw new Error('Supabase credentials not configured')
  return createClient(url, key)
}

const ALLOWED_FIELDS = new Set([
  'canonical_url',
  'description_full',
  'salary_text',
  'salary_min',
  'salary_max',
])

const DUPLICATE_CANONICAL_URL_CODE = 'DUPLICATE_CANONICAL_URL'

function isDuplicateCanonicalUrlError(error: { code?: string; message?: string } | null): boolean {
  if (!error) return false
  return error.code === '23505' && (error.message?.includes('jobs_canonical_url_key') ?? false)
}

export async function PATCH(request: NextRequest) {
  try {
    const supabase = getSupabase()
    const body = await request.json()
    const { jobId, ...fields } = body

    if (!jobId) {
      return NextResponse.json({ error: 'jobId is required' }, { status: 400 })
    }

    // Filter to only allowed fields
    const updates: Record<string, unknown> = {}
    for (const [key, value] of Object.entries(fields)) {
      if (ALLOWED_FIELDS.has(key)) {
        updates[key] = value
      }
    }

    if (Object.keys(updates).length === 0) {
      return NextResponse.json({ error: 'No valid fields to update' }, { status: 400 })
    }

    if (Object.prototype.hasOwnProperty.call(updates, 'canonical_url')) {
      if (typeof updates.canonical_url !== 'string') {
        return NextResponse.json({ error: 'canonical_url must be a string' }, { status: 400 })
      }

      const canonicalUrl = updates.canonical_url.trim()
      if (!canonicalUrl) {
        return NextResponse.json({ error: 'canonical_url cannot be empty' }, { status: 400 })
      }
      updates.canonical_url = canonicalUrl

      const { data: existingJob, error: existingJobError } = await supabase
        .from('jobs')
        .select('id, title, company_name')
        .eq('canonical_url', canonicalUrl)
        .neq('id', jobId)
        .maybeSingle()

      if (existingJobError) {
        return NextResponse.json({ error: existingJobError.message }, { status: 500 })
      }

      if (existingJob) {
        return NextResponse.json({
          error: `This URL is already assigned to "${existingJob.title}" at ${existingJob.company_name}.`,
          code: DUPLICATE_CANONICAL_URL_CODE,
          conflictJob: existingJob,
        }, { status: 409 })
      }
    }

    const { data, error } = await supabase
      .from('jobs')
      .update(updates)
      .eq('id', jobId)
      .select()
      .single()

    if (error) {
      if (isDuplicateCanonicalUrlError(error)) {
        return NextResponse.json({
          error: 'This URL is already assigned to another job.',
          code: DUPLICATE_CANONICAL_URL_CODE,
        }, { status: 409 })
      }
      return NextResponse.json({ error: error.message }, { status: 500 })
    }

    return NextResponse.json({ job: data })
  } catch (error: unknown) {
    const message = error instanceof Error ? error.message : 'Unknown error'
    return NextResponse.json({ error: message }, { status: 500 })
  }
}
