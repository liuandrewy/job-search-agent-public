import OpenAI from 'openai'

const client = new OpenAI({
  apiKey: process.env.LLM_API_KEY,
  baseURL: process.env.LLM_BASE_URL || 'https://generativelanguage.googleapis.com/v1beta/openai/',
})

const model = process.env.LLM_MODEL || 'gemini-2.0-flash'

export interface LLMUsage {
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
}

export async function callLLM(
  messages: { role: 'user' | 'assistant' | 'system'; content: string }[],
  systemPrompt: string
): Promise<string> {
  const response = await client.chat.completions.create({
    model,
    messages: [
      { role: 'system', content: systemPrompt },
      ...messages,
    ],
    temperature: 0.7,
    max_tokens: 1024,
  })

  return response.choices[0]?.message?.content || ''
}

export async function callLLMJson(
  systemPrompt: string,
  userPrompt: string,
  opts?: { temperature?: number; maxTokens?: number; model?: string }
): Promise<{ content: string; usage: LLMUsage | null }> {
  const response = await client.chat.completions.create({
    model: opts?.model || model,
    messages: [
      { role: 'system', content: systemPrompt },
      { role: 'user', content: userPrompt },
    ],
    temperature: opts?.temperature ?? 0.3,
    max_tokens: opts?.maxTokens ?? 2048,
    response_format: { type: 'json_object' },
  })

  const usage: LLMUsage | null = response.usage
    ? {
        prompt_tokens: response.usage.prompt_tokens,
        completion_tokens: response.usage.completion_tokens,
        total_tokens: response.usage.total_tokens,
      }
    : null

  return {
    content: response.choices[0]?.message?.content || '{}',
    usage,
  }
}
