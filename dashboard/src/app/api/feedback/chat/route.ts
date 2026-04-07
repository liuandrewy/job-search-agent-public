import { NextRequest, NextResponse } from 'next/server'
import { callLLM } from '@/lib/llm'

interface JobContext {
  title: string
  company_name: string
  location: string | null
  resume_fit_score: number | null
  resume_fit_reasoning: string | null
  resume_skills_gap: string[] | null
  resume_role_fit: number | null
  resume_seniority_fit: number | null
  resume_industry_fit: number | null
  resume_skills_fit: number | null
}

function buildSystemPrompt(job: JobContext): string {
  const dimensions = [
    job.resume_role_fit != null ? `Role Fit: ${job.resume_role_fit}/10` : null,
    job.resume_seniority_fit != null ? `Seniority Fit: ${job.resume_seniority_fit}/10` : null,
    job.resume_industry_fit != null ? `Industry Fit: ${job.resume_industry_fit}/10` : null,
    job.resume_skills_fit != null ? `Skills Fit: ${job.resume_skills_fit}/10` : null,
  ].filter(Boolean).join(', ')

  const skillsGap = job.resume_skills_gap?.length
    ? `Skills Gap: ${job.resume_skills_gap.join('; ')}`
    : 'No skills gaps identified'

  return `You are a career coaching assistant helping a job seeker refine their job search preferences. You are discussing a specific job match.

Job: ${job.title} at ${job.company_name}${job.location ? ` (${job.location})` : ''}
Overall Score: ${job.resume_fit_score ?? 'unscored'}/10
Dimensions: ${dimensions || 'not scored'}
Reasoning: ${job.resume_fit_reasoning || 'none'}
${skillsGap}

Your role:
- Understand the user's reaction to this match (do they agree with the score? what excites or concerns them?)
- Ask follow-up questions to clarify their preferences
- Be conversational and concise (2-3 sentences per response)
- Help them articulate what they like/dislike so we can improve future scoring
- Don't repeat information they already know — get to the insight quickly`
}

export async function POST(request: NextRequest) {
  try {
    const { messages, job } = await request.json() as {
      messages: { role: 'user' | 'assistant'; content: string }[]
      job: JobContext
    }

    if (!messages || !job) {
      return NextResponse.json({ error: 'Missing messages or job context' }, { status: 400 })
    }

    const systemPrompt = buildSystemPrompt(job)
    const reply = await callLLM(messages, systemPrompt)

    return NextResponse.json({ message: reply })
  } catch (error: unknown) {
    console.error('Feedback chat error:', error)
    const message = error instanceof Error ? error.message : 'Unknown error'
    return NextResponse.json({ error: message }, { status: 500 })
  }
}
