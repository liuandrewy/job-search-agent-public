'use client'

import { useRef, useState, useMemo, useEffect, memo } from 'react'
import { useVirtualizer } from '@tanstack/react-virtual'
import { Job, RequirementMatch, JudgeReview } from '@/lib/types'

export interface QueueItem {
  job: Job
  matches: RequirementMatch[]
  coverage: number | null  // 0-100 percentage
  requiredGapCount: number
  travelPercent: number | null  // extracted from jd_requirements, null if not mentioned
  judgeReview: JudgeReview | null
  industryFit: string | null  // pre-computed from best match
}

interface Props {
  jobs: QueueItem[]
  selectedJobId: string | null
  onSelectJob: (id: string) => void
  stageMap: Map<string, string>
}

function scoreColor(score: number | null): string {
  if (score === null) return 'text-gray-400'
  if (score >= 6) return 'text-emerald-600'
  return 'text-red-600'
}

function coverageColor(coverage: number | null): string {
  if (coverage === null) return 'text-gray-400'
  if (coverage >= 80) return 'text-emerald-600'
  if (coverage >= 60) return 'text-amber-600'
  return 'text-red-600'
}

const modelDots: Record<string, { letter: string; color: string }> = {
  haiku:  { letter: 'H', color: 'bg-purple-500' },
  sonnet: { letter: 'S', color: 'bg-blue-500' },
  'sonnet-compact': { letter: 'c', color: 'bg-blue-400' },
  opus:   { letter: 'O', color: 'bg-emerald-500' },
  kimi: { letter: 'K', color: 'bg-orange-500' },
  gpt5: { letter: '5', color: 'bg-slate-700' },
  'gpt5-compact': { letter: 'C', color: 'bg-slate-500' },
}

function ModelDots({ matches }: { matches: RequirementMatch[] }) {
  const models = new Set(matches.map(m => m.model))
  const ordered = ['haiku', 'sonnet', 'kimi', 'sonnet-compact', 'opus', 'gpt5', 'gpt5-compact'].filter(m => models.has(m))

  if (ordered.length === 0) return <span className="text-gray-300 text-xs">—</span>

  return (
    <div className="flex items-center gap-1">
      {ordered.map(m => {
        const cfg = modelDots[m]
        return (
          <span
            key={m}
            className={`w-5 h-5 rounded-full ${cfg.color} text-white text-[10px] font-bold flex items-center justify-center`}
            title={m}
          >
            {cfg.letter}
          </span>
        )
      })}
    </div>
  )
}

// Location-based annual compensation floors (same as tab-all-scored)
const COMP_FLOORS: Record<string, number> = {
  austin: 170_000,
  remote: 170_000,
  sf_ny: 200_000,
}
const DEFAULT_COMP_FLOOR = 170_000

function isBelowCompFloor(job: Job): boolean {
  const salary = job.salary_max ?? job.salary_min
  if (salary == null) return false
  const floor = COMP_FLOORS[job.location_bucket ?? ''] ?? DEFAULT_COMP_FLOOR
  return salary < floor
}

const verdictConfig: Record<string, { label: string; bg: string; text: string }> = {
  strong_fit: { label: 'Strong', bg: 'bg-emerald-100', text: 'text-emerald-800' },
  good_fit:   { label: 'Good',   bg: 'bg-blue-100',    text: 'text-blue-800' },
  marginal:   { label: 'Marg.',  bg: 'bg-amber-100',   text: 'text-amber-800' },
  poor_fit:   { label: 'Poor',   bg: 'bg-red-100',     text: 'text-red-800' },
}

type SortColumn = 'coverage' | 'judge'
type SortDir = 'asc' | 'desc'
type SortState = { column: SortColumn; dir: SortDir } | null

function getJudgeScore(item: QueueItem): number | null {
  return item.judgeReview?.adjusted_coverage ?? null
}

const appliedStages = new Set(['saved', 'applied', 'screening', 'interview', 'offer', 'accepted'])
const rejectedStages = new Set(['rejected_app', 'rejected_interview', 'declined', 'withdrawn'])

function rowBgClass(stage: string | undefined, isSelected: boolean, belowFloor: boolean): string {
  if (isSelected) return 'bg-blue-50'
  if (stage && rejectedStages.has(stage)) return 'bg-red-50 hover:bg-red-100'
  if (stage && appliedStages.has(stage)) return 'bg-green-50 hover:bg-green-100'
  if (belowFloor) return 'bg-gray-100 hover:bg-gray-150'
  return 'hover:bg-gray-50'
}

const COL_SPAN = 9
const ROW_HEIGHT = 41

function loadSavedSort(): SortState {
  if (typeof window === 'undefined') return { column: 'coverage', dir: 'desc' }
  try {
    const raw = localStorage.getItem('jdMatch:sort')
    if (raw === 'null') return null  // user explicitly cleared sort
    if (raw) {
      const parsed = JSON.parse(raw)
      if (parsed && (parsed.column === 'coverage' || parsed.column === 'judge') && (parsed.dir === 'asc' || parsed.dir === 'desc')) {
        return parsed
      }
    }
  } catch { /* ignore */ }
  return { column: 'coverage', dir: 'desc' }
}

export const JobQueue = memo(function JobQueue({ jobs, selectedJobId, onSelectJob, stageMap }: Props) {
  const parentRef = useRef<HTMLDivElement>(null)
  const [sort, setSort] = useState<SortState>(loadSavedSort)

  useEffect(() => {
    localStorage.setItem('jdMatch:sort', JSON.stringify(sort))
  }, [sort])

  function toggleSort(col: SortColumn) {
    setSort(prev => {
      if (prev?.column === col) {
        if (prev.dir === 'desc') return { column: col, dir: 'asc' }
        return null
      }
      return { column: col, dir: 'desc' }
    })
  }

  const sorted = useMemo(() => {
    const primaryCol = sort?.column ?? 'coverage'
    const dir = sort?.dir ?? 'desc'
    const secondaryCol = primaryCol === 'judge' ? 'coverage' : 'judge'

    const getVal = (item: QueueItem, col: SortColumn): number | null =>
      col === 'judge' ? getJudgeScore(item) : item.coverage

    return [...jobs].sort((a, b) => {
      const va = getVal(a, primaryCol)
      const vb = getVal(b, primaryCol)
      // nulls always at bottom regardless of direction
      if (va === null && vb === null) {
        // both null on primary — try secondary desc
        const sa = getVal(a, secondaryCol)
        const sb = getVal(b, secondaryCol)
        if (sa === null && sb === null) return 0
        if (sa === null) return 1
        if (sb === null) return -1
        return sb - sa
      }
      if (va === null) return 1
      if (vb === null) return -1
      if (va !== vb) return dir === 'desc' ? vb - va : va - vb
      // tie on primary — break by secondary desc
      const sa = getVal(a, secondaryCol)
      const sb = getVal(b, secondaryCol)
      if (sa === null && sb === null) return 0
      if (sa === null) return 1
      if (sb === null) return -1
      return sb - sa
    })
  }, [jobs, sort])

  const virtualizer = useVirtualizer({
    count: sorted.length,
    getScrollElement: () => parentRef.current,
    estimateSize: () => ROW_HEIGHT,
    overscan: 10,
  })

  if (sorted.length === 0) {
    return (
      <div className="bg-white rounded-lg border p-8 text-center">
        <h2 className="text-lg font-semibold text-gray-700 mb-2">No jobs match this filter</h2>
        <p className="text-gray-500 text-sm">Try adjusting your location, model, or company filters.</p>
      </div>
    )
  }

  const virtualRows = virtualizer.getVirtualItems()
  const topPadding = virtualRows.length > 0 ? virtualRows[0].start : 0
  const bottomPadding = virtualRows.length > 0
    ? virtualizer.getTotalSize() - virtualRows[virtualRows.length - 1].end
    : 0

  return (
    <div ref={parentRef} className="max-h-[420px] overflow-y-auto bg-white">
      <table className="min-w-full divide-y divide-gray-200">
        <thead className="bg-gray-50 sticky top-0 z-10">
          <tr>
            <th className="px-3 py-2 text-left text-xs font-medium text-gray-500 uppercase w-16">Score</th>
            <th className="px-3 py-2 text-left text-xs font-medium uppercase w-20 cursor-pointer select-none group/cov" onClick={() => toggleSort('coverage')}>
              <span className={`inline-flex items-center gap-1 text-xs ${sort?.column === 'coverage' ? 'text-gray-900' : 'text-gray-500 group-hover/cov:text-gray-700'}`}>
                Coverage
                <svg width="8" height="10" viewBox="0 0 8 10" className="shrink-0">
                  <path d="M4 0L7.5 4H0.5Z" className={sort?.column === 'coverage' && sort.dir === 'asc' ? 'fill-gray-900' : 'fill-gray-300'} />
                  <path d="M4 10L0.5 6H7.5Z" className={sort?.column === 'coverage' && sort.dir === 'desc' ? 'fill-gray-900' : 'fill-gray-300'} />
                </svg>
              </span>
            </th>
            <th className="px-3 py-2 text-left text-xs font-medium uppercase w-20 cursor-pointer select-none group/jdg" onClick={() => toggleSort('judge')}>
              <span className={`inline-flex items-center gap-1 text-xs ${sort?.column === 'judge' ? 'text-gray-900' : 'text-gray-500 group-hover/jdg:text-gray-700'}`}>
                Judge
                <svg width="8" height="10" viewBox="0 0 8 10" className="shrink-0">
                  <path d="M4 0L7.5 4H0.5Z" className={sort?.column === 'judge' && sort.dir === 'asc' ? 'fill-gray-900' : 'fill-gray-300'} />
                  <path d="M4 10L0.5 6H7.5Z" className={sort?.column === 'judge' && sort.dir === 'desc' ? 'fill-gray-900' : 'fill-gray-300'} />
                </svg>
              </span>
            </th>
            <th className="px-3 py-2 text-left text-xs font-medium text-gray-500 uppercase w-14">Ind.</th>
            <th className="px-3 py-2 text-left text-xs font-medium text-gray-500 uppercase w-16">Comp</th>
            <th className="px-3 py-2 text-left text-xs font-medium text-gray-500 uppercase">Title</th>
            <th className="px-3 py-2 text-left text-xs font-medium text-gray-500 uppercase w-32">Company</th>
            <th className="px-3 py-2 text-left text-xs font-medium text-gray-500 uppercase w-36">Location</th>
            <th className="px-3 py-2 text-left text-xs font-medium text-gray-500 uppercase w-20">Req'd Gaps</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-100">
          {topPadding > 0 && (
            <tr><td colSpan={COL_SPAN} style={{ height: topPadding, padding: 0, border: 'none' }} /></tr>
          )}
          {virtualRows.map(virtualRow => {
            const item = sorted[virtualRow.index]
            const isSelected = item.job.id === selectedJobId
            const stage = stageMap.get(item.job.id)
            const belowFloor = isBelowCompFloor(item.job)
            const applied = stage ? appliedStages.has(stage) && stage !== 'saved' : false
            const rejected = stage ? rejectedStages.has(stage) : false
            const muted = belowFloor || rejected || applied
            return (
              <tr
                key={item.job.id}
                data-index={virtualRow.index}
                ref={virtualizer.measureElement}
                className={`cursor-pointer ${rowBgClass(stage, isSelected, belowFloor)}`}
                onClick={() => onSelectJob(item.job.id)}
              >
                <td className={`px-3 py-2 ${muted ? 'opacity-50' : ''}`}>
                  {item.job.resume_fit_score != null ? (
                    <span className={`inline-flex items-center px-1.5 py-0.5 rounded text-xs font-bold ${
                      item.job.resume_fit_score >= 6 ? 'bg-emerald-100 text-emerald-800' : 'bg-red-100 text-red-700'
                    }`}>
                      {item.job.resume_fit_score >= 6 ? 'Pass' : 'Fail'}
                    </span>
                  ) : (
                    <span className="text-gray-400">—</span>
                  )}
                </td>
                <td className={`px-3 py-2 ${muted ? 'opacity-50' : ''}`}>
                  {item.coverage !== null ? (
                    <span className={`text-sm font-medium ${coverageColor(item.coverage)}`}>
                      {item.coverage}%
                    </span>
                  ) : item.matches.length === 0 && !item.job.jd_requirements ? (
                    <span className="inline-flex items-center px-2 py-0.5 rounded text-xs font-medium bg-gray-100 text-gray-500">
                      Not scored
                    </span>
                  ) : (
                    <span className="text-gray-400 text-sm">—</span>
                  )}
                </td>
                <td className={`px-3 py-2 ${muted ? 'opacity-50' : ''}`}>
                  {item.judgeReview ? (() => {
                    const cfg = verdictConfig[item.judgeReview.verdict]
                    return (
                      <div className="flex items-center gap-1">
                        <span className={`inline-flex items-center px-1.5 py-0.5 rounded text-xs font-medium ${cfg.bg} ${cfg.text}`}>
                          {cfg.label}
                        </span>
                        {item.judgeReview.adjusted_coverage !== null && (
                          <span className={`text-[10px] font-medium ${coverageColor(item.judgeReview.adjusted_coverage)}`}>
                            {item.judgeReview.adjusted_coverage}%
                          </span>
                        )}
                      </div>
                    )
                  })() : (
                    <span className="text-gray-300 text-xs">—</span>
                  )}
                </td>
                <td className={`px-3 py-2 ${muted ? 'opacity-50' : ''}`}>
                  <div className="flex items-center gap-1">
                    {item.industryFit ? (() => {
                      const cfg = { strong: 'bg-emerald-500', moderate: 'bg-blue-500', weak: 'bg-red-500' }[item.industryFit]
                      return (
                        <span className={`w-5 h-5 rounded-full ${cfg} text-white text-[10px] font-bold inline-flex items-center justify-center`} title={`Industry: ${item.industryFit}`}>
                          {item.industryFit[0].toUpperCase()}
                        </span>
                      )
                    })() : <span className="text-gray-300 text-xs">—</span>}
                    {item.travelPercent !== null && item.travelPercent > 25 && (
                      <span
                        className="w-5 h-5 rounded-full bg-red-500 text-white text-[10px] font-bold inline-flex items-center justify-center"
                        title={`Travel: ${item.travelPercent}% (exceeds 25% limit)`}
                      >
                        T
                      </span>
                    )}
                  </div>
                </td>
                <td className={`px-3 py-2 ${muted ? 'opacity-50' : ''}`}>
                  {(() => {
                    let max = item.job.salary_max
                    if (!max || max === 0) return <span className="text-gray-300 text-xs">—</span>
                    if (max < 1000) max = max * 1000
                    return <span className="text-sm text-gray-700">${Math.round(max / 1000)}k</span>
                  })()}
                </td>
                <td className="px-3 py-2 max-w-0">
                  <span className={`text-sm font-medium block truncate ${muted ? 'text-gray-400' : 'text-gray-900'}`}>{item.job.title}</span>
                </td>
                <td className={`px-3 py-2 text-sm max-w-0 truncate ${muted ? 'text-gray-400' : 'text-gray-700'}`}>{item.job.company_name}</td>
                <td className={`px-3 py-2 text-sm max-w-0 truncate ${muted ? 'text-gray-400' : 'text-gray-500'}`}>{item.job.location_normalized || '—'}</td>
                <td className={`px-3 py-2 ${muted ? 'opacity-50' : ''}`}>
                  {item.requiredGapCount > 0 ? (
                    <span className="inline-flex items-center justify-center w-6 h-6 rounded-full bg-red-100 text-red-700 text-xs font-bold">
                      {item.requiredGapCount}
                    </span>
                  ) : (
                    <span className="text-gray-400 text-sm">0</span>
                  )}
                </td>
              </tr>
            )
          })}
          {bottomPadding > 0 && (
            <tr><td colSpan={COL_SPAN} style={{ height: bottomPadding, padding: 0, border: 'none' }} /></tr>
          )}
        </tbody>
      </table>
    </div>
  )
})
