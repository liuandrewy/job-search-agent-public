'use client'

import { useEffect, useState, useMemo, useRef } from 'react'
import { supabase } from '@/lib/supabase'
import { Job } from '@/lib/types'
import { getCached, setCache, invalidate } from '@/lib/page-cache'
import { JobsTable } from '@/components/jobs-table'
import { JobsTableSkeleton } from '@/components/skeletons/jobs-table-skeleton'
import { SummaryBar } from '@/components/analytics/summary-bar'
import { SourceChips } from '@/components/analytics/source-chips'
import { getSourceLabel, getSourceColors, normalizeSource } from '@/components/analytics/source-colors'
import { CompanyCombobox } from '@/components/company-combobox'
import { Terminal, ClipboardCheck, EyeOff } from 'lucide-react'

function SourceFilterDropdown({
  availableSources,
  sourceFilter,
  setSourceFilter,
}: {
  availableSources: string[]
  sourceFilter: string[]
  setSourceFilter: (v: string[]) => void
}) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    function handleClick(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', handleClick)
    return () => document.removeEventListener('mousedown', handleClick)
  }, [])

  const noneSelected = sourceFilter.length === 1 && sourceFilter[0] === '__none__'
  const allSelected = sourceFilter.length === 0
  const realFilter = noneSelected ? [] : sourceFilter
  const count = allSelected ? availableSources.length : noneSelected ? 0 : realFilter.length

  function toggle(src: string) {
    if (allSelected) {
      // Was all — click one means "only this one"
      setSourceFilter([src])
    } else if (noneSelected) {
      // Was none — click one means "only this one"
      setSourceFilter([src])
    } else if (realFilter.includes(src)) {
      const next = realFilter.filter(s => s !== src)
      setSourceFilter(next.length === 0 ? ['__none__'] : next)
    } else {
      const next = [...realFilter, src]
      setSourceFilter(next.length >= availableSources.length ? [] : next)
    }
  }

  return (
    <div ref={ref} className="relative">
      <label className="block text-xs font-medium text-gray-500 mb-1">Source</label>
      <button
        type="button"
        onClick={() => setOpen(!open)}
        className="flex items-center gap-2 border rounded-md px-2.5 py-1.5 bg-white text-sm min-w-[140px] hover:bg-gray-50"
      >
        {allSelected ? (
          <span className="text-gray-700">All sources</span>
        ) : noneSelected ? (
          <span className="text-gray-400">None</span>
        ) : (
          <span className="text-gray-900">{count} selected</span>
        )}
        <svg className={`ml-auto w-4 h-4 text-gray-400 transition-transform ${open ? 'rotate-180' : ''}`} fill="none" viewBox="0 0 24 24" stroke="currentColor">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 9l-7 7-7-7" />
        </svg>
      </button>

      {open && (
        <div className="absolute z-50 mt-1 w-56 bg-white rounded-lg shadow-lg border border-gray-200 py-1">
          {/* Select All / Clear */}
          <div className="flex items-center justify-between px-3 py-1.5">
            <button
              type="button"
              onClick={() => setSourceFilter([])}
              className="text-xs text-blue-600 hover:text-blue-800 font-medium"
            >
              Select all
            </button>
            <button
              type="button"
              onClick={() => setSourceFilter(['__none__'])}
              className="text-xs text-gray-500 hover:text-gray-700 font-medium"
            >
              Clear all
            </button>
          </div>
          <div className="border-t border-gray-100 my-1" />

          {availableSources.map(src => {
            const selected = allSelected || realFilter.includes(src)
            const colors = getSourceColors(src)
            return (
              <button
                key={src}
                type="button"
                onClick={() => toggle(src)}
                className="w-full flex items-center gap-2.5 px-3 py-2 text-sm hover:bg-gray-50"
              >
                <div className={`w-4 h-4 rounded border flex items-center justify-center flex-shrink-0 ${
                  selected ? 'bg-blue-600 border-blue-600' : 'border-gray-300'
                }`}>
                  {selected && (
                    <svg className="w-3 h-3 text-white" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={3}>
                      <path strokeLinecap="round" strokeLinejoin="round" d="M5 13l4 4L19 7" />
                    </svg>
                  )}
                </div>
                <span className={`w-2 h-2 rounded-full flex-shrink-0 ${colors.dot}`} />
                <span className="text-gray-700">{getSourceLabel(src)}</span>
              </button>
            )
          })}
        </div>
      )}
    </div>
  )
}

// Debounce hook
function useDebounce<T>(value: T, delay: number): T {
  const [debouncedValue, setDebouncedValue] = useState<T>(value)

  useEffect(() => {
    const timer = setTimeout(() => setDebouncedValue(value), delay)
    return () => clearTimeout(timer)
  }, [value, delay])

  return debouncedValue
}

// Location bucket filter (matches DB location_bucket column)
type LocationBucketFilter = 'all' | 'austin' | 'sf_ny' | 'seattle' | 'remote'

// Search track filter (matches DB search_track column)
type SearchTrackFilter = 'all' | 'strategy_ops' | 'pm_agent_builder'

// Time filter options
type TimeFilter = '24h' | '7d' | '30d' | 'all'

export default function JobsPage() {
  const [jobs, setJobs] = useState<Job[]>([])
  const [coverageMap, setCoverageMap] = useState<Record<string, number>>({})
  const [loading, setLoading] = useState(true)

  // Search state (separate for debouncing)
  const [searchInput, setSearchInput] = useState('')
  const debouncedSearch = useDebounce(searchInput, 300)

  // Filter state (component-only, not URL-persisted)
  const [filters, setFilters] = useState({
    showHidden: false,
    appliedFilter: 'all',
    locationBucket: 'all' as LocationBucketFilter,
    searchTrack: 'all' as SearchTrackFilter,
    timeFilter: '7d' as TimeFilter,
  })

  // Sort state (URL-persisted) — initialize with SSR-safe defaults,
  // then hydrate from URL params in useEffect to avoid hydration mismatch
  const [sortColumn, setSortColumn] = useState<string | null>('first_seen_at')
  const [sortDirection, setSortDirection] = useState<'asc' | 'desc' | null>('desc')

  // Triage button state
  const [triageCount, setTriageCount] = useState<number>(0)
  const [triageCopied, setTriageCopied] = useState(false)

  // Hide triage fails button state
  const [hidingFails, setHidingFails] = useState(false)

  // Filter state (URL-persisted)
  const [sourceFilter, setSourceFilter] = useState<string[]>([])
  const [companyFilter, setCompanyFilter] = useState<string[]>([])

  // Hydrate URL params on mount (client-only)
  const [hydrated, setHydrated] = useState(false)
  useEffect(() => {
    const params = new URLSearchParams(window.location.search)

    const sort = params.get('sort')
    if (sort) setSortColumn(sort)

    const dir = params.get('dir')
    if (dir === 'asc' || dir === 'desc') setSortDirection(dir)

    const source = params.get('source')
    if (source) setSourceFilter(source.split(','))

    setHydrated(true)
  }, [])

  // Fetch unscored triage count on mount
  useEffect(() => {
    supabase
      .from('jobs')
      .select('id', { count: 'exact', head: true })
      .eq('is_hidden', false)
      .not('location_bucket', 'is', null)
      .is('duplicate_of', null)
      .is('resume_fit_score', null)
      .eq('passes_title_filter', true)
      .then(({ count }) => {
        setTriageCount(count ?? 0)
      })
  }, [])

  function copyTriageCommand() {
    const base = `cd "<your-project-path>"`
    const instruction = `"Read prompts/resume_triage.md and execute every instruction in it."`
    navigator.clipboard.writeText(`${base}; claude --model opus ${instruction}`)
    setTriageCopied(true)
    setTimeout(() => setTriageCopied(false), 3000)
  }

  // Sync sort/filter to URL (only after hydration to avoid clobbering URL params)
  useEffect(() => {
    if (!hydrated) return
    const params = new URLSearchParams(window.location.search)

    // Clear managed params
    params.delete('sort')
    params.delete('dir')
    params.delete('source')

    if (sortColumn) {
      params.set('sort', sortColumn)
      if (sortDirection) params.set('dir', sortDirection)
    }

    // Source: omit when all (empty)
    if (sourceFilter.length > 0) {
      params.set('source', sourceFilter.join(','))
    }

    const qs = params.toString()
    const url = qs ? `${window.location.pathname}?${qs}` : window.location.pathname
    window.history.replaceState(null, '', url)
  }, [hydrated, sortColumn, sortDirection, sourceFilter])

  // Sort handler: click cycles desc → asc → clear
  function handleSort(column: string) {
    if (sortColumn === column) {
      if (sortDirection === 'desc') {
        setSortDirection('asc')
      } else {
        setSortColumn(null)
        setSortDirection(null)
      }
    } else {
      setSortColumn(column)
      setSortDirection('desc')
    }
  }

  const refreshTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  // Clean up debounce timer on unmount
  useEffect(() => {
    return () => {
      if (refreshTimerRef.current) clearTimeout(refreshTimerRef.current)
    }
  }, [])

  // Refetch when DB-pushed filters change
  useEffect(() => {
    fetchJobs()
  }, [filters.showHidden, filters.timeFilter, filters.locationBucket, filters.searchTrack])

  async function fetchJobs(options?: { silent?: boolean }) {
    const silent = options?.silent ?? false
    const cacheKey = `jobs:${filters.timeFilter}:${filters.locationBucket}:${filters.searchTrack}:${filters.showHidden}`
    let hasCacheHit = false

    if (!silent) {
      const cached = getCached<{ jobs: Job[], coverageMap: Record<string, number> }>(cacheKey, 30_000)
      if (cached) {
        setJobs(cached.jobs)
        setCoverageMap(cached.coverageMap)
        setLoading(false)
        hasCacheHit = true
      }
    }

    if (!silent && !hasCacheHit) setLoading(true)

    // Only fetch columns actually used by the jobs table UI.
    // Dropped: description_snippet, fit_category, external_id, enriched_at, notes,
    // last_seen_at, created_at, updated_at, team, resume_scored_at, resume_role_fit,
    // resume_seniority_fit, resume_industry_fit, resume_skills_fit,
    // resume_description_quality, resume_seniority_match, resume_salary_available
    const JOBS_LIST_COLUMNS = `
      id, company_id, company_name, title, location, location_normalized, canonical_url,
      source, first_seen_at, posted_at, resume_fit_score, location_bucket,
      search_track, salary_text, salary_min, salary_max, salary_currency,
      is_applied, application_id, department, employment_type, role_tier,
      is_hidden, is_remote, flagged_for_rescore, duplicate_of, companies(name)
    `
    // Compute time filter cutoff
    let cutoffISO: string | null = null
    if (filters.timeFilter !== 'all') {
      const now = Date.now()
      const ms = filters.timeFilter === '24h' ? 86400000
        : filters.timeFilter === '7d' ? 7 * 86400000
        : 30 * 86400000
      cutoffISO = new Date(now - ms).toISOString()
    }

    // When filters narrow the result set, a single query with .limit(1000) is sufficient.
    // Only paginate for "All time" (which can exceed 1000 rows).
    const usesPagination = filters.timeFilter === 'all'
    const PAGE_SIZE = 500
    const MAX_ROWS = 3000
    let allData: Record<string, unknown>[] = []
    let fetchError: { message?: string; code?: string } | null = null

    function buildQuery(offset: number, limit: number) {
      let query = supabase
        .from('jobs')
        .select(JOBS_LIST_COLUMNS)
        .order('first_seen_at', { ascending: false, nullsFirst: false })
        .is('duplicate_of', null)

      if (!filters.showHidden) {
        query = query.eq('is_hidden', false)
      }

      // Push filters to DB
      if (cutoffISO) {
        query = query.gte('first_seen_at', cutoffISO)
      }
      if (filters.locationBucket !== 'all') {
        query = query.eq('location_bucket', filters.locationBucket)
      }
      if (filters.searchTrack !== 'all') {
        query = query.eq('search_track', filters.searchTrack)
      }

      if (usesPagination) {
        query = query.range(offset, offset + limit - 1)
      } else {
        query = query.limit(1000)
      }

      return query
    }

    // Retry once on statement timeout (can happen during DB load spikes)
    for (let attempt = 0; attempt < 2; attempt++) {
      allData = []
      fetchError = null

      if (usesPagination) {
        for (let offset = 0; offset < MAX_ROWS; offset += PAGE_SIZE) {
          const { data: page, error } = await buildQuery(offset, PAGE_SIZE)
          if (error) { fetchError = error; break }
          allData = allData.concat(page || [])
          if (!page || page.length < PAGE_SIZE) break
        }
      } else {
        const { data: page, error } = await buildQuery(0, 1000)
        if (error) { fetchError = error }
        else { allData = page || [] }
      }

      if (fetchError) {
        const msg = fetchError.message || fetchError.code || ''
        if (attempt === 0 && msg.includes('timeout')) {
          console.warn('Jobs query timed out, retrying...')
          continue
        }
        console.error('Error fetching jobs:', msg || JSON.stringify(fetchError))
        if (!silent) setLoading(false)
        return
      }
      break
    }

    const data = allData

    // Get all application IDs from jobs
    const jobsWithApps = (data || []).filter((j: Record<string, unknown>) => j.application_id)
    const appIds = jobsWithApps.map((j: Record<string, unknown>) => j.application_id as string)

    // Fetch application stages if there are any
    let appStages: Record<string, string> = {}
    if (appIds.length > 0) {
      const { data: apps } = await supabase
        .from('applications')
        .select('id, stage')
        .in('id', appIds)

      if (apps) {
        appStages = Object.fromEntries(apps.map(a => [a.id, a.stage]))
      }
    }

    // Transform data to include application_stage
    const transformedJobs = (data || []).map((job: Record<string, unknown>) => ({
      ...job,
      application_stage: job.application_id ? appStages[job.application_id as string] || null : null,
    })) as Job[]

    // Fetch coverage via single RPC (replaces 5 sequential chunked queries)
    const jobIds = transformedJobs.map(j => j.id)
    const newCoverageMap: Record<string, number> = {}
    if (jobIds.length > 0) {
      const { data: coverageRows } = await supabase.rpc('get_coverage_map', { p_job_ids: jobIds })
      for (const row of (coverageRows || [])) {
        newCoverageMap[row.job_id] = row.coverage
      }
    }
    setCoverageMap(newCoverageMap)

    setJobs(transformedJobs)
    setCache(cacheKey, { jobs: transformedJobs, coverageMap: newCoverageMap })
    if (!silent) setLoading(false)
  }

  // Schedule a debounced silent background refetch (5s after last action)
  function scheduleSilentRefresh() {
    if (refreshTimerRef.current) clearTimeout(refreshTimerRef.current)
    refreshTimerRef.current = setTimeout(() => {
      fetchJobs({ silent: true })
    }, 5000)
  }

  // Local state mutation handlers — instant UI updates without loading flash
  function handleJobHidden(jobId: string) {
    invalidate('jobs')
    setJobs(prev => prev.filter(j => j.id !== jobId))
    scheduleSilentRefresh()
  }

  function handleJobTracked(jobId: string, stage: string | null, appId: string | null) {
    invalidate('jobs')
    setJobs(prev => prev.map(j =>
      j.id === jobId ? { ...j, application_stage: stage, application_id: appId } : j
    ))
    scheduleSilentRefresh()
  }

  function handleJobRescored(jobId: string) {
    invalidate('jobs')
    setJobs(prev => prev.map(j =>
      j.id === jobId ? { ...j, flagged_for_rescore: true } : j
    ))
    scheduleSilentRefresh()
  }

  function handleToggleHidden(jobId: string, hidden: boolean) {
    invalidate('jobs')
    supabase.from('jobs').update({ is_hidden: hidden }).eq('id', jobId)
    if (hidden && !filters.showHidden) {
      // Remove from list when hiding (if not showing hidden jobs)
      setJobs(prev => prev.filter(j => j.id !== jobId))
    } else {
      setJobs(prev => prev.map(j => j.id === jobId ? { ...j, is_hidden: hidden } : j))
    }
    scheduleSilentRefresh()
  }

  // Count of visible triage fails in loaded jobs
  const triageFailCount = useMemo(() => {
    return jobs.filter(j => j.resume_fit_score !== null && j.resume_fit_score < 6).length
  }, [jobs])

  async function hideTriageFails() {
    setHidingFails(true)
    try {
      const res = await fetch('/api/jobs/hide-triage-fails', { method: 'POST' })
      if (res.ok) {
        // Optimistically remove triage fails from local state
        invalidate('jobs')
        setJobs(prev => prev.filter(j => j.resume_fit_score === null || j.resume_fit_score >= 6))
        scheduleSilentRefresh()
      }
    } finally {
      setHidingFails(false)
    }
  }

  // Available sources (computed from all loaded jobs, before filtering), normalized
  const availableSources = useMemo(() => {
    const sources = new Set(jobs.map(j => j.source ? normalizeSource(j.source) : null).filter(Boolean))
    return Array.from(sources).sort() as string[]
  }, [jobs])

  // Available companies (computed from all loaded jobs, before filtering)
  const availableCompanies = useMemo(() => {
    const names = new Set(jobs.map(j => j.company_name).filter(Boolean))
    return Array.from(names).sort((a, b) => a.localeCompare(b)) as string[]
  }, [jobs])

  // Client-side filtering + sorting
  const filteredJobs = useMemo(() => {
    let result = [...jobs]

    // Source filter (from header), normalize before comparing
    if (sourceFilter.length > 0) {
      result = result.filter(job => job.source && sourceFilter.includes(normalizeSource(job.source)))
    }

    // Company filter
    if (companyFilter.length > 0) {
      result = result.filter(job => companyFilter.includes(job.company_name))
    }

    // Applied filter
    if (filters.appliedFilter !== 'all') {
      const isApplied = filters.appliedFilter === 'applied'
      result = result.filter(job => job.is_applied === isApplied)
    }

    // Note: location bucket, search track, and time filters are now pushed to DB query.
    // They are NOT applied client-side.

    // Text search (on all visible fields)
    if (debouncedSearch.trim()) {
      const search = debouncedSearch.toLowerCase().trim()
      result = result.filter(job => {
        const searchFields = [
          job.title,
          job.company_name,
          job.companies?.name,
          job.location,
          job.department,
          job.source,
          job.salary_text,
          job.application_stage,
        ]
        return searchFields.some(field =>
          field && field.toLowerCase().includes(search)
        )
      })
    }

    // Sorting
    if (sortColumn && sortDirection) {
      result.sort((a, b) => {
        let aVal: string | number
        let bVal: string | number

        switch (sortColumn) {
          case 'title':
            aVal = (a.title || '').toLowerCase()
            bVal = (b.title || '').toLowerCase()
            break
          case 'company_name':
            aVal = (a.companies?.name || a.company_name || '').toLowerCase()
            bVal = (b.companies?.name || b.company_name || '').toLowerCase()
            break
          case 'location':
            aVal = (a.location_normalized || a.location || '').toLowerCase()
            bVal = (b.location_normalized || b.location || '').toLowerCase()
            break
          case 'coverage':
            aVal = coverageMap[a.id] ?? -1
            bVal = coverageMap[b.id] ?? -1
            break
          case 'source':
            aVal = (a.source || '').toLowerCase()
            bVal = (b.source || '').toLowerCase()
            break
          case 'posted_at':
            aVal = new Date(a.posted_at || a.first_seen_at).getTime()
            bVal = new Date(b.posted_at || b.first_seen_at).getTime()
            break
          case 'first_seen_at':
            aVal = new Date(a.first_seen_at).getTime()
            bVal = new Date(b.first_seen_at).getTime()
            break
          case 'resume_fit_score':
            aVal = a.resume_fit_score ?? -1
            bVal = b.resume_fit_score ?? -1
            break
          default:
            return 0
        }

        if (aVal < bVal) return sortDirection === 'asc' ? -1 : 1
        if (aVal > bVal) return sortDirection === 'asc' ? 1 : -1
        return 0
      })
    }

    return result
  }, [jobs, filters, debouncedSearch, sortColumn, sortDirection, sourceFilter, companyFilter])

  // Listen for jobs-updated events from GlobalFab
  useEffect(() => {
    function onJobsUpdated() { fetchJobs() }
    window.addEventListener('jobs-updated', onJobsUpdated)
    return () => window.removeEventListener('jobs-updated', onJobsUpdated)
  }, [])

  return (
    <div>
      <div className="flex items-center gap-3 mb-4">
        <h1 className="text-2xl font-bold">Discovered Jobs</h1>
        <button
          onClick={copyTriageCommand}
          disabled={triageCount === 0}
          className="flex items-center gap-2 px-4 py-1.5 text-sm rounded-md bg-amber-600 text-white hover:bg-amber-700 disabled:opacity-50 disabled:cursor-not-allowed font-medium"
        >
          {triageCopied ? (
            <>
              <ClipboardCheck size={14} />
              Copied!
            </>
          ) : (
            <>
              <Terminal size={14} />
              Sanitize + Opus Triage {triageCount > 0 && triageCount}
            </>
          )}
        </button>
        <button
          onClick={hideTriageFails}
          disabled={triageFailCount === 0 || hidingFails}
          className="flex items-center gap-2 px-4 py-1.5 text-sm rounded-md bg-red-600 text-white hover:bg-red-700 disabled:opacity-50 disabled:cursor-not-allowed font-medium"
        >
          <EyeOff size={14} />
          {hidingFails ? 'Hiding...' : `Hide Triage Fails${triageFailCount > 0 ? ` (${triageFailCount})` : ''}`}
        </button>
      </div>

      {/* Summary Bar and Source Chips */}
      {jobs.length > 0 && (
        <>
          <SummaryBar />
          <SourceChips jobs={jobs} />
        </>
      )}

      {/* Filter Bar - Row 1: Search */}
      <div className="mb-2">
        <input
          type="text"
          placeholder="Search all fields..."
          value={searchInput}
          onChange={(e) => setSearchInput(e.target.value)}
          className="w-full max-w-sm border rounded-md px-3 py-1.5 bg-white text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-transparent"
        />
      </div>

      {/* Filter Bar - Row 2: Filters + Actions */}
      <div className="mb-3 flex flex-wrap gap-3 items-end">
        {/* Location Bucket - Toggle Buttons */}
        <div>
          <label className="block text-xs font-medium text-gray-500 mb-1">Location</label>
          <div className="inline-flex rounded-md">
            <button
              type="button"
              onClick={() => setFilters({ ...filters, locationBucket: 'all' })}
              className={`px-2.5 py-1.5 text-sm rounded-l-md border ${
                filters.locationBucket === 'all'
                  ? 'bg-blue-600 text-white border-blue-600 z-10'
                  : 'bg-white text-gray-700 border-gray-300 hover:bg-gray-50'
              }`}
            >
              All
            </button>
            <button
              type="button"
              onClick={() => setFilters({ ...filters, locationBucket: 'austin' })}
              className={`px-2.5 py-1.5 text-sm border-t border-b border-r -ml-px ${
                filters.locationBucket === 'austin'
                  ? 'bg-blue-600 text-white border-blue-600 z-10'
                  : 'bg-white text-gray-700 border-gray-300 hover:bg-gray-50'
              }`}
            >
              Austin
            </button>
            <button
              type="button"
              onClick={() => setFilters({ ...filters, locationBucket: 'sf_ny' })}
              className={`px-2.5 py-1.5 text-sm border-t border-b border-r -ml-px ${
                filters.locationBucket === 'sf_ny'
                  ? 'bg-blue-600 text-white border-blue-600 z-10'
                  : 'bg-white text-gray-700 border-gray-300 hover:bg-gray-50'
              }`}
            >
              SF/NY
            </button>
            <button
              type="button"
              onClick={() => setFilters({ ...filters, locationBucket: 'seattle' })}
              className={`px-2.5 py-1.5 text-sm border-t border-b border-r -ml-px ${
                filters.locationBucket === 'seattle'
                  ? 'bg-blue-600 text-white border-blue-600 z-10'
                  : 'bg-white text-gray-700 border-gray-300 hover:bg-gray-50'
              }`}
            >
              Seattle
            </button>
            <button
              type="button"
              onClick={() => setFilters({ ...filters, locationBucket: 'remote' })}
              className={`px-2.5 py-1.5 text-sm rounded-r-md border-t border-r border-b -ml-px ${
                filters.locationBucket === 'remote'
                  ? 'bg-blue-600 text-white border-blue-600 z-10'
                  : 'bg-white text-gray-700 border-gray-300 hover:bg-gray-50'
              }`}
            >
              Remote
            </button>
          </div>
        </div>

        {/* Search Track */}
        <div>
          <label className="block text-xs font-medium text-gray-500 mb-1">Track</label>
          <select
            value={filters.searchTrack}
            onChange={(e) => setFilters({ ...filters, searchTrack: e.target.value as SearchTrackFilter })}
            className="border rounded-md px-2 py-1.5 bg-white text-sm"
          >
            <option value="all">All tracks</option>
            <option value="strategy_ops">Strategy & Ops</option>
            <option value="pm_agent_builder">PM & Agent Builder</option>
          </select>
        </div>

        {/* Time Filter */}
        <div>
          <label className="block text-xs font-medium text-gray-500 mb-1">Time</label>
          <select
            value={filters.timeFilter}
            onChange={(e) => setFilters({ ...filters, timeFilter: e.target.value as TimeFilter })}
            className="border rounded-md px-2 py-1.5 bg-white text-sm"
          >
            <option value="24h">24 hours</option>
            <option value="7d">7 days</option>
            <option value="30d">30 days</option>
            <option value="all">All time</option>
          </select>
        </div>

        {/* Visibility */}
        <div>
          <label className="block text-xs font-medium text-gray-500 mb-1">Show</label>
          <select
            value={filters.showHidden ? 'all' : 'visible'}
            onChange={(e) => setFilters({ ...filters, showHidden: e.target.value === 'all' })}
            className="border rounded-md px-2 py-1.5 bg-white text-sm"
          >
            <option value="visible">Visible</option>
            <option value="all">+ Hidden</option>
          </select>
        </div>

        {/* Applied */}
        <div>
          <label className="block text-xs font-medium text-gray-500 mb-1">Applied</label>
          <select
            value={filters.appliedFilter}
            onChange={(e) => setFilters({ ...filters, appliedFilter: e.target.value })}
            className="border rounded-md px-2 py-1.5 bg-white text-sm"
          >
            <option value="all">All</option>
            <option value="not_applied">No</option>
            <option value="applied">Yes</option>
          </select>
        </div>

        {/* Source Filter */}
        <SourceFilterDropdown
          availableSources={availableSources}
          sourceFilter={sourceFilter}
          setSourceFilter={setSourceFilter}
        />

        {/* Company Filter */}
        <div>
          <label className="block text-xs font-medium text-gray-500 mb-1">Company</label>
          <CompanyCombobox
            companies={availableCompanies}
            selected={companyFilter}
            onSelect={setCompanyFilter}
          />
        </div>

        {/* Job Count - inline */}
        <div className="text-sm text-gray-500 py-1.5">
          {filteredJobs.length} job{filteredJobs.length !== 1 ? 's' : ''}
        </div>

      </div>

      {loading ? (
        <JobsTableSkeleton />
      ) : (
        <JobsTable
          jobs={filteredJobs}
          coverageMap={coverageMap}
          onToggleHidden={handleToggleHidden}
          onTrack={handleJobTracked}
          onHide={handleJobHidden}
          onRescore={handleJobRescored}
          sortColumn={sortColumn}
          sortDirection={sortDirection}
          onSort={handleSort}
        />
      )}

    </div>
  )
}
