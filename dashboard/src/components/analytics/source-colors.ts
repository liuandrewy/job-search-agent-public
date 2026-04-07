export const SOURCE_COLORS: Record<string, { bg: string; text: string; dot: string }> = {
  greenhouse_api:      { bg: 'bg-green-100',  text: 'text-green-700',  dot: 'bg-green-500' },
  google_pse:          { bg: 'bg-blue-100',   text: 'text-blue-700',   dot: 'bg-blue-500' },
  lever_api:           { bg: 'bg-purple-100', text: 'text-purple-700', dot: 'bg-purple-500' },
  ashby_api:           { bg: 'bg-orange-100', text: 'text-orange-700', dot: 'bg-orange-500' },
  builtin:             { bg: 'bg-teal-100',   text: 'text-teal-700',   dot: 'bg-teal-500' },
  wellfound:           { bg: 'bg-pink-100',   text: 'text-pink-700',   dot: 'bg-pink-500' },
  indeed:              { bg: 'bg-indigo-100', text: 'text-indigo-700', dot: 'bg-indigo-500' },
  workday_api:         { bg: 'bg-amber-100',  text: 'text-amber-700',  dot: 'bg-amber-500' },
  smartrecruiters_api: { bg: 'bg-cyan-100',   text: 'text-cyan-700',   dot: 'bg-cyan-500' },
  chiefofstaff_network:{ bg: 'bg-rose-100',   text: 'text-rose-700',   dot: 'bg-rose-500' },
  discovery_sprint:    { bg: 'bg-violet-100', text: 'text-violet-700', dot: 'bg-violet-500' },
  yc_discovered:       { bg: 'bg-yellow-100', text: 'text-yellow-700', dot: 'bg-yellow-500' },
}

export const SOURCE_LABELS: Record<string, string> = {
  greenhouse_api:      'Greenhouse',
  google_pse:          'Google PSE',
  lever_api:           'Lever',
  ashby_api:           'Ashby',
  builtin:             'BuiltIn',
  wellfound:           'Wellfound',
  indeed:              'Indeed',
  workday_api:         'Workday',
  smartrecruiters_api: 'SmartRecruiters',
  chiefofstaff_network:'Chief of Staff',
  discovery_sprint:    'Discovery Sprint',
  yc_discovered:       'YC Discovered',
}

// Maps common mis-capitalizations to canonical source values
const SOURCE_ALIASES: Record<string, string> = {
  greenhouse:      'greenhouse_api',
  lever:           'lever_api',
  ashby:           'ashby_api',
  workday:         'workday_api',
  smartrecruiters: 'smartrecruiters_api',
  manual:          'discovery_sprint',
}

export function normalizeSource(source: string): string {
  const lower = source.toLowerCase().trim()
  if (SOURCE_ALIASES[lower]) return SOURCE_ALIASES[lower]
  if (SOURCE_LABELS[lower]) return lower
  return source
}

export function getSourceLabel(source: string): string {
  const normalized = normalizeSource(source)
  return SOURCE_LABELS[normalized] || source
}

export function getSourceColors(source: string): { bg: string; text: string; dot: string } {
  const normalized = normalizeSource(source)
  return SOURCE_COLORS[normalized] || { bg: 'bg-gray-100', text: 'text-gray-700', dot: 'bg-gray-500' }
}
