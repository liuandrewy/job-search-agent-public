'use client'

import { useState, useEffect, useCallback } from 'react'
import { Loader2 } from 'lucide-react'
import { SourceCard } from '@/components/source-card'

interface SourceParameter {
  id: string
  source: string
  parameter_key: string
  parameter_value: unknown
  description: string | null
  updated_at: string
  updated_by: string
}

const SOURCE_ORDER = ['greenhouse', 'lever', 'ashby', 'workday', 'builtin', 'indeed', 'wellfound', 'yc', 'global_filters', 'scoring']

const SOURCE_NAMES: Record<string, string> = {
  greenhouse: 'Greenhouse',
  lever: 'Lever',
  ashby: 'Ashby',
  workday: 'Workday',
  builtin: 'BuiltIn',
  indeed: 'Indeed',
  wellfound: 'Wellfound',
  yc: 'YC Discovery',
  global_filters: 'Global Filters',
  scoring: 'Scoring',
}

const STATS_KEY_MAP: Record<string, string> = {
  greenhouse: 'greenhouse_api',
  lever: 'lever_api',
  ashby: 'ashby_api',
  workday: 'workday_api',
  builtin: 'builtin',
  indeed: 'indeed',
  wellfound: 'wellfound',
  yc: 'yc_discovered',
}

const TABS = ['All', 'Greenhouse', 'Lever', 'Ashby', 'Workday', 'BuiltIn', 'Indeed', 'Wellfound', 'YC Discovery', 'Global Filters', 'Scoring']

function tabToSource(tab: string): string | null {
  if (tab === 'All') return null
  for (const [key, name] of Object.entries(SOURCE_NAMES)) {
    if (name === tab) return key
  }
  return null
}

export default function SourcesPage() {
  const [parameters, setParameters] = useState<Record<string, SourceParameter[]>>({})
  const [stats, setStats] = useState<Record<string, unknown> | null>(null)
  const [errors, setErrors] = useState<Record<string, Array<{ message: string; error_type: string; created_at: string }>>>({})
  const [loading, setLoading] = useState(true)
  const [activeTab, setActiveTab] = useState('All')

  const fetchAll = useCallback(async () => {
    const [paramRes, statsRes, errorsRes] = await Promise.all([
      fetch('/api/sources'),
      fetch('/api/sources/stats'),
      fetch('/api/sources/errors'),
    ])

    const paramData = await paramRes.json()
    const statsData = await statsRes.json()
    const errorsData = await errorsRes.json()

    setParameters(paramData.sources || {})
    setStats(statsData.stats || null)
    setErrors(errorsData.errors || {})
    setLoading(false)
  }, [])

  useEffect(() => {
    fetchAll()
  }, [fetchAll])

  async function handleSave(id: string, value: unknown) {
    const res = await fetch('/api/sources', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id, parameter_value: value }),
    })

    if (!res.ok) {
      const data = await res.json()
      console.error('Failed to save:', data.error)
    }

    await fetchAll()
  }

  const activeFilter = tabToSource(activeTab)
  const visibleSources = SOURCE_ORDER.filter((source) => {
    if (activeFilter) return source === activeFilter
    return source in parameters
  })

  if (loading) {
    return (
      <div className="flex items-center justify-center py-12">
        <Loader2 className="animate-spin text-gray-400" size={24} />
      </div>
    )
  }

  const hasSources = Object.keys(parameters).length > 0

  return (
    <div>
      <div className="mb-6">
        <h1 className="text-2xl font-bold">Source Configuration</h1>
        <p className="text-sm text-gray-500 mt-1">
          Manage pipeline source parameters and view run statistics
        </p>
      </div>

      {/* Filter tabs */}
      <div className="flex flex-wrap gap-2 mb-6">
        {TABS.map((tab) => (
          <button
            key={tab}
            onClick={() => setActiveTab(tab)}
            className={`px-3 py-1 rounded-full text-sm cursor-pointer ${
              activeTab === tab
                ? 'bg-blue-100 text-blue-700'
                : 'bg-gray-100 text-gray-600 hover:bg-gray-200'
            }`}
          >
            {tab}
          </button>
        ))}
      </div>

      {/* Source cards */}
      {!hasSources ? (
        <div className="text-center py-12 text-gray-500">
          <p className="text-lg font-medium mb-2">No source parameters configured</p>
          <p className="text-sm">Run the seed script to populate source parameters.</p>
        </div>
      ) : visibleSources.length === 0 ? (
        <div className="text-center py-12 text-gray-500">
          <p className="text-sm">No parameters found for this source.</p>
        </div>
      ) : (
        <div className="grid gap-6 md:grid-cols-2">
          {visibleSources.map((source) => {
            const params = parameters[source]
            if (!params) return null

            const statsKey = STATS_KEY_MAP[source]
            const sourceStats = statsKey && stats && typeof stats === 'object'
              ? (stats as Record<string, Record<string, unknown>>)[statsKey] ?? null
              : null

            return (
              <SourceCard
                key={source}
                source={source}
                displayName={SOURCE_NAMES[source] || source}
                parameters={params}
                stats={sourceStats as Record<string, unknown> | null}
                errors={errors[source]}
                onSave={handleSave}
              />
            )
          })}
        </div>
      )}
    </div>
  )
}
