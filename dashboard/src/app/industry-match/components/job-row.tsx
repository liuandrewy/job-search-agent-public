'use client'

import { MapPin } from 'lucide-react'
import { Job } from '@/lib/types'
import { DualScoreBadge } from '@/components/score-badges'
import { parseReasoning } from '@/lib/resume-match-utils'

interface JobRowProps {
  job: Job
  onClick: () => void
}

export function JobRow({ job, onClick }: JobRowProps) {
  const reasoning = parseReasoning(job.resume_fit_reasoning ?? null)
  const verdict = reasoning?.verdict || null

  return (
    <button
      onClick={onClick}
      className="w-full flex items-center gap-3 px-4 py-2.5 hover:bg-white transition-colors text-left"
    >
      <DualScoreBadge
        fit={job.resume_fit_score ?? 0}
        likelihood={job.resume_likelihood_score ?? null}
        flaggedForRescore={job.flagged_for_rescore === true}
      />

      <div className="flex-1 min-w-0">
        <div className="text-sm font-medium text-gray-900 truncate">{job.title}</div>
        {verdict && (
          <div className="text-xs text-gray-500 truncate mt-0.5">{verdict}</div>
        )}
      </div>

      {job.location && (
        <div className="flex items-center gap-1 text-xs text-gray-400 flex-shrink-0">
          <MapPin size={12} />
          <span className="truncate max-w-[140px]">{job.location}</span>
        </div>
      )}
    </button>
  )
}
