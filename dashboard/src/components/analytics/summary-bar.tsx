'use client'

import { useEffect, useState } from 'react'
import { Activity, Sparkles, Clock } from 'lucide-react'
import { supabase } from '@/lib/supabase'
import { formatDistanceToNow } from 'date-fns'

interface PipelineRun {
  started_at: string
  status: string
}

interface Stats {
  activeJobs: number
  triagePass: number
  newToday: number
}

interface SummaryBarProps {
  /** Pre-computed stats from parent page — skips 4 redundant Supabase queries */
  precomputed?: {
    activeJobs?: number
    triagePass?: number
    newToday?: number
    lastRun?: PipelineRun | null
  }
}

export function SummaryBar({ precomputed }: SummaryBarProps = {}) {
  const [lastRun, setLastRun] = useState<PipelineRun | null>(precomputed?.lastRun ?? null)
  const [stats, setStats] = useState<Stats>({
    activeJobs: precomputed?.activeJobs ?? 0,
    triagePass: precomputed?.triagePass ?? 0,
    newToday: precomputed?.newToday ?? 0,
  })

  useEffect(() => {
    // Skip fetch if all stats provided by parent
    if (precomputed?.activeJobs != null && precomputed?.triagePass != null
        && precomputed?.newToday != null && precomputed?.lastRun !== undefined) {
      return
    }

    async function fetchStats() {
      // All queries run in parallel
      const todayStart = new Date()
      todayStart.setHours(0, 0, 0, 0)

      const [activeRes, scored7Res, newTodayRes, lastRunRes] = await Promise.all([
        // Active (non-hidden) jobs
        supabase
          .from('jobs')
          .select('id', { count: 'exact', head: true })
          .eq('is_hidden', false),
        // Triage PASS
        supabase
          .from('jobs')
          .select('id', { count: 'exact', head: true })
          .eq('is_hidden', false)
          .eq('triage_verdict', 'PASS'),
        // New today
        supabase
          .from('jobs')
          .select('id', { count: 'exact', head: true })
          .gte('first_seen_at', todayStart.toISOString()),
        // Last pipeline run
        supabase
          .from('pipeline_runs')
          .select('started_at, status')
          .order('started_at', { ascending: false })
          .limit(1)
          .single(),
      ])

      setStats({
        activeJobs: activeRes.count ?? 0,
        triagePass: scored7Res.count ?? 0,
        newToday: newTodayRes.count ?? 0,
      })

      if (lastRunRes.data) {
        setLastRun(lastRunRes.data)
      }
    }

    fetchStats()

    // Listen for refreshes after scoring/cleanup/etc.
    function onRefresh() { fetchStats() }
    window.addEventListener('jobs-updated', onRefresh)
    return () => window.removeEventListener('jobs-updated', onRefresh)
  }, [precomputed])

  // Format last run time
  const lastRunText = lastRun
    ? formatDistanceToNow(new Date(lastRun.started_at), { addSuffix: true })
    : 'Never'

  const statusColor = lastRun?.status === 'completed'
    ? 'text-green-600'
    : lastRun?.status === 'failed'
      ? 'text-red-600'
      : 'text-yellow-600'

  return (
    <div className="bg-gray-50 rounded-lg px-4 py-3 mb-4 flex flex-wrap items-center gap-x-6 gap-y-2 text-sm">
      {/* Active Jobs */}
      <div className="flex items-center gap-2">
        <Activity size={16} className="text-gray-500" />
        <span className="font-medium">{stats.activeJobs}</span>
        <span className="text-gray-500">active jobs</span>
      </div>

      <div className="hidden sm:block w-px h-4 bg-gray-300" />

      {/* Well-matched */}
      <div className="flex items-center gap-2">
        <Activity size={16} className="text-green-500" />
        <span className="font-medium">{stats.triagePass}</span>
        <span className="text-gray-500">triage pass</span>
      </div>

      <div className="hidden sm:block w-px h-4 bg-gray-300" />

      {/* New Today */}
      <div className="flex items-center gap-2">
        <Sparkles size={16} className="text-blue-500" />
        <span className="font-medium">{stats.newToday}</span>
        <span className="text-gray-500">new today</span>
      </div>

      <div className="hidden sm:block w-px h-4 bg-gray-300" />

      {/* Last Run */}
      <div className="flex items-center gap-2">
        <Clock size={16} className="text-gray-500" />
        <span className="text-gray-500">Last run:</span>
        <span className="font-medium">{lastRunText}</span>
        {lastRun && (
          <span className={`text-xs ${statusColor}`}>
            ({lastRun.status})
          </span>
        )}
      </div>
    </div>
  )
}
