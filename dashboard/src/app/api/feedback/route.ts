import { NextRequest, NextResponse } from 'next/server'
import { createClient } from '@supabase/supabase-js'
import { callLLM } from '@/lib/llm'

function getSupabase() {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL
  const key = process.env.SUPABASE_SERVICE_KEY || process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY
  if (!url || !key) throw new Error('Supabase credentials not configured')
  return createClient(url, key)
}

const EXTRACTION_PROMPT = `You are analyzing a feedback conversation about a job match. Extract structured preferences from the conversation.

Return ONLY valid JSON with this exact structure (no markdown, no explanation):
{
  "liked": ["aspect1", "aspect2"],
  "disliked": ["aspect1"],
  "preference_updates": ["Prefer X over Y", "Avoid Z"],
  "score_opinion": "too_high" | "too_low" | "accurate"
}

Rules:
- "liked": specific aspects the user liked about this job/match (0-5 items)
- "disliked": specific aspects the user disliked (0-5 items)
- "preference_updates": actionable scoring adjustments for future matches, phrased as instructions (0-5 items)
- "score_opinion": whether the user thinks the score was too high, too low, or accurate
- If unclear, default score_opinion to "accurate"
- Be specific and concrete, not generic`

interface JobContext {
  title: string
  company_name: string
  resume_fit_score: number | null
  resume_fit_reasoning: string | null
}

export async function POST(request: NextRequest) {
  try {
    const { job_id, messages, job_context } = await request.json() as {
      job_id: string
      messages: { role: 'user' | 'assistant'; content: string }[]
      job_context: JobContext
    }

    if (!job_id || !messages || messages.length === 0) {
      return NextResponse.json({ error: 'Missing job_id or messages' }, { status: 400 })
    }

    // Extract structured preferences from conversation
    const conversationText = messages
      .map(m => `${m.role === 'user' ? 'User' : 'Assistant'}: ${m.content}`)
      .join('\n')

    const contextLine = `Job: ${job_context?.title || 'Unknown'} at ${job_context?.company_name || 'Unknown'} (score: ${job_context?.resume_fit_score ?? '?'}/10)`

    const extractionResult = await callLLM(
      [{ role: 'user', content: `${contextLine}\n\nConversation:\n${conversationText}` }],
      EXTRACTION_PROMPT
    )

    let extracted = null
    try {
      // Strip markdown code fences if present
      const cleaned = extractionResult.replace(/```json\s*/g, '').replace(/```\s*/g, '').trim()
      extracted = JSON.parse(cleaned)
    } catch {
      console.error('Failed to parse extraction result:', extractionResult)
    }

    const db = getSupabase()

    // Save feedback
    const { data: feedback, error: insertError } = await db
      .from('job_feedback')
      .insert({
        job_id,
        messages,
        extracted_preferences: extracted,
      })
      .select('id')
      .single()

    if (insertError) {
      return NextResponse.json({ error: insertError.message }, { status: 500 })
    }

    // Aggregate all preference_updates across all feedback for this user into job_profile
    if (extracted?.preference_updates?.length) {
      const { data: allFeedback } = await db
        .from('job_feedback')
        .select('extracted_preferences')
        .not('extracted_preferences', 'is', null)

      const allPrefs: string[] = []
      for (const fb of allFeedback || []) {
        const prefs = fb.extracted_preferences?.preference_updates
        if (Array.isArray(prefs)) {
          allPrefs.push(...prefs)
        }
      }

      // Deduplicate and join
      const uniquePrefs = [...new Set(allPrefs)]
      const prefsText = uniquePrefs.map((p, i) => `${i + 1}. ${p}`).join('\n')

      await db
        .from('job_profile')
        .update({ feedback_preferences: prefsText })
        .eq('user_id', 'default')
    }

    return NextResponse.json({ success: true, feedback_id: feedback.id })
  } catch (error: unknown) {
    console.error('Feedback save error:', error)
    const message = error instanceof Error ? error.message : 'Unknown error'
    return NextResponse.json({ error: message }, { status: 500 })
  }
}

export async function GET(request: NextRequest) {
  try {
    const jobId = request.nextUrl.searchParams.get('job_id')
    if (!jobId) {
      return NextResponse.json({ error: 'Missing job_id' }, { status: 400 })
    }

    const db = getSupabase()
    const { data, error } = await db
      .from('job_feedback')
      .select('*')
      .eq('job_id', jobId)
      .order('created_at', { ascending: false })

    if (error) {
      return NextResponse.json({ error: error.message }, { status: 500 })
    }

    return NextResponse.json({ feedback: data || [] })
  } catch (error: unknown) {
    console.error('Feedback fetch error:', error)
    const message = error instanceof Error ? error.message : 'Unknown error'
    return NextResponse.json({ error: message }, { status: 500 })
  }
}
