'use client'

const config: Record<string, { label: string; bg: string; text: string }> = {
  strong_match: { label: 'Strong Match', bg: 'bg-emerald-100', text: 'text-emerald-700' },
  match:        { label: 'Match',        bg: 'bg-blue-100',    text: 'text-blue-700' },
  partial:      { label: 'Partial',      bg: 'bg-amber-100',   text: 'text-amber-700' },
  gap:          { label: 'Gap',          bg: 'bg-red-100',     text: 'text-red-700' },
}

interface Props {
  grade: 'strong_match' | 'match' | 'partial' | 'gap'
}

export function GradeBadge({ grade }: Props) {
  const c = config[grade]
  return (
    <span className={`px-2 py-0.5 rounded-full text-xs font-medium inline-block ${c.bg} ${c.text}`}>
      {c.label}
    </span>
  )
}
