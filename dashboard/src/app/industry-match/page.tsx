'use client'

import { useEffect, useState, useMemo } from 'react'
import { supabase } from '@/lib/supabase'
import { Job } from '@/lib/types'
import { Loading } from '@/components/loading'
import { JobDetailModal } from '@/components/job-detail-modal'
import {
  IndustryTier,
  TIER_LABELS,
  classifyCompany,
} from '@/lib/industry-classification'
import { CompanyRow } from './components/company-row'

type TierFilter = IndustryTier | 'all'

const JOBS_LIST_COLUMNS = `
  id, company_id, company_name, title, location, location_normalized, canonical_url,
  source, fit_category, external_id, enriched_at, is_hidden, is_applied,
  notes, first_seen_at, last_seen_at, created_at, updated_at, posted_at, department, team,
  employment_type, is_remote, role_tier, salary_min, salary_max, salary_currency, salary_text,
  application_id, location_bucket, search_track, passes_title_filter, resume_fit_score,
  resume_fit_reasoning, resume_scored_at, resume_role_fit, resume_seniority_fit,
  resume_industry_fit, resume_skills_fit, resume_energy_fit,
  resume_autonomy_fit, resume_sustainability_fit,
  resume_likelihood_score, resume_description_quality,
  resume_seniority_match, resume_salary_available, resume_scored_by,
  duplicate_of, flagged_for_rescore, resume_skills_gap, triage_verdict
`

interface CompanyGroup {
  companyName: string
  tier: IndustryTier
  description: string
  jobs: Job[]
  bestScore: number
}

export default function IndustryMatchPage() {
  const [allJobs, setAllJobs] = useState<Job[]>([])
  const [loading, setLoading] = useState(true)
  const [selectedJob, setSelectedJob] = useState<Job | null>(null)
  const [expandedCompanies, setExpandedCompanies] = useState<Set<string>>(new Set())
  const [tierFilter, setTierFilter] = useState<TierFilter>('all')

  useEffect(() => {
    fetchJobs()
  }, [])

  async function fetchJobs() {
    setLoading(true)

    const { data, error } = await supabase
      .from('jobs')
      .select(JOBS_LIST_COLUMNS)
      .eq('triage_verdict', 'PASS')
      .eq('is_hidden', false)
      .is('duplicate_of', null)
      .order('resume_fit_score', { ascending: false })
      .limit(1000)

    if (error) {
      console.error('Error fetching jobs:', error.message)
      setLoading(false)
      return
    }

    // Filter to only companies in our classification
    const classified = (data || []).filter((j: Record<string, unknown>) =>
      classifyCompany((j.company_name as string) || '')
    ) as Job[]

    setAllJobs(classified)
    setLoading(false)
  }

  // Group jobs by company, then by tier
  const companyGroups = useMemo(() => {
    const groupMap = new Map<string, CompanyGroup>()

    for (const job of allJobs) {
      const name = job.company_name || 'Unknown'
      const cls = classifyCompany(name)
      if (!cls) continue

      const existing = groupMap.get(name)
      if (existing) {
        existing.jobs.push(job)
        existing.bestScore = Math.max(existing.bestScore, job.resume_fit_score ?? 0)
      } else {
        groupMap.set(name, {
          companyName: name,
          tier: cls.tier,
          description: cls.description,
          jobs: [job],
          bestScore: job.resume_fit_score ?? 0,
        })
      }
    }

    // Sort companies by best score descending
    return Array.from(groupMap.values()).sort((a, b) => b.bestScore - a.bestScore)
  }, [allJobs])

  // Filter by tier
  const filteredGroups = useMemo(() => {
    if (tierFilter === 'all') return companyGroups
    return companyGroups.filter(g => g.tier === tierFilter)
  }, [companyGroups, tierFilter])

  // Group by tier for section rendering
  const tierSections = useMemo(() => {
    const tiers: IndustryTier[] = [1, 2, 3]
    return tiers.map(tier => {
      const groups = filteredGroups.filter(g => g.tier === tier)
      const jobCount = groups.reduce((sum, g) => sum + g.jobs.length, 0)
      return { tier, groups, companyCount: groups.length, jobCount }
    }).filter(s => s.groups.length > 0)
  }, [filteredGroups])

  // Summary stats
  const totalCompanies = filteredGroups.length
  const totalJobs = filteredGroups.reduce((sum, g) => sum + g.jobs.length, 0)

  function toggleCompany(name: string) {
    setExpandedCompanies(prev => {
      const next = new Set(prev)
      if (next.has(name)) next.delete(name)
      else next.add(name)
      return next
    })
  }

  function handleJobHidden(jobId: string) {
    setAllJobs(prev => prev.filter(j => j.id !== jobId))
    setSelectedJob(null)
  }

  const tierColors: Record<IndustryTier, { bg: string; border: string; text: string; badge: string }> = {
    1: { bg: 'bg-blue-50', border: 'border-blue-200', text: 'text-blue-800', badge: 'bg-blue-100 text-blue-700' },
    2: { bg: 'bg-purple-50', border: 'border-purple-200', text: 'text-purple-800', badge: 'bg-purple-100 text-purple-700' },
    3: { bg: 'bg-amber-50', border: 'border-amber-200', text: 'text-amber-800', badge: 'bg-amber-100 text-amber-700' },
  }

  if (loading) return <Loading />

  return (
    <div className="p-6 max-w-5xl mx-auto space-y-6">
      {/* Header */}
      <div>
        <h1 className="text-2xl font-bold text-gray-900">Industry Match</h1>
        <p className="text-sm text-gray-500 mt-1">
          {totalCompanies} companies, {totalJobs} jobs scored 7+ across logistics-adjacent tiers
        </p>
      </div>

      {/* Tier filter toggles */}
      <div className="flex items-center gap-2">
        <button
          onClick={() => setTierFilter('all')}
          className={`px-3 py-1.5 rounded-full text-sm font-medium transition-colors ${
            tierFilter === 'all'
              ? 'bg-gray-900 text-white'
              : 'bg-gray-100 text-gray-600 hover:bg-gray-200'
          }`}
        >
          All
        </button>
        {([1, 2, 3] as IndustryTier[]).map(tier => {
          const tierCount = companyGroups.filter(g => g.tier === tier).length
          return (
            <button
              key={tier}
              onClick={() => setTierFilter(tier)}
              className={`px-3 py-1.5 rounded-full text-sm font-medium transition-colors ${
                tierFilter === tier
                  ? `${tierColors[tier].badge} ring-1 ring-current`
                  : 'bg-gray-100 text-gray-600 hover:bg-gray-200'
              }`}
            >
              Tier {tier} ({tierCount})
            </button>
          )
        })}
      </div>

      {/* Tier sections */}
      {tierSections.map(({ tier, groups, companyCount, jobCount }) => (
        <div key={tier} className="space-y-3">
          {/* Section header */}
          <div className={`flex items-center gap-3 px-4 py-2.5 rounded-lg ${tierColors[tier].bg} ${tierColors[tier].border} border`}>
            <span className={`text-sm font-bold ${tierColors[tier].text}`}>
              Tier {tier}: {TIER_LABELS[tier].label}
            </span>
            <span className="text-xs text-gray-500">
              {companyCount} {companyCount === 1 ? 'company' : 'companies'}, {jobCount} {jobCount === 1 ? 'job' : 'jobs'}
            </span>
          </div>

          {/* Company rows */}
          <div className="space-y-2">
            {groups.map(group => (
              <CompanyRow
                key={group.companyName}
                companyName={group.companyName}
                classification={{ tier: group.tier, description: group.description }}
                jobs={group.jobs}
                isExpanded={expandedCompanies.has(group.companyName)}
                onToggle={() => toggleCompany(group.companyName)}
                onSelectJob={setSelectedJob}
              />
            ))}
          </div>
        </div>
      ))}

      {filteredGroups.length === 0 && (
        <div className="text-center py-12 text-gray-500">
          No companies found for the selected tier filter.
        </div>
      )}

      {/* Job detail modal */}
      <JobDetailModal
        job={selectedJob}
        isOpen={!!selectedJob}
        onClose={() => setSelectedJob(null)}
        onJobHidden={handleJobHidden}
      />
    </div>
  )
}
