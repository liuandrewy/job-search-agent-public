'use client'

import { useState } from 'react'
import { Job } from '@/lib/types'
import { JobActions } from './job-actions'
import { CompanyModal } from './company-modal'
import { JobDetailModal } from './job-detail-modal'
import { formatDistanceToNow } from 'date-fns'
import { ExternalLink, EyeOff, Eye, Building2, ChevronUp, ChevronDown, Star } from 'lucide-react'
import { getSourceLabel, getSourceColors } from './analytics/source-colors'

// Format salary in compact form (e.g., "$120k-150k")
function formatSalary(job: Job): string | null {
  if (job.salary_text) {
    return job.salary_text
  }

  if (job.salary_min || job.salary_max) {
    const formatK = (n: number) => {
      if (n >= 1000) return `${Math.round(n / 1000)}k`
      return n.toString()
    }

    const currency = job.salary_currency === 'USD' ? '$' : (job.salary_currency || '$')

    if (job.salary_min && job.salary_max) {
      return `${currency}${formatK(job.salary_min)}-${formatK(job.salary_max)}`
    } else if (job.salary_min) {
      return `${currency}${formatK(job.salary_min)}+`
    } else if (job.salary_max) {
      return `Up to ${currency}${formatK(job.salary_max)}`
    }
  }

  return null
}


function TrackBadge({ track }: { track: string | null | undefined }) {
  if (!track) return null
  if (track === 'strategy_ops') {
    return (
      <span className="inline-flex items-center px-1.5 py-0.5 rounded text-xs font-medium bg-blue-100 text-blue-700">
        S&O
      </span>
    )
  }
  if (track === 'pm_agent_builder') {
    return (
      <span className="inline-flex items-center px-1.5 py-0.5 rounded text-xs font-medium bg-purple-100 text-purple-700">
        PM/AI
      </span>
    )
  }
  return null
}

function LocationBucketBadge({ bucket }: { bucket: string | null | undefined }) {
  if (bucket === 'austin') {
    return (
      <span className="inline-flex items-center px-1.5 py-0.5 rounded text-xs font-medium bg-orange-100 text-orange-700">
        Austin
      </span>
    )
  }
  if (bucket === 'remote') {
    return (
      <span className="inline-flex items-center px-1.5 py-0.5 rounded text-xs font-medium bg-green-100 text-green-700">
        Remote
      </span>
    )
  }
  if (bucket === 'sf_ny') {
    return (
      <span className="inline-flex items-center px-1.5 py-0.5 rounded text-xs font-medium bg-amber-100 text-amber-700">
        SF/NY
      </span>
    )
  }
  if (bucket === 'seattle') {
    return (
      <span className="inline-flex items-center px-1.5 py-0.5 rounded text-xs font-medium bg-teal-100 text-teal-700">
        Seattle
      </span>
    )
  }
  return null
}

function SourceBadge({ source }: { source: string | null | undefined }) {
  if (!source) {
    return <span className="text-sm text-gray-400">—</span>
  }

  const colors = getSourceColors(source)
  const label = getSourceLabel(source)

  return (
    <span className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-medium ${colors.bg} ${colors.text}`}>
      {label}
    </span>
  )
}

function ScoreBadge({ job }: { job: Job }) {
  // No role_tier = didn't pass title filters
  if (!job.role_tier) {
    return (
      <span className="inline-flex items-center px-2 py-0.5 rounded text-xs font-medium bg-gray-100 text-gray-400">
        Excluded
      </span>
    )
  }

  // Has role_tier but no score = not yet scored
  if (job.resume_fit_score == null) {
    return (
      <span className="inline-flex items-center px-2 py-0.5 rounded text-xs font-medium bg-gray-50 text-gray-400 border border-gray-200">
        Not Scored
      </span>
    )
  }

  // Scored — show Pass/Fail (>= 6 = pass)
  const score = job.resume_fit_score
  const pass = score >= 6

  return (
    <span
      className={`inline-flex items-center gap-1 px-2 py-0.5 rounded text-xs font-semibold ${
        pass ? 'bg-emerald-100 text-emerald-800' : 'bg-red-100 text-red-700'
      }`}
      title={`Score ${score}${job.resume_fit_reasoning ? ` — ${job.resume_fit_reasoning}` : ''}`}
    >
      {pass ? <Star size={12} fill="currentColor" /> : null}
      {pass ? 'Pass' : 'Fail'}
    </span>
  )
}

function SortIcon({ column, activeColumn, direction }: {
  column: string
  activeColumn: string | null
  direction: 'asc' | 'desc' | null
}) {
  const isActive = column === activeColumn
  return (
    <span className="inline-flex flex-col ml-0.5 -space-y-1">
      <ChevronUp
        size={14}
        className={isActive && direction === 'asc' ? 'text-blue-600' : 'text-gray-300'}
        strokeWidth={2.5}
      />
      <ChevronDown
        size={14}
        className={isActive && direction === 'desc' ? 'text-blue-600' : 'text-gray-300'}
        strokeWidth={2.5}
      />
    </span>
  )
}

interface JobsTableProps {
  jobs: Job[]
  coverageMap: Record<string, number>
  onToggleHidden: (jobId: string, hidden: boolean) => void
  onTrack: (jobId: string, stage: string | null, appId: string | null) => void
  onHide: (jobId: string) => void
  onRescore: (jobId: string) => void
  sortColumn: string | null
  sortDirection: 'asc' | 'desc' | null
  onSort: (column: string) => void
}

function coverageColor(coverage: number): string {
  if (coverage >= 80) return 'text-emerald-600'
  if (coverage >= 60) return 'text-amber-600'
  return 'text-red-500'
}

export function JobsTable({
  jobs, coverageMap, onToggleHidden, onTrack, onHide, onRescore,
  sortColumn, sortDirection, onSort,
}: JobsTableProps) {
  const [selectedJob, setSelectedJob] = useState<Job | null>(null)
  const [selectedCompany, setSelectedCompany] = useState<{ id: string | null; name: string } | null>(null)

  if (jobs.length === 0) {
    return (
      <div className="bg-white rounded-lg p-8 text-center text-gray-500">
        No jobs found matching your filters.
      </div>
    )
  }

  return (
    <div className="bg-white rounded-lg shadow overflow-x-auto">
      <table className="min-w-full divide-y divide-gray-200">
        <thead className="bg-gray-50">
          <tr>
            <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
              <button onClick={() => onSort('title')} className="flex items-center hover:text-gray-700">
                Title
                <SortIcon column="title" activeColumn={sortColumn} direction={sortDirection} />
              </button>
            </th>
            <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
              <button onClick={() => onSort('company_name')} className="flex items-center hover:text-gray-700">
                Company
                <SortIcon column="company_name" activeColumn={sortColumn} direction={sortDirection} />
              </button>
            </th>
            <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider hidden sm:table-cell">
              <button onClick={() => onSort('location')} className="flex items-center hover:text-gray-700">
                Location
                <SortIcon column="location" activeColumn={sortColumn} direction={sortDirection} />
              </button>
            </th>
            <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider hidden sm:table-cell">
              <button onClick={() => onSort('resume_fit_score')} className="flex items-center hover:text-gray-700">
                Triage
                <SortIcon column="resume_fit_score" activeColumn={sortColumn} direction={sortDirection} />
              </button>
            </th>
            <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider hidden lg:table-cell">
              <button onClick={() => onSort('coverage')} className="flex items-center hover:text-gray-700">
                Coverage
                <SortIcon column="coverage" activeColumn={sortColumn} direction={sortDirection} />
              </button>
            </th>
            <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider hidden sm:table-cell">
              <button onClick={() => onSort('source')} className="flex items-center hover:text-gray-700">
                Source
                <SortIcon column="source" activeColumn={sortColumn} direction={sortDirection} />
              </button>
            </th>
            <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider hidden md:table-cell">
              <button onClick={() => onSort('posted_at')} className="flex items-center hover:text-gray-700">
                Posted
                <SortIcon column="posted_at" activeColumn={sortColumn} direction={sortDirection} />
              </button>
            </th>
            <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider hidden md:table-cell">
              <button onClick={() => onSort('first_seen_at')} className="flex items-center hover:text-gray-700">
                Added
                <SortIcon column="first_seen_at" activeColumn={sortColumn} direction={sortDirection} />
              </button>
            </th>
            <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
              Actions
            </th>
          </tr>
        </thead>
        <tbody className="bg-white divide-y divide-gray-200">
          {jobs.map((job) => (
            <tr
              key={job.id}
              className={`hover:bg-gray-50 cursor-pointer ${job.is_applied ? 'bg-green-50' : ''} ${job.is_hidden ? 'opacity-50' : ''}`}
              onClick={() => setSelectedJob(job)}
            >
                <td className="px-4 py-4 max-w-xs">
                  <div className="text-sm font-medium text-gray-900 truncate">
                    {job.title}
                  </div>
                </td>
                <td className="px-4 py-4" onClick={(e) => e.stopPropagation()}>
                  {job.company_id ? (
                    <button
                      onClick={() => setSelectedCompany({ id: job.company_id, name: job.companies?.name || job.company_name || 'Unknown' })}
                      className="text-sm text-blue-600 hover:text-blue-800 hover:underline flex items-center gap-1 font-medium"
                    >
                      <Building2 size={14} className="text-blue-400" />
                      {job.companies?.name || job.company_name || 'Unknown'}
                    </button>
                  ) : (
                    <div className="text-sm text-gray-700">{job.company_name || 'Unknown'}</div>
                  )}
                </td>
                <td className="px-4 py-4 hidden sm:table-cell">
                  <div className="text-sm text-gray-500">
                    {job.location_normalized || job.location || '-'}
                  </div>
                  {job.location_bucket && (
                    <div className="mt-0.5">
                      <LocationBucketBadge bucket={job.location_bucket} />
                    </div>
                  )}
                </td>
                <td className="px-4 py-4 hidden sm:table-cell">
                  <ScoreBadge job={job} />
                </td>
                <td className="px-4 py-4 hidden lg:table-cell">
                  {coverageMap[job.id] !== undefined ? (
                    <span className={`text-sm font-medium ${coverageColor(coverageMap[job.id])}`}>
                      {coverageMap[job.id]}%
                    </span>
                  ) : (
                    <span className="text-sm text-gray-400">---</span>
                  )}
                </td>
                <td className="px-4 py-4 hidden sm:table-cell">
                  <SourceBadge source={job.source} />
                </td>
                <td className="px-4 py-4 hidden md:table-cell">
                  <div className="text-sm text-gray-500">
                    {job.posted_at
                      ? formatDistanceToNow(new Date(job.posted_at), { addSuffix: true })
                      : formatDistanceToNow(new Date(job.first_seen_at), { addSuffix: true })}
                  </div>
                </td>
                <td className="px-4 py-4 hidden md:table-cell">
                  <div className="text-sm text-gray-500">
                    {formatDistanceToNow(new Date(job.first_seen_at), { addSuffix: true })}
                  </div>
                </td>
                <td className="px-4 py-4">
                  <div className="flex items-center gap-2" onClick={(e) => e.stopPropagation()}>
                    <JobActions
                      jobId={job.id}
                      applicationId={job.application_id}
                      companyName={job.companies?.name || job.company_name || 'Unknown'}
                      roleTitle={job.title}
                      applyUrl={job.canonical_url}
                      stage={job.application_stage}
                      flaggedForRescore={job.flagged_for_rescore === true}
                      onTrack={onTrack}
                      onHide={onHide}
                      onRescore={onRescore}
                    />
                    <a
                      href={job.canonical_url?.startsWith('http') ? job.canonical_url : `https://${job.canonical_url}`}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-blue-600 hover:text-blue-800"
                      title="View Job"
                    >
                      <ExternalLink size={18} />
                    </a>
                    <button
                      onClick={() => onToggleHidden(job.id, !job.is_hidden)}
                      className="text-gray-400 hover:text-gray-600"
                      title={job.is_hidden ? 'Show' : 'Hide'}
                    >
                      {job.is_hidden ? <Eye size={18} /> : <EyeOff size={18} />}
                    </button>
                  </div>
                </td>
              </tr>
          ))}
        </tbody>
      </table>

      {/* Company Bio Modal */}
      <CompanyModal
        companyId={selectedCompany?.id || null}
        companyName={selectedCompany?.name || ''}
        isOpen={selectedCompany !== null}
        onClose={() => setSelectedCompany(null)}
      />

      {/* Job Detail Modal */}
      <JobDetailModal
        job={selectedJob}
        isOpen={selectedJob !== null}
        onClose={() => setSelectedJob(null)}
        onJobTracked={onTrack}
        onJobHidden={onHide}
      />
    </div>
  )
}
