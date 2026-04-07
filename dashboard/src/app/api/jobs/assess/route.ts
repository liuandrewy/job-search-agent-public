import { createClient } from '@supabase/supabase-js'
import { callLLM } from '@/lib/llm'
import { NextRequest, NextResponse } from 'next/server'

function getSupabase() {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL
  const key = process.env.SUPABASE_SERVICE_KEY || process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY
  if (!url || !key) throw new Error('Supabase credentials not configured')
  return createClient(url, key)
}

const ASSESS_SYSTEM_PROMPT = `You are a brutally honest career advisor. The user is considering applying to a specific job. Given their profile and the job details, provide a realistic assessment.

Be direct and honest — don't sugarcoat, but be constructive. Write in second person ("you").

Structure your response with these sections (use these exact headers):

**Interview Chances: X-Y%**
Give a realistic percentage range for getting an interview. Be honest — most applications get rejected.

**What Works in Your Favor**
Bullet the 2-4 strongest points of alignment between the profile and this role.

**What Works Against You**
Bullet the 2-4 biggest gaps or concerns a hiring manager would have.

**Recommended Angle**
If they apply, what positioning or narrative should they lead with? What should the cover letter emphasize? 2-3 sentences.

**Bottom Line**
One sentence: Is this worth applying to? Be direct.

Keep the total response under 300 words. No fluff.`

export const maxDuration = 60

export async function POST(request: NextRequest) {
  try {
    const { job_id } = await request.json()

    if (!job_id || typeof job_id !== 'string') {
      return NextResponse.json({ error: 'job_id is required' }, { status: 400 })
    }

    const db = getSupabase()

    // Load profile and job in parallel
    const [profileResult, jobResult] = await Promise.all([
      db.from('job_profile')
        .select('background, target_criteria, exclusion_criteria')
        .eq('user_id', 'default')
        .single(),
      db.from('jobs')
        .select('title, company_name, location, description_full, description_snippet, department, salary_text, is_remote, search_track, source, employment_type')
        .eq('id', job_id)
        .single(),
    ])

    if (jobResult.error || !jobResult.data) {
      return NextResponse.json({ error: 'Job not found' }, { status: 404 })
    }

    const profile = (profileResult.data || {}) as Record<string, string | null>
    const job = jobResult.data

    const description = job.description_full || job.description_snippet || 'No description available'
    const descTruncated = description.length > 6000 ? description.slice(0, 6000) + '...' : description

    const userMessage = `CANDIDATE PROFILE:
Background: ${profile.background || 'Strategy & Operations professional with ~12 years experience'}
Target roles: ${profile.target_criteria || 'Strategy & Ops, BizOps, CoS, Program Management at tech companies'}
Exclusions: ${profile.exclusion_criteria || 'Functional ops, engineering, sales, entry-level'}

JOB DETAILS:
Title: ${job.title}
Company: ${job.company_name}
Location: ${job.location || 'Not specified'}
Remote: ${job.is_remote ? 'Yes' : 'No'}
Type: ${job.employment_type || 'Full-time'}
Salary: ${job.salary_text || 'Not listed'}
Department: ${job.department || 'Not specified'}

Description:
${descTruncated}

Give me your honest assessment.`

    console.log(`[assess] Calling LLM for job: ${job.title} at ${job.company_name}`)

    const assessment = await callLLM(
      [{ role: 'user', content: userMessage }],
      ASSESS_SYSTEM_PROMPT
    )

    console.log(`[assess] LLM response length: ${assessment.length}`)

    if (!assessment.trim()) {
      return NextResponse.json({ error: 'LLM returned an empty response. Try again.' }, { status: 502 })
    }

    return NextResponse.json({ assessment })
  } catch (err: unknown) {
    const msg = err instanceof Error ? err.message : 'Unknown error'
    console.error('Assessment error:', msg)
    return NextResponse.json({ error: msg }, { status: 500 })
  }
}
