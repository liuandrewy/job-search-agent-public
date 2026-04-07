'use client'

import { useMemo } from 'react'
import { Job } from '@/lib/types'
import { getSourceLabel, getSourceColors, normalizeSource } from './source-colors'

interface SourceChipsProps {
  jobs: Job[]
}

export function SourceChips({ jobs }: SourceChipsProps) {
  // Calculate source counts from jobs array
  const sourceCounts = useMemo(() => {
    const counts: Record<string, number> = {}

    for (const job of jobs) {
      if (!job.is_hidden && job.source) {
        const key = normalizeSource(job.source)
        counts[key] = (counts[key] || 0) + 1
      }
    }

    // Sort by count descending
    return Object.entries(counts).sort((a, b) => b[1] - a[1])
  }, [jobs])

  if (sourceCounts.length === 0) {
    return null
  }

  return (
    <div className="flex flex-wrap gap-2 mb-4">
      {sourceCounts.map(([source, count]) => {
        const colors = getSourceColors(source)
        const label = getSourceLabel(source)

        return (
          <div
            key={source}
            className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium ${colors.bg} ${colors.text}`}
          >
            <span className={`w-2 h-2 rounded-full ${colors.dot}`} />
            <span>{label}:</span>
            <span className="font-semibold">{count}</span>
          </div>
        )
      })}
    </div>
  )
}
