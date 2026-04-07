'use client'

import { ChevronDown, ChevronRight } from 'lucide-react'
import { Job } from '@/lib/types'
import { CompanyClassification } from '@/lib/industry-classification'
import { JobRow } from './job-row'

interface CompanyRowProps {
  companyName: string
  classification: CompanyClassification
  jobs: Job[]
  isExpanded: boolean
  onToggle: () => void
  onSelectJob: (job: Job) => void
}

export function CompanyRow({ companyName, classification, jobs, isExpanded, onToggle, onSelectJob }: CompanyRowProps) {
  const scores = jobs.map(j => j.resume_fit_score ?? 0)
  const bestScore = Math.max(...scores)
  const worstScore = Math.min(...scores)
  const scoreRange = bestScore === worstScore ? `${bestScore}` : `${worstScore}–${bestScore}`

  return (
    <div className="border border-gray-200 rounded-lg overflow-hidden">
      <button
        onClick={onToggle}
        className="w-full flex items-center gap-3 px-4 py-3 hover:bg-gray-50 transition-colors text-left"
      >
        {isExpanded ? (
          <ChevronDown size={16} className="text-gray-400 flex-shrink-0" />
        ) : (
          <ChevronRight size={16} className="text-gray-400 flex-shrink-0" />
        )}

        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2">
            <span className="font-semibold text-gray-900">{companyName}</span>
            <span className="text-xs text-gray-500 truncate">{classification.description}</span>
          </div>
        </div>

        <div className="flex items-center gap-4 flex-shrink-0">
          <span className="text-sm text-gray-500">
            {jobs.length} {jobs.length === 1 ? 'job' : 'jobs'}
          </span>
          <span className={`inline-flex items-center justify-center px-2 py-0.5 rounded-full text-xs font-bold ${
            bestScore >= 9 ? 'bg-emerald-100 text-emerald-800' :
            bestScore >= 7 ? 'bg-blue-100 text-blue-800' :
            'bg-yellow-100 text-yellow-800'
          }`}>
            {scoreRange}
          </span>
        </div>
      </button>

      {isExpanded && (
        <div className="border-t border-gray-100 bg-gray-50/50 divide-y divide-gray-100">
          {jobs.map(job => (
            <JobRow key={job.id} job={job} onClick={() => onSelectJob(job)} />
          ))}
        </div>
      )}
    </div>
  )
}
