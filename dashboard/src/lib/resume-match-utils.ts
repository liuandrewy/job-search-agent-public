import { SkillGap, StructuredReasoning } from './types'

/**
 * Parse structured reasoning from VERDICT/WHY/CONCERNS/PREFERENCES/POSITIONING format.
 * Falls back gracefully for old-format plain-text reasoning.
 */
export function parseReasoning(raw: string | null): StructuredReasoning | null {
  if (!raw) return null

  // Detect new structured format by checking for VERDICT: prefix
  if (raw.startsWith('VERDICT:') || raw.includes('\nVERDICT:')) {
    const sections: Record<string, string> = {}
    const keys = ['VERDICT', 'WHY', 'CONCERNS', 'PREFERENCES', 'POSITIONING']

    for (const key of keys) {
      // Match "KEY: content" up to the next key or end of string
      const pattern = new RegExp(`${key}:\\s*(.+?)(?=\\n(?:${keys.join('|')}):|\$)`, 's')
      const match = raw.match(pattern)
      sections[key.toLowerCase()] = match ? match[1].trim() : ''
    }

    return {
      verdict: sections.verdict || '',
      why: sections.why || '',
      concerns: sections.concerns || '',
      preferences: sections.preferences || '',
      positioning: sections.positioning || '',
    }
  }

  // Old format: single paragraph. Extract what we can.
  // Use the full text as verdict, leave other sections empty.
  return {
    verdict: raw,
    why: '',
    concerns: '',
    preferences: '',
    positioning: '',
  }
}

/**
 * Check if reasoning is in the new structured format.
 */
export function isStructuredReasoning(raw: string | null): boolean {
  if (!raw) return false
  return raw.startsWith('VERDICT:') || raw.includes('\nVERDICT:')
}

/**
 * Normalize skills gap to always return SkillGap objects.
 * Handles both old string[] and new {gap, severity}[] formats.
 */
export function normalizeSkillsGap(raw: unknown): SkillGap[] {
  // Handle JSON string at the top level (double-encoded from DB)
  if (typeof raw === 'string') {
    try {
      raw = JSON.parse(raw)
    } catch {
      return []
    }
  }

  if (!Array.isArray(raw) || raw.length === 0) return []

  return raw.map(item => {
    // Handle JSON-encoded string items (e.g. '{"gap":"...","severity":"positionable"}')
    if (typeof item === 'string') {
      try {
        const parsed = JSON.parse(item)
        if (typeof parsed === 'object' && parsed !== null && 'gap' in parsed) {
          item = parsed
        } else {
          return { gap: item, severity: 'positionable' as const }
        }
      } catch {
        // Plain string gap (old format)
        return { gap: item, severity: 'positionable' as const }
      }
    }
    if (typeof item === 'object' && item !== null && 'gap' in item) {
      const obj = item as { gap: string; severity?: string }
      return {
        gap: obj.gap,
        severity: (obj.severity === 'blocker' || obj.severity === 'positionable' || obj.severity === 'irrelevant')
          ? obj.severity
          : 'positionable',
      }
    }
    // Fallback — stringify but strip JSON noise
    const str = String(item)
    if (str === '[object Object]') return null
    return { gap: str, severity: 'positionable' as const }
  }).filter((g): g is SkillGap => g !== null)
}

/**
 * Get severity styling for a skill gap pill.
 */
export function gapSeverityStyle(severity: SkillGap['severity']): {
  bg: string
  text: string
  border: string
  dot: string
  label: string
} {
  switch (severity) {
    case 'blocker':
      return { bg: 'bg-red-50', text: 'text-red-700', border: 'border-red-200', dot: 'bg-red-500', label: 'Blocker' }
    case 'positionable':
      return { bg: 'bg-amber-50', text: 'text-amber-700', border: 'border-amber-200', dot: 'bg-amber-500', label: 'Positionable' }
    case 'irrelevant':
      return { bg: 'bg-gray-50', text: 'text-gray-500', border: 'border-gray-200', dot: 'bg-gray-400', label: 'Minor' }
  }
}
