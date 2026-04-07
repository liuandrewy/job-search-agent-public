'use client'

import { useState, useRef, useEffect } from 'react'
import { Job, JdRequirement, RequirementMatch, RequirementGrade, JudgeReview } from '@/lib/types'
import { GradeBadge } from './grade-badge'
import { JobActions } from '@/components/job-actions'
import { ChevronDown, ChevronRight, Terminal, ClipboardCheck, AlertTriangle, Info, ExternalLink } from 'lucide-react'

interface Props {
  job: Job
  requirements: JdRequirement[]
  matches: RequirementMatch[]
  judgeReview?: JudgeReview | null
  onOpenModal?: (job: Job) => void
  travelPercent?: number | null
  applicationId?: string | null
  stage?: string | null
  onTrack?: (jobId: string, stage: string | null, appId: string | null) => void
  onHide?: (jobId: string) => void
}

function computeCoverage(match: RequirementMatch): number {
  const total = match.strong_match_count + match.match_count + match.partial_count + match.gap_count
  if (total === 0) return 0
  const raw = (match.strong_match_count * 1.0 + match.match_count * 0.75 + match.partial_count * 0.4) / total * 100
  return Math.max(0, Math.min(100, Math.round(raw)))
}

export function RequirementDetail({ job, requirements, matches, judgeReview, onOpenModal, travelPercent, applicationId, stage, onTrack, onHide }: Props) {
  const [activeModel, setActiveModel] = useState<string>(matches[0]?.model ?? '')
  const [viewMode, setViewMode] = useState<'grouped' | 'comparison'>('grouped')
  const [strengthsExpanded, setStrengthsExpanded] = useState(false)
  const [cliOpen, setCliOpen] = useState(false)
  const [copied, setCopied] = useState<string | null>(null)
  const [expandedRows, setExpandedRows] = useState<Set<number>>(new Set())
  const dropdownRef = useRef<HTMLDivElement>(null)

  // Reset active model tab when job changes or matches update (lazy-load)
  useEffect(() => {
    if (matches.length > 0) {
      setActiveModel(matches[0].model)
    }
  }, [job.id, matches])

  useEffect(() => {
    function handleClickOutside(e: MouseEvent) {
      if (dropdownRef.current && !dropdownRef.current.contains(e.target as Node)) {
        setCliOpen(false)
      }
    }
    document.addEventListener('mousedown', handleClickOutside)
    return () => document.removeEventListener('mousedown', handleClickOutside)
  }, [])

  if (matches.length === 0) {
    return (
      <div className="bg-white rounded-lg border p-6 space-y-4">
        <div className="flex items-center gap-2">
          <div className="flex items-center gap-2 mr-auto">
            <h2 className="text-xl font-bold">{job.title}</h2>
            <span className="text-gray-500">{job.company_name}</span>
          </div>
          {onTrack && (
            <JobActions
              jobId={job.id}
              applicationId={applicationId ?? null}
              companyName={job.company_name || 'Unknown'}
              roleTitle={job.title}
              applyUrl={job.canonical_url}
              stage={stage}
              onTrack={onTrack}
              onHide={onHide ? () => onHide(job.id) : undefined}
            />
          )}
          <button
            onClick={() => onOpenModal?.(job)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm font-medium rounded-md border border-gray-300 bg-white text-gray-700 hover:bg-gray-50 transition-colors"
            title="View full job details"
          >
            <Info size={14} />
            Details
          </button>
          {job.canonical_url && (
            <a
              href={job.canonical_url.startsWith('http') ? job.canonical_url : `https://${job.canonical_url}`}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm font-medium rounded-md bg-gray-900 text-white hover:bg-gray-700 transition-colors"
            >
              <ExternalLink size={14} />
              Posting
            </a>
          )}
        </div>
        <div className="text-center text-gray-500 py-4">
          No requirement matches yet
        </div>
      </div>
    )
  }

  const activeMatch = matches.find(m => m.model === activeModel) || matches[0]
  const coverage = computeCoverage(activeMatch)
  const resumeScore = job.resume_fit_score

  function scoreColor(val: number, threshold: [number, number] = [80, 60]) {
    if (val >= threshold[0]) return 'text-emerald-600'
    if (val >= threshold[1]) return 'text-amber-600'
    return 'text-red-600'
  }

  function copyToClipboard(key: string, text: string) {
    navigator.clipboard.writeText(text)
    setCopied(key)
    setTimeout(() => setCopied(null), 2000)
  }

  function toggleRow(reqId: number) {
    setExpandedRows(prev => {
      const next = new Set(prev)
      if (next.has(reqId)) next.delete(reqId)
      else next.add(reqId)
      return next
    })
  }

  // Build grade map for activeMatch (grades may be undefined during lazy-load)
  const gradeMap = new Map<number, RequirementGrade>()
  for (const g of (activeMatch.grades ?? [])) {
    gradeMap.set(g.requirement_id, g)
  }

  // Categorize requirements by grade
  const strengths: { req: JdRequirement; grade: RequirementGrade }[] = []
  const partials: { req: JdRequirement; grade: RequirementGrade }[] = []
  const gaps: { req: JdRequirement; grade: RequirementGrade }[] = []

  for (const req of requirements) {
    const grade = gradeMap.get(req.id)
    if (!grade) continue
    if (grade.grade === 'strong_match' || grade.grade === 'match') {
      strengths.push({ req, grade })
    } else if (grade.grade === 'partial') {
      partials.push({ req, grade })
    } else if (grade.grade === 'gap') {
      gaps.push({ req, grade })
    }
  }

  // Stacked bar data
  const total = activeMatch.strong_match_count + activeMatch.match_count + activeMatch.partial_count + activeMatch.gap_count
  const segments = [
    { key: 'strong_match', count: activeMatch.strong_match_count, color: 'bg-emerald-500', dot: 'bg-emerald-500', label: 'Strong Match' },
    { key: 'match', count: activeMatch.match_count, color: 'bg-blue-500', dot: 'bg-blue-500', label: 'Match' },
    { key: 'partial', count: activeMatch.partial_count, color: 'bg-amber-500', dot: 'bg-amber-500', label: 'Partial' },
    { key: 'gap', count: activeMatch.gap_count, color: 'bg-red-500', dot: 'bg-red-500', label: 'Gap' },
  ]

  const showDeltaWarning = resumeScore !== null && coverage < (resumeScore * 10 - 20)

  const matchedModels = new Set(matches.map(m => m.model))

  const base = `cd "<your-project-path>"`
  const cliOptions = [
    { key: 'extract', label: 'Extract', cmd: `${base}; claude --model sonnet "Read prompts/jd_requirement_match.md and run EXTRACT mode. JOB_ID='${job.id}'"` },
    { key: 'sonnet', label: 'Grade: Sonnet', cmd: `${base}; claude --model sonnet "Read prompts/jd_requirement_match.md and run GRADE mode. JOB_ID='${job.id}' MODEL='sonnet'"` },
    { key: 'both', label: 'Extract + Grade', cmd: `${base}; claude --model sonnet "Read prompts/jd_requirement_match.md and run EXTRACT mode then GRADE mode. JOB_ID='${job.id}' MODEL='sonnet'"` },
  ]

  function renderStackedBar(match: RequirementMatch, label?: string) {
    const t = match.strong_match_count + match.match_count + match.partial_count + match.gap_count
    if (t === 0) return null
    const segs = [
      { count: match.strong_match_count, color: 'bg-emerald-500' },
      { count: match.match_count, color: 'bg-blue-500' },
      { count: match.partial_count, color: 'bg-amber-500' },
      { count: match.gap_count, color: 'bg-red-500' },
    ]
    return (
      <div className="flex items-center gap-2">
        {label && <span className="text-xs text-gray-500 w-16 shrink-0">{label}</span>}
        <div className="flex-1 h-3 rounded-full overflow-hidden bg-gray-100 flex">
          {segs.map((s, i) =>
            s.count > 0 ? (
              <div key={i} className={`${s.color} h-full`} style={{ width: `${(s.count / t) * 100}%` }} />
            ) : null
          )}
        </div>
      </div>
    )
  }

  return (
    <div className="bg-white rounded-lg border p-6 space-y-6">
      {/* 1. Header */}
      <div>
        <div className="flex items-center gap-2 mb-4">
          <div className="flex items-center gap-2 mr-auto">
            <h2 className="text-xl font-bold">{job.title}</h2>
            <span className="text-gray-500">{job.company_name}</span>
          </div>
          {(job.salary_text || (job.salary_min && job.salary_max)) && (
            <span className="text-sm text-gray-600 font-medium">
              {job.salary_text || `$${Math.round((job.salary_min! < 1000 ? job.salary_min! * 1000 : job.salary_min!) / 1000)}k – $${Math.round((job.salary_max! < 1000 ? job.salary_max! * 1000 : job.salary_max!) / 1000)}k`}
            </span>
          )}
          {onTrack && (
            <JobActions
              jobId={job.id}
              applicationId={applicationId ?? null}
              companyName={job.company_name || 'Unknown'}
              roleTitle={job.title}
              applyUrl={job.canonical_url}
              stage={stage}
              onTrack={onTrack}
              onHide={onHide ? () => onHide(job.id) : undefined}
            />
          )}
          <button
            onClick={() => onOpenModal?.(job)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm font-medium rounded-md border border-gray-300 bg-white text-gray-700 hover:bg-gray-50 transition-colors"
            title="View full job details"
          >
            <Info size={14} />
            Details
          </button>
          {job.canonical_url && (
            <a
              href={job.canonical_url.startsWith('http') ? job.canonical_url : `https://${job.canonical_url}`}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm font-medium rounded-md bg-gray-900 text-white hover:bg-gray-700 transition-colors"
            >
              <ExternalLink size={14} />
              Posting
            </a>
          )}
        </div>
        <div className="flex gap-4">
          <div className="flex-1 bg-gray-50 rounded-lg p-4 text-center">
            <div className={`text-3xl font-bold ${resumeScore !== null ? scoreColor(resumeScore * 10, [80, 70]) : 'text-gray-400'}`}>
              {resumeScore ?? '—'}
            </div>
            <div className="text-sm text-gray-500 mt-1">Resume Score</div>
          </div>
          <div className="flex-1 bg-gray-50 rounded-lg p-4 text-center">
            <div className={`text-3xl font-bold ${scoreColor(coverage)}`}>
              {coverage}%
            </div>
            <div className="text-sm text-gray-500 mt-1">Coverage %</div>
          </div>
        </div>
        {travelPercent !== undefined && travelPercent !== null && travelPercent > 25 && (
          <div className="mt-3 rounded-lg px-4 py-3 bg-red-50 border border-red-200">
            <span className="text-xs font-bold uppercase tracking-wide text-red-700">
              Travel: {travelPercent}%
            </span>
            <span className="text-xs text-red-600 ml-2">
              Exceeds 25% maximum
            </span>
          </div>
        )}
        {showDeltaWarning && (
          <div className="mt-3 flex items-center gap-2 text-sm text-amber-700 bg-amber-50 rounded-lg px-3 py-2">
            <AlertTriangle size={14} className="shrink-0" />
            Coverage significantly lower than resume score — review gaps
          </div>
        )}
      </div>

      {/* 2. Model Tabs */}
      <div className="flex gap-2 flex-wrap">
        {matches.map(m => {
          const cov = computeCoverage(m)
          const isActive = m.model === activeModel
          return (
            <button
              key={m.model}
              onClick={() => setActiveModel(m.model)}
              className={`px-3 py-1.5 text-sm rounded-full font-medium transition-colors ${
                isActive ? 'bg-gray-900 text-white' : 'bg-gray-100 text-gray-600 hover:bg-gray-200'
              }`}
            >
              {m.model} {cov}%
            </button>
          )
        })}
      </div>

      {/* 3. Stacked Bar */}
      {viewMode === 'comparison' && matches.length >= 2 ? (
        <div className="space-y-2">
          {matches.map(m => (
            <div key={m.model}>{renderStackedBar(m, m.model)}</div>
          ))}
        </div>
      ) : (
        <div>
          {total > 0 && (
            <>
              <div className="h-3 rounded-full overflow-hidden bg-gray-100 flex">
                {segments.map(s =>
                  s.count > 0 ? (
                    <div key={s.key} className={`${s.color} h-full`} style={{ width: `${(s.count / total) * 100}%` }} />
                  ) : null
                )}
              </div>
              <div className="flex gap-4 mt-2">
                {segments.map(s => (
                  <div key={s.key} className="flex items-center gap-1.5 text-xs text-gray-600">
                    <span className={`w-2.5 h-2.5 rounded-full ${s.dot}`} />
                    {s.label} ({s.count})
                  </div>
                ))}
              </div>
            </>
          )}
        </div>
      )}

      {/* 4. Summary */}
      {activeMatch.summary && (
        <div className="bg-gray-50 rounded-lg p-4 text-sm text-gray-700 italic space-y-1">
          {activeMatch.summary.split('\n').map((line, i) => {
            const trimmed = line.replace(/^-\s*/, '')
            const parts = trimmed.split(/\*\*(.+?)\*\*/)
            return (
              <p key={i}>
                {line.startsWith('-') && <span className="mr-1">&bull;</span>}
                {parts.map((part, j) =>
                  j % 2 === 1 ? <strong key={j} className="font-semibold not-italic">{part}</strong> : <span key={j}>{part}</span>
                )}
              </p>
            )
          })}
        </div>
      )}

      {/* 4b. Judge Assessment */}
      {judgeReview && (
        <div className="rounded-lg border-2 border-purple-200 bg-purple-50/30 p-5 space-y-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <span className="text-sm font-bold text-purple-900 uppercase tracking-wide">Blind Judge</span>
              <span className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-bold ${
                judgeReview.verdict === 'strong_fit' ? 'bg-emerald-100 text-emerald-800' :
                judgeReview.verdict === 'good_fit' ? 'bg-blue-100 text-blue-800' :
                judgeReview.verdict === 'marginal' ? 'bg-amber-100 text-amber-800' :
                'bg-red-100 text-red-800'
              }`}>
                {judgeReview.verdict.replace('_', ' ')}
              </span>
              <span className={`text-xs px-1.5 py-0.5 rounded ${
                judgeReview.confidence === 'high' ? 'bg-gray-200 text-gray-700' :
                judgeReview.confidence === 'medium' ? 'bg-gray-100 text-gray-500' :
                'bg-gray-100 text-gray-400'
              }`}>
                {judgeReview.confidence} conf.
              </span>
            </div>
            {judgeReview.adjusted_coverage !== null && (
              <div className="text-right">
                <span className={`text-lg font-bold ${
                  judgeReview.adjusted_coverage >= 80 ? 'text-emerald-600' :
                  judgeReview.adjusted_coverage >= 60 ? 'text-amber-600' :
                  'text-red-600'
                }`}>
                  {judgeReview.adjusted_coverage}%
                </span>
                {coverage !== null && judgeReview.adjusted_coverage !== coverage && (
                  <span className={`ml-1.5 text-xs font-medium ${
                    judgeReview.adjusted_coverage - coverage >= 0 ? 'text-emerald-600' : 'text-red-600'
                  }`}>
                    ({judgeReview.adjusted_coverage - coverage >= 0 ? '+' : ''}{judgeReview.adjusted_coverage - coverage} vs grader)
                  </span>
                )}
              </div>
            )}
          </div>

          {/* One-liner */}
          <p className="text-sm font-medium text-gray-800 italic">&ldquo;{judgeReview.one_liner}&rdquo;</p>

          {/* Narrative + HM Reaction */}
          <div className="grid grid-cols-2 gap-3">
            <div>
              <div className="text-xs font-semibold text-gray-500 uppercase mb-1">Narrative Fit</div>
              <p className="text-xs text-gray-700">{judgeReview.narrative_fit}</p>
            </div>
            <div>
              <div className="text-xs font-semibold text-gray-500 uppercase mb-1">Hiring Manager Reaction</div>
              <p className="text-xs text-gray-700">{judgeReview.hiring_manager_reaction}</p>
            </div>
          </div>

          {/* Signals */}
          <div className="flex gap-3">
            {judgeReview.strongest_signal && (
              <div className="flex-1 bg-emerald-50 rounded px-3 py-2">
                <div className="text-[10px] font-bold text-emerald-700 uppercase">Strongest Signal</div>
                <p className="text-xs text-gray-700 mt-0.5">{judgeReview.strongest_signal}</p>
              </div>
            )}
            {judgeReview.red_flag && (
              <div className="flex-1 bg-red-50 rounded px-3 py-2">
                <div className="text-[10px] font-bold text-red-700 uppercase">Red Flag</div>
                <p className="text-xs text-gray-700 mt-0.5">{judgeReview.red_flag}</p>
              </div>
            )}
          </div>

          {/* Requirement Gaps from Judge */}
          {judgeReview.requirement_gaps.length > 0 && (
            <div>
              <div className="text-xs font-semibold text-gray-500 uppercase mb-1.5">Judge-Identified Gaps</div>
              <div className="space-y-1">
                {judgeReview.requirement_gaps.map((gap, i) => (
                  <div key={i} className="flex items-start gap-2 text-xs">
                    <span className={`shrink-0 px-1.5 py-0.5 rounded font-medium ${
                      gap.severity === 'blocker' ? 'bg-red-100 text-red-700' :
                      gap.severity === 'significant' ? 'bg-amber-100 text-amber-700' :
                      'bg-gray-100 text-gray-600'
                    }`}>
                      {gap.severity}
                    </span>
                    <span className="text-gray-700">{gap.text}{gap.detail ? ` — ${gap.detail}` : ''}</span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Industry from Judge */}
          {judgeReview.industry_fit && (
            <div className="text-xs text-gray-600">
              <span className="font-semibold">Industry ({judgeReview.industry_fit}):</span>{' '}
              {judgeReview.industry_reasoning}
            </div>
          )}
        </div>
      )}

      {/* 5. View Toggle */}
      {matches.length >= 2 && (
        <div className="flex">
          <button
            onClick={() => setViewMode('grouped')}
            className={`px-3 py-1.5 text-sm font-medium rounded-l-md border ${
              viewMode === 'grouped' ? 'bg-gray-900 text-white border-gray-900' : 'bg-gray-100 text-gray-600 border-gray-200 hover:bg-gray-200'
            }`}
          >
            Grouped
          </button>
          <button
            onClick={() => setViewMode('comparison')}
            className={`px-3 py-1.5 text-sm font-medium rounded-r-md border-t border-b border-r ${
              viewMode === 'comparison' ? 'bg-gray-900 text-white border-gray-900' : 'bg-gray-100 text-gray-600 border-gray-200 hover:bg-gray-200'
            }`}
          >
            Comparison
          </button>
        </div>
      )}

      {/* 6. Grouped View */}
      {viewMode === 'grouped' && (
        <div className="space-y-4">
          {/* Strengths */}
          {strengths.length > 0 && (
            <div className="border-l-4 border-emerald-400 bg-emerald-50/50 rounded-r-lg p-4">
              <button
                onClick={() => setStrengthsExpanded(!strengthsExpanded)}
                className="flex items-center gap-2 w-full text-left font-medium text-sm text-gray-800"
              >
                {strengthsExpanded ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
                {strengths.length} of {requirements.length} requirements met
              </button>
              {strengthsExpanded && (
                <div className="mt-3 space-y-3">
                  {strengths.map(({ req, grade }) => (
                    <div key={req.id} className="pl-6">
                      <div className="flex items-center gap-2 mb-1">
                        <span className="text-sm text-gray-800">{req.text}</span>
                        <GradeBadge grade={grade.grade} />
                      </div>
                      {grade.evidence && (
                        <p className="text-xs text-gray-600 pl-1">{grade.evidence}</p>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* Partials - Position Around */}
          {partials.length > 0 && (
            <div className="border-l-4 border-amber-400 bg-amber-50/50 rounded-r-lg p-4">
              <div className="font-medium text-sm text-gray-800 mb-3">
                {partials.length} requirement{partials.length !== 1 ? 's' : ''} to position around
              </div>
              <div className="space-y-3">
                {partials.map(({ req, grade }) => (
                  <div key={req.id} className="pl-2">
                    <div className="flex items-center gap-2 mb-1">
                      <span className="text-sm text-gray-800">{req.text}</span>
                      <GradeBadge grade={grade.grade} />
                    </div>
                    {grade.gap_detail && (
                      <p className="text-xs text-amber-700 italic pl-1">{grade.gap_detail}</p>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Gaps */}
          {gaps.length > 0 && (
            <div className="border-l-4 border-red-400 bg-red-50/50 rounded-r-lg p-4">
              <div className="font-medium text-sm text-gray-800 mb-3">
                {gaps.length} gap{gaps.length !== 1 ? 's' : ''} identified
              </div>
              <div className="space-y-3">
                {gaps.map(({ req, grade }) => {
                  const isRequired = req.required
                  return (
                    <div key={req.id} className={`pl-2 ${!isRequired ? 'opacity-60' : ''}`}>
                      <div className="flex items-center gap-2 mb-1">
                        <span className="text-sm text-gray-800">{req.text}</span>
                        <GradeBadge grade={grade.grade} />
                        {isRequired && (
                          <span className="bg-red-100 text-red-800 text-xs font-bold px-1.5 py-0.5 rounded">
                            REQUIRED
                          </span>
                        )}
                      </div>
                      {grade.gap_detail && (
                        <p className="text-xs text-red-700 italic pl-1">{grade.gap_detail}</p>
                      )}
                    </div>
                  )
                })}
              </div>
            </div>
          )}
        </div>
      )}

      {/* 7. Comparison View */}
      {viewMode === 'comparison' && matches.length >= 2 && (
        <div className="space-y-1">
          {requirements.map(req => {
            const gradesForReq = matches.map(m => {
              const g = (m.grades ?? []).find(g => g.requirement_id === req.id)
              return { model: m.model, grade: g }
            })
            const validGrades = gradesForReq.filter(g => g.grade)
            const allSame = validGrades.length >= 2 && validGrades.every(g => g.grade?.grade === validGrades[0].grade?.grade)
            const isConsensusGap = allSame && validGrades[0].grade?.grade === 'gap'
            const isDisagreement = !allSame && validGrades.length >= 2

            const isExpanded = expandedRows.has(req.id)

            let borderClass = ''
            let bgClass = ''
            if (isConsensusGap) {
              borderClass = 'border-l-4 border-red-400'
              bgClass = 'bg-red-50/30'
            } else if (isDisagreement) {
              borderClass = 'border-l-4 border-yellow-400'
              bgClass = 'bg-yellow-50/30'
            }

            return (
              <div key={req.id} className={`rounded-lg ${borderClass} ${bgClass}`}>
                <button
                  onClick={() => toggleRow(req.id)}
                  className="w-full text-left p-3 flex items-start gap-3"
                >
                  <div className="shrink-0 mt-0.5">
                    {isExpanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                  </div>
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="text-sm text-gray-800">{req.text}</span>
                      <span className="text-xs text-gray-400 bg-gray-100 px-1.5 py-0.5 rounded">{req.type}</span>
                      {isDisagreement && (
                        <span className="text-xs text-yellow-700 bg-yellow-100 px-1.5 py-0.5 rounded font-medium">Disagreement</span>
                      )}
                      {isConsensusGap && (
                        <span className="text-xs text-red-700 bg-red-100 px-1.5 py-0.5 rounded font-medium">Consensus Gap</span>
                      )}
                    </div>
                  </div>
                  <div className="flex gap-2 shrink-0">
                    {gradesForReq.map(({ model, grade }) => (
                      <div key={model} className="text-center">
                        {grade ? <GradeBadge grade={grade.grade} /> : <span className="text-xs text-gray-400">—</span>}
                      </div>
                    ))}
                  </div>
                </button>
                {isExpanded && (
                  <div className="px-3 pb-3 pl-10 space-y-2">
                    {gradesForReq.map(({ model, grade }) => (
                      grade && (
                        <div key={model} className="text-xs border-t pt-2">
                          <span className="font-medium text-gray-600">{model}:</span>
                          {grade.evidence && <span className="text-gray-600 ml-1">{grade.evidence}</span>}
                          {grade.gap_detail && <span className="text-amber-700 italic ml-1">— {grade.gap_detail}</span>}
                        </div>
                      )
                    ))}
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}

      {/* 8. CLI Copy Section */}
      <div className="relative" ref={dropdownRef}>
        <button
          onClick={() => setCliOpen(!cliOpen)}
          className="flex items-center gap-1.5 px-3 py-1.5 text-sm rounded-md border bg-white text-gray-700 border-gray-300 hover:bg-gray-50 font-medium"
        >
          <Terminal size={14} />
          Copy CLI
          <ChevronDown size={12} />
        </button>
        {cliOpen && (
          <div className="absolute left-0 bottom-full mb-1 w-72 bg-white border rounded-md shadow-lg z-20">
            {cliOptions.map(opt => {
              const modelName = opt.key === 'extract' ? null : opt.key
              const alreadyScored = modelName ? matchedModels.has(modelName) : false
              return (
                <button
                  key={opt.key}
                  onClick={() => { copyToClipboard(opt.key, opt.cmd); setCliOpen(false) }}
                  className="w-full text-left px-3 py-2 text-sm hover:bg-gray-50 flex items-center gap-2"
                >
                  {copied === opt.key
                    ? <ClipboardCheck size={14} className="text-green-600" />
                    : <Terminal size={14} className="text-gray-400" />}
                  <span className="flex-1">
                    {copied === opt.key ? 'Copied!' : opt.label}
                  </span>
                  {alreadyScored && copied !== opt.key && (
                    <span className="text-green-600 text-xs">&#10003;</span>
                  )}
                </button>
              )
            })}
          </div>
        )}
      </div>
    </div>
  )
}
