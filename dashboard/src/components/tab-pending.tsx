'use client'

import { useState, useMemo } from 'react'
import { Job } from '@/lib/types'
import { ExternalLink, FileText, AlertTriangle, Terminal, ClipboardCheck, ChevronDown, ChevronRight, Filter } from 'lucide-react'
import { formatDistanceToNow } from 'date-fns'

type FailReason = 'title' | 'location' | 'both'
type EnrichmentStatus = 'enrichable' | 'needs_browser' | 'failed' | 'unknown_source'

const BROWSER_SOURCES = new Set(['indeed'])

// Any source with an ATS URL can be enriched via URL-pattern routing.
// Only truly unknown sources (no recognized ATS URL) are "unknown_source".
const ATS_URL_PATTERNS = [
  'greenhouse.io', 'lever.co', 'ashbyhq.com', 'myworkdayjobs.com',
  'smartrecruiters.com', 'builtin.com',
]

function getEnrichmentStatus(job: Job): EnrichmentStatus {
  if (job.enriched_at) return 'failed'
  if (BROWSER_SOURCES.has(job.source)) return 'needs_browser'
  // Check if the job's URL points to a known ATS (works for any source label)
  const url = job.canonical_url || ''
  if (ATS_URL_PATTERNS.some(p => url.includes(p))) return 'enrichable'
  return 'unknown_source'
}

interface ClassifiedJob {
  job: Job
  passes: boolean
  failReason?: FailReason
  enrichmentStatus: EnrichmentStatus
}

interface Props {
  jobs: Job[]
}

function classifyJob(job: Job): ClassifiedJob {
  const passesTitle = job.passes_title_filter === true
  const passesLocation = job.location_bucket === 'austin' || job.location_bucket === 'remote' || job.location_bucket === 'sf_ny'
  const enrichmentStatus = getEnrichmentStatus(job)

  if (passesTitle && passesLocation) {
    return { job, passes: true, enrichmentStatus }
  }

  let failReason: FailReason
  if (!passesTitle && !passesLocation) failReason = 'both'
  else if (!passesTitle) failReason = 'title'
  else failReason = 'location'

  return { job, passes: false, failReason, enrichmentStatus }
}

export function TabPending({ jobs }: Props) {
  const [copied, setCopied] = useState<string | null>(null)
  const [failsExpanded, setFailsExpanded] = useState(false)

  const classified = useMemo(() => jobs.map(classifyJob), [jobs])
  const passing = useMemo(() => classified.filter(c => c.passes), [classified])
  const failing = useMemo(() => classified.filter(c => !c.passes), [classified])

  const failTitle = useMemo(() => failing.filter(c => c.failReason === 'title').length, [failing])
  const failLocation = useMemo(() => failing.filter(c => c.failReason === 'location').length, [failing])
  const failBoth = useMemo(() => failing.filter(c => c.failReason === 'both').length, [failing])

  const passingJobs = useMemo(() => passing.map(c => c.job), [passing])
  const passingHasSnippet = useMemo(() => passing.filter(c => c.job.description_snippet), [passing])
  const passingNoDesc = useMemo(() => passing.filter(c => !c.job.description_snippet), [passing])

  const enrichmentCounts = useMemo(() => ({
    enrichable: passing.filter(c => c.enrichmentStatus === 'enrichable').length,
    needsBrowser: passing.filter(c => c.enrichmentStatus === 'needs_browser').length,
    failed: passing.filter(c => c.enrichmentStatus === 'failed').length,
    unknownSource: passing.filter(c => c.enrichmentStatus === 'unknown_source').length,
  }), [passing])

  const enrichmentStatusMap = useMemo(() =>
    Object.fromEntries(classified.map(c => [c.job.id, c.enrichmentStatus])),
    [classified]
  )

  const failureReasonMap = useMemo(() =>
    Object.fromEntries(classified.map(c => [c.job.id, c.job.enrichment_failure_reason])),
    [classified]
  )

  function copyValidateCli(model: 'sonnet' | 'haiku') {
    const base = `cd "<your-project-path>"`
    const instruction = `"Read prompts/validate_jobs.md and execute every instruction in it."`
    const cmd = `${base}; claude --model ${model} ${instruction}`
    navigator.clipboard.writeText(cmd)
    setCopied(model)
    setTimeout(() => setCopied(null), 3000)
  }

  if (jobs.length === 0) {
    return (
      <div className="bg-white rounded-lg border p-8 text-center">
        <div className="text-gray-400 text-4xl mb-4">&#9989;</div>
        <h2 className="text-lg font-semibold text-gray-700 mb-2">All caught up!</h2>
        <p className="text-gray-500 text-sm">No jobs pending enrichment.</p>
      </div>
    )
  }

  // Proportional bar widths
  const total = jobs.length
  const pctPass = (passingJobs.length / total) * 100
  const pctTitle = (failTitle / total) * 100
  const pctLoc = (failLocation / total) * 100
  const pctBoth = (failBoth / total) * 100

  return (
    <div className="space-y-4">
      {/* Stats funnel banner */}
      <div className="bg-white rounded-lg border p-4">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
          <span className="text-gray-600 font-medium">Total pending: {total}</span>
          <span className="text-gray-300">|</span>
          <span className="text-green-700 font-semibold">Passes filters: {passingJobs.length}</span>
          <span className="text-gray-300">|</span>
          <span className="text-gray-500">
            Deprioritized: {failing.length}
            <span className="text-xs ml-1 text-gray-400">
              ({failTitle} title, {failLocation} loc, {failBoth} both)
            </span>
          </span>
        </div>
        {/* Enrichment status breakdown */}
        {passingJobs.length > 0 && (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs mt-1.5">
            <span className="text-gray-400 font-medium">Enrichment status:</span>
            {enrichmentCounts.enrichable > 0 && (
              <span className="flex items-center gap-1">
                <span className="w-1.5 h-1.5 rounded-full bg-green-500 inline-block" />
                <span className="text-green-700 font-medium">{enrichmentCounts.enrichable} enrichable</span>
              </span>
            )}
            {enrichmentCounts.needsBrowser > 0 && (
              <span className="flex items-center gap-1">
                <span className="w-1.5 h-1.5 rounded-full bg-amber-500 inline-block" />
                <span className="text-amber-700 font-medium">{enrichmentCounts.needsBrowser} needs browser</span>
              </span>
            )}
            {enrichmentCounts.failed > 0 && (
              <span className="flex items-center gap-1">
                <span className="w-1.5 h-1.5 rounded-full bg-red-500 inline-block" />
                <span className="text-red-700 font-medium">{enrichmentCounts.failed} failed</span>
              </span>
            )}
            {enrichmentCounts.unknownSource > 0 && (
              <span className="flex items-center gap-1">
                <span className="w-1.5 h-1.5 rounded-full bg-gray-400 inline-block" />
                <span className="text-gray-600 font-medium">{enrichmentCounts.unknownSource} unknown source</span>
              </span>
            )}
          </div>
        )}
        {/* Proportional color bar */}
        <div className="mt-2 h-2 rounded-full overflow-hidden flex bg-gray-100">
          {pctPass > 0 && <div className="bg-green-500" style={{ width: `${pctPass}%` }} />}
          {pctTitle > 0 && <div className="bg-amber-400" style={{ width: `${pctTitle}%` }} />}
          {pctLoc > 0 && <div className="bg-orange-400" style={{ width: `${pctLoc}%` }} />}
          {pctBoth > 0 && <div className="bg-gray-300" style={{ width: `${pctBoth}%` }} />}
        </div>
        <div className="mt-1.5 flex gap-4 text-xs text-gray-400">
          <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-green-500 inline-block" /> passes</span>
          <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-amber-400 inline-block" /> fails title</span>
          <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-orange-400 inline-block" /> fails location</span>
          <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-gray-300 inline-block" /> fails both</span>
        </div>
      </div>

      {/* Top section: Passes Filters */}
      {passingJobs.length > 0 && (
        <div>
          <div className="flex items-center justify-between mb-2">
            <h3 className="text-sm font-semibold text-green-700 flex items-center gap-2">
              <Filter size={14} className="text-green-600" />
              Passes Filters ({passingJobs.length})
            </h3>
            <div className="flex items-center gap-2">
              <div className="flex items-center gap-1">
                <button
                  onClick={() => copyValidateCli('sonnet')}
                  disabled={passingJobs.length === 0}
                  className="flex items-center gap-1.5 px-3 py-1.5 text-sm rounded-l-md border bg-white text-gray-700 border-gray-300 hover:bg-gray-50 font-medium disabled:opacity-40 disabled:cursor-not-allowed"
                >
                  {copied === 'sonnet' ? <ClipboardCheck size={14} className="text-green-600" /> : <Terminal size={14} />}
                  {copied === 'sonnet' ? 'Copied!' : 'Validate (Sonnet)'}
                </button>
                <button
                  onClick={() => copyValidateCli('haiku')}
                  disabled={passingJobs.length === 0}
                  className="flex items-center gap-1.5 px-2.5 py-1.5 text-sm rounded-r-md border border-l-0 bg-white text-gray-500 border-gray-300 hover:bg-gray-50 font-medium disabled:opacity-40 disabled:cursor-not-allowed"
                >
                  {copied === 'haiku' ? <ClipboardCheck size={14} className="text-green-600" /> : null}
                  {copied === 'haiku' ? 'Copied!' : 'Haiku'}
                </button>
              </div>
            </div>
          </div>

          {passingHasSnippet.length > 0 && (
            <div className="mb-3">
              <h4 className="text-xs font-medium text-gray-500 mb-1 flex items-center gap-1.5">
                <FileText size={12} className="text-amber-500" />
                Has Snippet ({passingHasSnippet.length})
              </h4>
              <PendingTable jobs={passingHasSnippet.map(c => c.job)} enrichmentStatuses={enrichmentStatusMap} failureReasons={failureReasonMap} />
            </div>
          )}

          {passingNoDesc.length > 0 && (
            <div>
              <h4 className="text-xs font-medium text-gray-500 mb-1 flex items-center gap-1.5">
                <AlertTriangle size={12} className="text-red-400" />
                No Description ({passingNoDesc.length})
              </h4>
              <PendingTable jobs={passingNoDesc.map(c => c.job)} enrichmentStatuses={enrichmentStatusMap} failureReasons={failureReasonMap} />
            </div>
          )}
        </div>
      )}

      {passingJobs.length === 0 && (
        <div className="bg-gray-50 rounded-lg border border-dashed p-6 text-center">
          <p className="text-sm text-gray-500">No pending jobs pass current filters. All {failing.length} jobs are deprioritized.</p>
        </div>
      )}

      {/* Bottom section: Fails Filters (collapsible) */}
      {failing.length > 0 && (
        <div>
          <button
            onClick={() => setFailsExpanded(!failsExpanded)}
            className="flex items-center gap-2 text-sm font-semibold text-gray-500 hover:text-gray-700 mb-2"
          >
            {failsExpanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
            Fails Filters ({failing.length})
          </button>

          {failsExpanded && (
            <PendingTable
              jobs={failing.map(c => c.job)}
              showFilterColumns
              failReasons={Object.fromEntries(failing.map(c => [c.job.id, c.failReason!]))}
              enrichmentStatuses={enrichmentStatusMap}
              failureReasons={failureReasonMap}
            />
          )}
        </div>
      )}
    </div>
  )
}

function PendingTable({ jobs, showFilterColumns, failReasons, enrichmentStatuses, failureReasons }: {
  jobs: Job[]
  showFilterColumns?: boolean
  failReasons?: Record<string, FailReason>
  enrichmentStatuses?: Record<string, EnrichmentStatus>
  failureReasons?: Record<string, string | null>
}) {
  return (
    <div className="bg-white rounded-lg border overflow-hidden">
      <table className="min-w-full divide-y divide-gray-200">
        <thead className="bg-gray-50">
          <tr>
            <th className="px-3 py-2 text-left text-xs font-medium text-gray-500 uppercase">Company</th>
            <th className="px-3 py-2 text-left text-xs font-medium text-gray-500 uppercase">Title</th>
            <th className="px-3 py-2 text-left text-xs font-medium text-gray-500 uppercase hidden md:table-cell">Location</th>
            {showFilterColumns && (
              <th className="px-3 py-2 text-left text-xs font-medium text-gray-500 uppercase hidden md:table-cell">Fail Reason</th>
            )}
            <th className="px-3 py-2 text-left text-xs font-medium text-gray-500 uppercase hidden md:table-cell">Source</th>
            <th className="px-3 py-2 text-left text-xs font-medium text-gray-500 uppercase hidden md:table-cell">Enrich Status</th>
            <th className="px-3 py-2 text-left text-xs font-medium text-gray-500 uppercase">First Seen</th>
            <th className="px-3 py-2 text-left text-xs font-medium text-gray-500 uppercase w-10">Link</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-100">
          {jobs.slice(0, 100).map(job => (
            <tr key={job.id} className="hover:bg-gray-50">
              <td className="px-3 py-2 text-sm text-gray-700">{job.company_name}</td>
              <td className="px-3 py-2 text-sm font-medium text-gray-900">{job.title}</td>
              <td className="px-3 py-2 text-sm text-gray-500 hidden md:table-cell">{job.location_normalized || job.location || '-'}</td>
              {showFilterColumns && failReasons && (
                <td className="px-3 py-2 text-xs hidden md:table-cell">
                  <FailReasonBadge reason={failReasons[job.id]} />
                </td>
              )}
              <td className="px-3 py-2 text-sm text-gray-500 hidden md:table-cell">{job.source}</td>
              <td className="px-3 py-2 text-xs hidden md:table-cell">
                {enrichmentStatuses && <EnrichmentStatusBadge status={enrichmentStatuses[job.id]} reason={failureReasons?.[job.id]} />}
              </td>
              <td className="px-3 py-2 text-xs text-gray-400">
                {formatDistanceToNow(new Date(job.first_seen_at), { addSuffix: true })}
              </td>
              <td className="px-3 py-2">
                <a
                  href={job.canonical_url?.startsWith('http') ? job.canonical_url : `https://${job.canonical_url}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-blue-600 hover:text-blue-800"
                >
                  <ExternalLink size={14} />
                </a>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {jobs.length > 100 && (
        <div className="px-3 py-2 text-xs text-gray-400 bg-gray-50 border-t">
          Showing 100 of {jobs.length} jobs
        </div>
      )}
    </div>
  )
}

function EnrichmentStatusBadge({ status, reason }: { status: EnrichmentStatus; reason?: string | null }) {
  const config: Record<EnrichmentStatus, { style: string; label: string }> = {
    enrichable: { style: 'bg-green-50 text-green-700 border-green-200', label: 'Enrichable' },
    needs_browser: { style: 'bg-amber-50 text-amber-700 border-amber-200', label: 'Browser' },
    failed: { style: 'bg-red-50 text-red-700 border-red-200', label: 'Failed' },
    unknown_source: { style: 'bg-gray-100 text-gray-600 border-gray-200', label: 'Unknown' },
  }
  const { style, label } = config[status]
  const tooltip = status === 'failed' && reason ? reason : undefined
  return (
    <span
      className={`inline-block px-1.5 py-0.5 rounded text-xs border ${style} ${tooltip ? 'cursor-help' : ''}`}
      title={tooltip}
    >
      {label}
    </span>
  )
}

function FailReasonBadge({ reason }: { reason: FailReason }) {
  const styles: Record<FailReason, string> = {
    title: 'bg-amber-50 text-amber-700 border-amber-200',
    location: 'bg-orange-50 text-orange-700 border-orange-200',
    both: 'bg-gray-100 text-gray-600 border-gray-200',
  }
  const labels: Record<FailReason, string> = {
    title: 'Title',
    location: 'Location',
    both: 'Title + Location',
  }
  return (
    <span className={`inline-block px-1.5 py-0.5 rounded text-xs border ${styles[reason]}`}>
      {labels[reason]}
    </span>
  )
}
