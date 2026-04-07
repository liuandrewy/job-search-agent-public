'use client'

import { useEffect, useState, useMemo, useCallback } from 'react'
import { supabase } from '@/lib/supabase'
import { fetchAllMatchFeed, MatchFeedResponse } from '@/lib/match-feed'
import { getJobOutboundUrl } from '@/lib/job-links'
import { Job, JdRequirement, RequirementMatch, JudgeReview } from '@/lib/types'
import { JdMatchSkeleton } from '@/components/skeletons/jd-match-skeleton'
import { JobDetailModal } from '@/components/job-detail-modal'
import { JobActions } from '@/components/job-actions'
import { Terminal, Search, Info, ExternalLink, ClipboardCheck } from 'lucide-react'
import { toast } from '@/components/toast'
import { getCached, setCache, invalidate } from '@/lib/page-cache'
import { JobQueue, QueueItem } from './components/job-queue'
import { RequirementDetail } from './components/requirement-detail'

function Toggle({ label, enabled, onChange }: { label: string; enabled: boolean; onChange: (v: boolean) => void }) {
  return (
    <button
      type="button"
      onClick={() => onChange(!enabled)}
      className="flex items-center gap-2 text-sm text-gray-600 select-none"
    >
      <div className={`relative inline-flex h-5 w-9 items-center rounded-full transition-colors ${enabled ? 'bg-blue-600' : 'bg-gray-300'}`}>
        <span className={`inline-block h-3.5 w-3.5 rounded-full bg-white transition-transform ${enabled ? 'translate-x-[18px]' : 'translate-x-[3px]'}`} />
      </div>
      {label}
    </button>
  )
}

type LocationFilter = 'all' | 'austin' | 'sf_ny' | 'seattle' | 'remote'
type ModelFilter = 'all' | string

function normalizeRequirementText(req: unknown): string {
  if (typeof req === 'string') return req
  if (req && typeof req === 'object' && 'text' in req) {
    const text = (req as { text?: unknown }).text
    return typeof text === 'string' ? text : ''
  }
  return ''
}

const JD_REQUIREMENT_TYPES = new Set(['responsibility', 'experience', 'skill', 'education', 'other'])

function parseJdRequirements(raw: unknown): JdRequirement[] {
  let parsed: unknown = raw

  // Backward compatibility: some legacy rows stored JSON arrays as strings.
  if (typeof raw === 'string') {
    try {
      parsed = JSON.parse(raw)
    } catch {
      return []
    }
  }

  if (!Array.isArray(parsed)) return []

  return parsed
    .map((req, index): JdRequirement | null => {
      const text = normalizeRequirementText(req).trim()
      if (!text) return null

      const item = req && typeof req === 'object' ? (req as Record<string, unknown>) : {}
      const parsedId = Number(item.id)
      const id = Number.isFinite(parsedId) ? parsedId : index + 1
      const type = typeof item.type === 'string' && JD_REQUIREMENT_TYPES.has(item.type)
        ? (item.type as JdRequirement['type'])
        : 'other'

      return {
        id,
        text,
        type,
        required: item.required === true,
      }
    })
    .filter((req): req is JdRequirement => req !== null)
}

function normalizeIndustryFit(value: unknown): RequirementMatch['industry_fit'] {
  if (value === 'strong' || value === 'moderate' || value === 'weak') return value
  return null
}

function normalizeJudgeVerdict(value: unknown): JudgeReview['verdict'] {
  if (value === 'strong_fit' || value === 'good_fit' || value === 'marginal' || value === 'poor_fit') return value
  return 'marginal'
}

function normalizeJudgeConfidence(value: unknown): JudgeReview['confidence'] {
  if (value === 'high' || value === 'medium' || value === 'low') return value
  if (typeof value === 'number') {
    if (value >= 0.8) return 'high'
    if (value >= 0.55) return 'medium'
    return 'low'
  }
  return 'medium'
}

function buildMapsFromFeed(feed: MatchFeedResponse): {
  matchMap: Map<string, RequirementMatch[]>
  jdReqMap: Map<string, JdRequirement[]>
  judgeMap: Map<string, JudgeReview>
  stageMap: Map<string, string>
} {
  const jobsData = feed.items as Job[]

  const jdReqMap = new Map<string, JdRequirement[]>()
  for (const job of jobsData) {
    const sanitized = parseJdRequirements((job as unknown as Record<string, unknown>).jd_requirements)
    if (sanitized.length > 0) jdReqMap.set(job.id, sanitized)
  }

  const matchMap = new Map<string, RequirementMatch[]>()
  if (feed.requirement_matches) {
    for (const [jobId, summary] of Object.entries(feed.requirement_matches)) {
      const roundedCoverage = Math.max(0, Math.min(100, Math.round(summary.coverage)))
      const synthetic: RequirementMatch = {
        id: `sidecar-match-${jobId}`,
        job_id: jobId,
        model: summary.model || 'sidecar',
        grades: [],
        summary: null,
        strong_match_count: roundedCoverage,
        match_count: 0,
        partial_count: 0,
        gap_count: 100 - roundedCoverage,
        industry_fit: normalizeIndustryFit(summary.industry_fit),
        industry_overlap: null,
        company_domain: null,
        scored_at: '',
        prompt_version: 'sidecar-summary',
      }
      matchMap.set(jobId, [synthetic])
    }
  }

  const judgeMap = new Map<string, JudgeReview>()
  if (feed.judge_reviews) {
    for (const [jobId, summary] of Object.entries(feed.judge_reviews)) {
      const judge: JudgeReview = {
        id: `sidecar-judge-${jobId}`,
        job_id: jobId,
        model: 'sidecar',
        verdict: normalizeJudgeVerdict(summary.verdict),
        confidence: normalizeJudgeConfidence(summary.confidence),
        adjusted_coverage: typeof summary.adjusted_coverage === 'number' ? summary.adjusted_coverage : null,
        narrative_fit: '',
        hiring_manager_reaction: '',
        strongest_signal: null,
        red_flag: null,
        one_liner: summary.one_liner ?? '',
        key_requirements: [],
        requirement_gaps: [],
        industry_fit: null,
        industry_reasoning: null,
        scored_at: '',
      }
      judgeMap.set(jobId, judge)
    }
  }

  const stageMap = new Map<string, string>()
  if (feed.application_stages) {
    for (const [jobId, stage] of Object.entries(feed.application_stages)) {
      stageMap.set(jobId, stage)
    }
  }

  return { matchMap, jdReqMap, judgeMap, stageMap }
}

export default function JdMatchPage() {
  const [jobs, setJobs] = useState<Job[]>([])
  const [matchMap, setMatchMap] = useState<Map<string, RequirementMatch[]>>(new Map())
  const [judgeMap, setJudgeMap] = useState<Map<string, JudgeReview>>(new Map())
  const [jdReqMap, setJdReqMap] = useState<Map<string, JdRequirement[]>>(new Map())
  const [loading, setLoading] = useState(true)
  const [backgroundLoading, setBackgroundLoading] = useState(false)
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null)
  const [locationFilter, setLocationFilter] = useState<LocationFilter>('austin')
  const [hideApplied, setHideApplied] = useState(true)
  const [hideUnderComp, setHideUnderComp] = useState(false)
  const [companyFilter, setCompanyFilter] = useState('')
  const [stageMap, setStageMap] = useState<Map<string, string>>(new Map())
  const [appIdMap, setAppIdMap] = useState<Map<string, string | null>>(new Map())
  const [modalJob, setModalJob] = useState<Job | null>(null)
  const [copiedCli, setCopiedCli] = useState(false)
  const [modelFilter, setModelFilter] = useState<ModelFilter>('all')

  useEffect(() => {
    const saved = localStorage.getItem('jdMatch:locationFilter')
    if (saved && ['all', 'austin', 'sf_ny', 'seattle', 'remote'].includes(saved)) {
      setLocationFilter(saved as LocationFilter)
    }
  }, [])

  useEffect(() => {
    localStorage.setItem('jdMatch:locationFilter', locationFilter)
  }, [locationFilter])

  useEffect(() => {
    fetchData()
  }, [])

  async function fetchData() {
    const cacheKey = `jdMatch:${locationFilter}`
    let hasCacheHit = false

    // Check cache — render immediately if hit
    const cached = getCached<{
      jobs: Job[]
      matchMap: [string, RequirementMatch[]][]
      judgeMap: [string, JudgeReview][]
      jdReqMap: [string, JdRequirement[]][]
      stageMap: [string, string][]
    }>(cacheKey, 60_000)

    if (cached) {
      setJobs(cached.jobs)
      setMatchMap(new Map(cached.matchMap))
      setJudgeMap(new Map(cached.judgeMap))
      setJdReqMap(new Map(cached.jdReqMap))
      setStageMap(new Map(cached.stageMap))
      setLoading(false)
      hasCacheHit = true
    }

    if (!hasCacheHit) setLoading(true)

    // Phase 1: Load first 300 jobs quickly
    const feed = await fetchAllMatchFeed({
      triageFilter: 'pass',
      pageSize: 300,
      maxRows: 300,
      includeTotal: true,
      include: ['matches', 'judges', 'stages'],
    })

    const jobsData = feed.items as Job[]
    const sidecar = buildMapsFromFeed(feed)

    setJobs(jobsData)
    setMatchMap(sidecar.matchMap)
    setJudgeMap(sidecar.judgeMap)
    setJdReqMap(sidecar.jdReqMap)
    setStageMap(sidecar.stageMap)
    setLoading(false)

    // Phase 2: Background load remaining jobs
    if (feed.has_more && feed.next_cursor) {
      loadRemaining(
        feed.next_cursor,
        jobsData,
        sidecar.matchMap,
        sidecar.jdReqMap,
        sidecar.judgeMap,
        sidecar.stageMap,
      )
    } else {
      // No Phase 2 — cache final data now
      setCache(cacheKey, {
        jobs: jobsData,
        matchMap: [...sidecar.matchMap],
        judgeMap: [...sidecar.judgeMap],
        jdReqMap: [...sidecar.jdReqMap],
        stageMap: [...sidecar.stageMap],
      })
    }
  }

  async function loadRemaining(
    startCursor: string,
    existingJobs: Job[],
    existingMatches: Map<string, RequirementMatch[]>,
    existingJdReqs: Map<string, JdRequirement[]>,
    existingJudges: Map<string, JudgeReview>,
    existingStages: Map<string, string>,
  ): Promise<void> {
    setBackgroundLoading(true)

    try {
      const remaining = await fetchAllMatchFeed({
        triageFilter: 'pass',
        pageSize: 300,
        maxRows: 4700,
        startCursor,
        include: ['matches', 'judges', 'stages'],
      })

      const newJobs = remaining.items as Job[]
      if (newJobs.length === 0) return

      const newSidecar = buildMapsFromFeed(remaining)

      // Merge maps: copy existing entries then add new ones
      const mergedMatches = new Map(existingMatches)
      for (const [k, v] of newSidecar.matchMap) mergedMatches.set(k, v)

      const mergedJdReqs = new Map(existingJdReqs)
      for (const [k, v] of newSidecar.jdReqMap) mergedJdReqs.set(k, v)

      const mergedJudges = new Map(existingJudges)
      for (const [k, v] of newSidecar.judgeMap) mergedJudges.set(k, v)

      const mergedStages = new Map(existingStages)
      for (const [k, v] of newSidecar.stageMap) mergedStages.set(k, v)

      const allJobs = [...existingJobs, ...newJobs]
      setJobs(allJobs)
      setMatchMap(mergedMatches)
      setJdReqMap(mergedJdReqs)
      setJudgeMap(mergedJudges)
      setStageMap(mergedStages)

      // Cache complete dataset
      setCache(`jdMatch:${locationFilter}`, {
        jobs: allJobs,
        matchMap: [...mergedMatches],
        judgeMap: [...mergedJudges],
        jdReqMap: [...mergedJdReqs],
        stageMap: [...mergedStages],
      })
    } finally {
      setBackgroundLoading(false)
    }
  }

  // Extract travel percentage from jd_requirements text (e.g. "up to 50% travel")
  function detectTravelPercent(requirements: JdRequirement[]): number | null {
    for (const req of requirements as unknown[]) {
      const text = normalizeRequirementText(req).toLowerCase()
      if (!text) continue
      if (!text.includes('travel')) continue
      const match = text.match(/(\d+)\s*%/)
      if (match) return parseInt(match[1])
    }
    return null
  }

  // Build queue items with coverage computation
  const queueItems = useMemo<QueueItem[]>(() => {
    return jobs.map(job => {
      const matches = matchMap.get(job.id) || []
      const reqs = jdReqMap.get(job.id) || []

      // Compute coverage: average across all models (excluding judge, which is in judge_reviews)
      let bestMatch: RequirementMatch | null = null
      for (const pref of ['opus', 'sonnet', 'kimi', 'sonnet-compact', 'haiku', 'gpt5', 'gpt5-compact']) {
        bestMatch = matches.find(m => m.model === pref) || null
        if (bestMatch) break
      }
      if (!bestMatch && matches.length > 0) bestMatch = matches[0]

      let coverage: number | null = null

      const INDUSTRY_ADJ: Record<string, number> = { strong: 0, moderate: 0, weak: 0 }

      if (matches.length > 0) {
        const coverages: number[] = []
        for (const m of matches) {
          const total = m.strong_match_count + m.match_count + m.partial_count + m.gap_count
          if (total > 0) {
            const raw = (m.strong_match_count * 1.0 + m.match_count * 0.75 + m.partial_count * 0.4) / total * 100
            const adj = m.industry_fit ? (INDUSTRY_ADJ[m.industry_fit] ?? 0) : 0
            coverages.push(Math.max(0, Math.min(100, Math.round(raw + adj))))
          }
        }
        if (coverages.length > 0) {
          coverage = Math.round(coverages.reduce((a, b) => a + b, 0) / coverages.length)
        }
      }

      // Use gap_count from best match as proxy (grades not fetched in bulk)
      const requiredGapCount = bestMatch?.gap_count ?? 0

      const travelPercent = detectTravelPercent(reqs)
      const judgeReview = judgeMap.get(job.id) || null
      const industryFit = bestMatch?.industry_fit ?? null

      return { job, matches, coverage, requiredGapCount, travelPercent, judgeReview, industryFit }
    })
  }, [jobs, matchMap, jdReqMap, judgeMap])

  // Distinct models present in the data, sorted by preference
  const availableModels = useMemo(() => {
    const modelSet = new Set<string>()
    for (const item of queueItems) {
      for (const m of item.matches) modelSet.add(m.model)
    }
    const preferred = ['sonnet', 'kimi', 'opus', 'sonnet-compact', 'haiku', 'gpt5', 'gpt5-compact']
    return preferred.filter(m => modelSet.has(m)).concat([...modelSet].filter(m => !preferred.includes(m)))
  }, [queueItems])

  const filteredItems = useMemo(() => {
    let items = queueItems
    if (locationFilter !== 'all') {
      items = items.filter(q => q.job.location_bucket === locationFilter)
    }
    if (modelFilter !== 'all') {
      items = items.filter(q => q.matches.some(m => m.model === modelFilter))
    }
    if (hideApplied) {
      items = items.filter(q => {
        const stage = stageMap.get(q.job.id)
        return !stage || stage === 'saved'
      })
    }
    if (hideUnderComp) {
      items = items.filter(q => {
        let max = q.job.salary_max
        if (!max || max === 0) return true          // unknown comp -> keep
        if (max < 1000) max = max * 1000            // normalize thousands
        const floor = q.job.location_bucket === 'sf_ny' ? 200000 : q.job.location_bucket === 'seattle' ? 190000 : 170000
        return max >= floor
      })
    }
    if (companyFilter.trim()) {
      const needle = companyFilter.trim().toLowerCase()
      items = items.filter(q => q.job.company_name?.toLowerCase().includes(needle))
    }
    return items
  }, [queueItems, locationFilter, modelFilter, hideApplied, hideUnderComp, companyFilter, stageMap])

  const selectedJob = useMemo(() => {
    if (!selectedJobId) return null
    return jobs.find(j => j.id === selectedJobId) || null
  }, [selectedJobId, jobs])

  // Bulk matchMap has no grades/summary. Lazy-load full data for selected job.
  const [fullMatchMap, setFullMatchMap] = useState<Map<string, RequirementMatch[]>>(new Map())

  useEffect(() => {
    if (!selectedJobId) return
    // If already loaded full data for this job, skip
    if (fullMatchMap.has(selectedJobId)) return
    let cancelled = false
    supabase
      .from('requirement_matches')
      .select('job_id, model, strong_match_count, match_count, partial_count, gap_count, industry_fit, industry_overlap, company_domain, grades, summary')
      .eq('job_id', selectedJobId)
      .then(({ data }) => {
        if (cancelled || !data) return
        setFullMatchMap(prev => {
          const next = new Map(prev)
          next.set(selectedJobId, data as RequirementMatch[])
          return next
        })
      })
    return () => { cancelled = true }
  }, [selectedJobId]) // eslint-disable-line react-hooks/exhaustive-deps

  const selectedMatches = useMemo(() => {
    if (!selectedJobId) return []
    // Prefer full data (with grades/summary), fall back to bulk data
    return fullMatchMap.get(selectedJobId) || matchMap.get(selectedJobId) || []
  }, [selectedJobId, fullMatchMap, matchMap])

  const selectedRequirements = useMemo<JdRequirement[]>(() => {
    if (!selectedJobId) return []
    return jdReqMap.get(selectedJobId) || []
  }, [selectedJobId, jdReqMap])

  // Lazy-load full judge review (feed only has summary: verdict, confidence, adjusted_coverage, one_liner)
  const [fullJudgeMap, setFullJudgeMap] = useState<Map<string, JudgeReview>>(new Map())

  useEffect(() => {
    if (!selectedJobId) return
    if (fullJudgeMap.has(selectedJobId)) return
    // Only fetch if we have a summary judge review for this job
    if (!judgeMap.has(selectedJobId)) return
    let cancelled = false
    supabase
      .from('judge_reviews')
      .select('*')
      .eq('job_id', selectedJobId)
      .order('scored_at', { ascending: false })
      .limit(1)
      .then(({ data }) => {
        if (cancelled || !data || data.length === 0) return
        setFullJudgeMap(prev => {
          const next = new Map(prev)
          next.set(selectedJobId, data[0] as JudgeReview)
          return next
        })
      })
    return () => { cancelled = true }
  }, [selectedJobId]) // eslint-disable-line react-hooks/exhaustive-deps

  const selectedJudgeReview = useMemo(() => {
    if (!selectedJobId) return null
    return fullJudgeMap.get(selectedJobId) || judgeMap.get(selectedJobId) || null
  }, [selectedJobId, fullJudgeMap, judgeMap])
  const selectedPostingUrl = useMemo(() => {
    if (!selectedJob) return null
    return getJobOutboundUrl(selectedJob)
  }, [selectedJob])

  const selectedItem = useMemo(() => {
    if (!selectedJobId) return null
    return filteredItems.find(q => q.job.id === selectedJobId) ?? null
  }, [selectedJobId, filteredItems])


  // Optimistic handlers for job actions
  const handleTrack = useCallback((jobId: string, stage: string | null, appId: string | null) => {
    invalidate('jdMatch')
    setStageMap(prev => {
      const next = new Map(prev)
      if (stage) {
        next.set(jobId, stage)
      } else {
        next.delete(jobId)
      }
      return next
    })
    // Track application_id separately so we don't invalidate queueItems
    setAppIdMap(prev => {
      const next = new Map(prev)
      if (appId) {
        next.set(jobId, appId)
      } else {
        next.delete(jobId)
      }
      return next
    })
  }, [])

  const handleHide = useCallback((jobId: string) => {
    invalidate('jdMatch')
    setJobs(prev => prev.filter(j => j.id !== jobId))
    setSelectedJobId(prev => prev === jobId ? null : prev)
  }, [])

  const [copiedJudge, setCopiedJudge] = useState(false)
  const [copiedDeepseek, setCopiedDeepseek] = useState(false)

  const copyJudgeCmd = () => {
    const cmd = `cd "<your-project-path>"; claude "Run the Kimi judge on all unjudged gradeable jobs (uses shared gradeable filter from src/utils/gradeable.py). Command: py scripts/kimi_judge.py --unscored --concurrency 1. Monitor progress and report results when done."`
    navigator.clipboard.writeText(cmd)
    setCopiedJudge(true)
    setTimeout(() => setCopiedJudge(false), 2000)
    toast('Kimi Judge command copied (unjudged gradeable jobs, sequential)')
  }

  const copyDeepseekCmd = () => {
    const cmd = `cd "<your-project-path>"; claude "Run the DeepSeek grader on all ungraded gradeable jobs (uses shared gradeable filter from src/utils/gradeable.py). Command: py scripts/deepseek_parallel_extract_grade.py --limit 500 --concurrency 5. Monitor progress and report results when done."`
    navigator.clipboard.writeText(cmd)
    setCopiedDeepseek(true)
    setTimeout(() => setCopiedDeepseek(false), 2000)
    toast('DeepSeek Grade command copied (ungraded gradeable jobs)')
  }

  return (
    <div className="p-6 max-w-6xl mx-auto space-y-6">
      {/* Header — renders immediately, even during loading */}
      <div>
        <h1 className="text-2xl font-bold text-gray-900">Match</h1>
        <p className="text-sm text-gray-500 mt-1">
          {loading ? 'Loading jobs...' : (
            <>
              {filteredItems.length} jobs (score 7+) &middot;{' '}
              {filteredItems.filter(q => q.matches.length > 0).length} graded,{' '}
              {filteredItems.filter(q => q.judgeReview !== null).length} judged,{' '}
              {(() => {
                const ungraded = filteredItems.filter(q => q.matches.length === 0)
                const noJd = ungraded.filter(q => !q.job.has_jd).length
                const failedFilter = ungraded.filter(q => q.job.has_jd && !q.job.passes_title_filter).length
                const gradeable = ungraded.length - noJd - failedFilter
                return `${ungraded.length} ungraded` + (ungraded.length > 0
                  ? ` — ${noJd} no JD, ${failedFilter} failed filter, ${gradeable} gradeable`
                  : '')
              })()}
            </>
          )}
        </p>
        {backgroundLoading && (
          <p className="text-xs text-blue-500 animate-pulse mt-0.5">
            Loading remaining jobs...
          </p>
        )}
      </div>

      {/* Filters */}
      <div className="flex items-center gap-4">
        <div className="flex items-center gap-1 bg-gray-100 rounded-lg p-1 w-fit">
          {([
            ['all', 'All'],
            ['austin', 'Austin'],
            ['sf_ny', 'SF & NY'],
            ['seattle', 'Seattle'],
            ['remote', 'Remote'],
          ] as [LocationFilter, string][]).map(([value, label]) => (
            <button
              key={value}
              onClick={() => setLocationFilter(value)}
              className={`px-3 py-1.5 text-sm font-medium rounded-md transition-colors ${
                locationFilter === value
                  ? 'bg-white text-gray-900 shadow-sm'
                  : 'text-gray-600 hover:text-gray-900'
              }`}
            >
              {label}
            </button>
          ))}
        </div>
        <Toggle label="Hide applied" enabled={hideApplied} onChange={setHideApplied} />
        <Toggle label="Hide below comp floor" enabled={hideUnderComp} onChange={setHideUnderComp} />
        <div className="relative">
          <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-gray-400" />
          <input
            type="text"
            value={companyFilter}
            onChange={(e) => setCompanyFilter(e.target.value)}
            placeholder="Company..."
            className="pl-8 pr-3 py-1.5 text-sm border border-gray-300 rounded-md w-40 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-transparent"
          />
        </div>
      </div>

      {/* Actions */}
      <div className="flex items-center gap-2">
        <button
          onClick={copyJudgeCmd}
          className="flex items-center gap-1.5 px-3 py-1.5 text-sm font-medium rounded-md transition-colors bg-gray-900 text-white hover:bg-gray-700"
        >
          {copiedJudge ? <ClipboardCheck className="w-3.5 h-3.5" /> : <Terminal className="w-3.5 h-3.5" />}
          {copiedJudge ? 'Copied!' : 'Kimi Judge'}
        </button>
        <button
          onClick={copyDeepseekCmd}
          className="flex items-center gap-1.5 px-3 py-1.5 text-sm font-medium rounded-md transition-colors border border-gray-300 bg-white text-gray-700 hover:bg-gray-50"
        >
          {copiedDeepseek ? <ClipboardCheck className="w-3.5 h-3.5" /> : <Terminal className="w-3.5 h-3.5" />}
          {copiedDeepseek ? 'Copied!' : 'DeepSeek Grade'}
        </button>
        <select
          value={modelFilter}
          onChange={(e) => setModelFilter(e.target.value)}
          className="px-2 py-1.5 text-sm border border-gray-300 rounded-md bg-white"
        >
          <option value="all">All models</option>
          {availableModels.map(m => (
            <option key={m} value={m}>{m}</option>
          ))}
        </select>
      </div>

      {/* Job Queue - capped height, scrollable (scroll container is inside JobQueue) */}
      {loading ? (
        <JdMatchSkeleton />
      ) : (
      <div className="rounded-lg border">
        <JobQueue
          jobs={filteredItems}
          selectedJobId={selectedJobId}
          onSelectJob={setSelectedJobId}
          stageMap={stageMap}
        />
      </div>
      )}

      {/* Detail Panel */}
      {selectedJob && selectedRequirements.length > 0 && (
        <RequirementDetail
          job={selectedJob}
          requirements={selectedRequirements}
          matches={selectedMatches}
          judgeReview={selectedJudgeReview}
          onOpenModal={setModalJob}
          travelPercent={selectedItem?.travelPercent ?? null}
          applicationId={appIdMap.get(selectedJob.id) ?? selectedJob.application_id}
          stage={stageMap.get(selectedJob.id) ?? null}
          onTrack={handleTrack}
          onHide={handleHide}
        />
      )}

      {selectedJob && selectedRequirements.length === 0 && (
        <div className="bg-white rounded-lg border p-6 space-y-4">
          <div className="flex items-center gap-2">
            <div className="flex items-center gap-2 mr-auto">
              <h2 className="text-xl font-bold">{selectedJob.title}</h2>
              <span className="text-gray-500">{selectedJob.company_name}</span>
            </div>
            <JobActions
              jobId={selectedJob.id}
              applicationId={appIdMap.get(selectedJob.id) ?? selectedJob.application_id}
              companyName={selectedJob.company_name || 'Unknown'}
              roleTitle={selectedJob.title}
              applyUrl={selectedJob.canonical_url}
              stage={stageMap.get(selectedJob.id) ?? null}
              onTrack={handleTrack}
              onHide={() => handleHide(selectedJob.id)}
            />
            <button
              onClick={() => setModalJob(selectedJob)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm font-medium rounded-md border border-gray-300 bg-white text-gray-700 hover:bg-gray-50 transition-colors"
            >
              <Info size={14} />
              Details
            </button>
            <button
              onClick={() => {
                const base = `cd "<your-project-path>"`
                const instruction = `"Read prompts/jd_requirement_match.md and run EXTRACT mode then GRADE mode. JOB_ID='${selectedJob.id}' MODEL='sonnet'"`
                navigator.clipboard.writeText(`${base}; claude --model sonnet ${instruction}`)
                setCopiedCli(true)
                setTimeout(() => setCopiedCli(false), 2000)
              }}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm font-medium rounded-md border border-gray-300 bg-white text-gray-700 hover:bg-gray-50 transition-colors"
            >
              {copiedCli ? <ClipboardCheck size={14} className="text-green-600" /> : <Terminal size={14} />}
              {copiedCli ? 'Copied!' : 'Extract + Grade'}
            </button>
            {selectedPostingUrl && (
              <a
                href={selectedPostingUrl}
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
            No requirements extracted for this job yet. Run the extract pipeline first.
          </div>
        </div>
      )}

      <JobDetailModal
        job={modalJob ? {
          ...modalJob,
          // Keep modal in sync with optimistic state
          application_id: appIdMap.get(modalJob.id) ?? modalJob.application_id,
          application_stage: stageMap.get(modalJob.id) ?? modalJob.application_stage,
        } : null}
        isOpen={modalJob !== null}
        onClose={() => setModalJob(null)}
        onJobTracked={handleTrack}
        onJobHidden={(jobId) => { handleHide(jobId); setModalJob(null) }}
        judgeReviewProp={modalJob ? judgeMap.get(modalJob.id) ?? null : null}
      />
    </div>
  )
}







