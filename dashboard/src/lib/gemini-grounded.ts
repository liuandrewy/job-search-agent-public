import { GoogleGenerativeAI } from '@google/generative-ai'

const genAI = new GoogleGenerativeAI(process.env.LLM_API_KEY || '')

/**
 * Call Gemini with Google Search grounding enabled.
 * Requires the native SDK — the OpenAI-compatible endpoint doesn't support grounding.
 */
export async function groundedSearch(prompt: string): Promise<string> {
  const model = genAI.getGenerativeModel({
    model: process.env.LLM_MODEL || 'gemini-2.0-flash',
    tools: [{ googleSearch: {} } as never],
  })

  const result = await model.generateContent(prompt)
  return result.response.text()
}
