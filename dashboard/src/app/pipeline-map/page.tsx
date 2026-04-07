'use client'

import { useEffect, useState, useCallback } from 'react'
import { Loading } from '@/components/loading'
import type { PipelineMapData, SourceNodeData, ProcessingStage, StorageTarget, RunSummary } from '@/lib/pipeline-map-types'
import {
  STATUS_CONFIG,
  getSourceColor,
  getSourceLabel,
  formatNumber,
} from '@/lib/analytics'
import { formatDistanceToNow } from 'date-fns'

type PeriodDays = 7 | 14 | 30

export default function PipelineMapPage() {
  const [period, setPeriod] = useState<PeriodDays>(7)
  const [loading, setLoading] = useState(true)
  const [data, setData] = useState<PipelineMapData | null>(null)

  const fetchData = useCallback(async (days: PeriodDays) => {
    setLoading(true)
    try {
      const res = await fetch(`/api/analytics/pipeline-map?days=${days}`)
      const json = await res.json()
      setData(json as PipelineMapData)
    } catch {
      setData(null)
    }
    setLoading(false)
  }, [])

  useEffect(() => {
    fetchData(period)
  }, [period, fetchData])

  return (
    <div>
      <div className="flex items-center justify-between mb-6">
        <h1 className="text-2xl font-bold">Pipeline Map</h1>
        <div className="inline-flex rounded-md">
          {([7, 14, 30] as PeriodDays[]).map((days, i) => (
            <button
              key={days}
              onClick={() => setPeriod(days)}
              className={`px-3 py-1.5 text-sm border ${
                period === days
                  ? 'bg-blue-600 text-white border-blue-600 z-10'
                  : 'bg-white text-gray-700 border-gray-300 hover:bg-gray-50'
              } ${i === 0 ? 'rounded-l-md' : '-ml-px'} ${i === 2 ? 'rounded-r-md' : ''}`}
            >
              {days}d
            </button>
          ))}
        </div>
      </div>

      {loading ? (
        <Loading />
      ) : !data ? (
        <div className="bg-white rounded-lg shadow p-8 text-center text-gray-500">
          Failed to load pipeline data.
        </div>
      ) : (
        <div className="space-y-2">
          {data.summary && <HealthSummary summary={data.summary} />}
          <SectionLabel>Data Sources</SectionLabel>
          <SourceTier sources={data.sources} />
          <FanInConnector />
          <SectionLabel>Processing Pipeline</SectionLabel>
          <ProcessingTier stages={data.processing} />
          <VerticalConnector />
          <SectionLabel>Storage</SectionLabel>
          <StorageTier targets={data.storage} />
          <RunHistoryMini runs={data.recent_runs} />
        </div>
      )}
    </div>
  )
}

// ─── Section Label ────────────────────────────────────────────────────────────

function SectionLabel({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex items-center gap-3 pt-4">
      <h2 className="text-xs font-semibold uppercase tracking-wider text-gray-400">{children}</h2>
      <div className="flex-1 border-t border-gray-200" />
    </div>
  )
}

// ─── Health Summary ───────────────────────────────────────────────────────────

function HealthSummary({ summary }: { summary: PipelineMapData['summary'] }) {
  const statusColor = summary.last_run_status === 'completed'
    ? 'bg-green-100 text-green-700'
    : summary.last_run_status === 'failed'
    ? 'bg-red-100 text-red-700'
    : 'bg-gray-100 text-gray-500'

  return (
    <div className="bg-white rounded-lg shadow p-4">
      <div className="flex flex-wrap items-center gap-4 mb-3">
        {summary.last_run_status && (
          <span className={`text-xs font-medium px-2.5 py-1 rounded-full ${statusColor}`}>
            Last run: {summary.last_run_status}
          </span>
        )}
        {summary.last_run_at && (
          <span className="text-xs text-gray-500">
            {formatDistanceToNow(new Date(summary.last_run_at), { addSuffix: true })}
          </span>
        )}
        {summary.last_run_duration !== null && (
          <span className="text-xs text-gray-500">
            {formatDuration(summary.last_run_duration)}
          </span>
        )}
        <span className="text-xs text-gray-400">
          {summary.runs_completed} completed, {summary.runs_failed} failed in period
        </span>
      </div>

      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <KpiCard value={summary.total_sources_active} label="Active Sources" />
        <KpiCard value={summary.total_jobs_discovered} label="Jobs Discovered" format />
        <KpiCard value={summary.total_jobs_in_db} label="Jobs in DB" format />
        <KpiCard value={summary.runs_completed + summary.runs_failed} label="Runs in Period" />
      </div>
    </div>
  )
}

function KpiCard({ value, label, format }: { value: number; label: string; format?: boolean }) {
  return (
    <div className="text-center">
      <div className="text-2xl font-bold text-gray-900">
        {format ? formatNumber(value) : value}
      </div>
      <div className="text-xs text-gray-500">{label}</div>
    </div>
  )
}

// ─── Source Tier ───────────────────────────────────────────────────────────────

function SourceTier({ sources }: { sources: SourceNodeData[] }) {
  const [expandedNode, setExpandedNode] = useState<string | null>(null)

  if (sources.length === 0) {
    return (
      <div className="bg-white rounded-lg shadow p-8 text-center text-gray-500">
        No source data available for this period.
      </div>
    )
  }

  return (
    <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-5 gap-3">
      {sources.map(source => {
        const isExpanded = expandedNode === source.name
        const statusCfg = STATUS_CONFIG[source.status] || STATUS_CONFIG.no_data

        return (
          <div
            key={source.name}
            className={`bg-white rounded-lg shadow p-3 cursor-pointer transition-all hover:shadow-md border-l-4 ${
              isExpanded ? 'ring-2 ring-blue-300' : ''
            }`}
            style={{ borderLeftColor: getSourceColor(source.name) }}
            onClick={() => setExpandedNode(isExpanded ? null : source.name)}
          >
            <div className="flex items-center justify-between mb-1.5">
              <span className="font-medium text-sm text-gray-900 truncate">
                {getSourceLabel(source.name)}
              </span>
              <span className={`text-[10px] font-medium px-1.5 py-0.5 rounded ${statusCfg.bg} ${statusCfg.text}`}>
                {statusCfg.label}
              </span>
            </div>

            <div className="text-xl font-bold text-gray-900">
              {formatNumber(source.raw_found)}
            </div>
            <div className="text-[11px] text-gray-500">raw found</div>

            {source.companies_queried > 0 && (
              <div className="text-[11px] text-gray-400 mt-1">
                {source.companies_queried} companies
              </div>
            )}

            {isExpanded && (
              <div className="mt-3 pt-3 border-t border-gray-100 space-y-1.5 text-xs">
                <div className="flex justify-between text-gray-600">
                  <span>New to DB</span>
                  <span className="font-medium text-gray-900">{formatNumber(source.new_to_db)}</span>
                </div>
                {source.errors > 0 && (
                  <div className="flex justify-between text-gray-600">
                    <span>Errors</span>
                    <span className="font-medium text-red-600">{source.errors}</span>
                  </div>
                )}
                {source.last_success && (
                  <div className="text-gray-400 mt-1">
                    Last: {formatDistanceToNow(new Date(source.last_success), { addSuffix: true })}
                  </div>
                )}
              </div>
            )}
          </div>
        )
      })}
    </div>
  )
}

// ─── Fan-In Connector ─────────────────────────────────────────────────────────

function FanInConnector() {
  return (
    <div className="flex flex-col items-center py-1">
      <div className="w-3/4 h-0.5 bg-gray-300 rounded" />
      <div className="w-0.5 h-6 bg-gray-300" />
      <div className="w-0 h-0 border-l-[6px] border-r-[6px] border-t-[8px] border-l-transparent border-r-transparent border-t-gray-300" />
    </div>
  )
}

// ─── Processing Tier ──────────────────────────────────────────────────────────

function ProcessingTier({ stages }: { stages: ProcessingStage[] }) {
  if (stages.length === 0) {
    return (
      <div className="bg-white rounded-lg shadow p-8 text-center text-gray-500">
        No processing data available for this period.
      </div>
    )
  }

  return (
    <div className="flex flex-col lg:flex-row items-stretch gap-0">
      {stages.map((stage, i) => (
        <div key={stage.name} className="flex flex-col lg:flex-row items-center flex-1">
          <div className="bg-white rounded-lg shadow p-3 w-full lg:min-w-[140px]">
            <div className="text-xs font-medium text-gray-500 mb-1">{stage.label}</div>
            <div className="flex items-baseline gap-1.5">
              <span className="text-sm text-gray-400">{formatNumber(stage.input)}</span>
              <span className="text-gray-300">&rarr;</span>
              <span className="text-lg font-bold text-gray-900">{formatNumber(stage.output)}</span>
            </div>
            <div className="mt-1">
              {stage.detail ? (
                <span className="text-[10px] text-gray-400 italic">{stage.detail}</span>
              ) : (
                <span className={`text-[11px] font-medium ${
                  stage.pass_rate >= 80 ? 'text-green-600' :
                  stage.pass_rate >= 50 ? 'text-yellow-600' :
                  'text-red-600'
                }`}>
                  {stage.pass_rate}% pass
                </span>
              )}
            </div>
          </div>

          {/* Arrow connector between stages */}
          {i < stages.length - 1 && (
            <>
              {/* Horizontal arrow (desktop) */}
              <div className="hidden lg:flex items-center px-1">
                <div className="w-4 h-0.5 bg-gray-300" />
                <div className="w-0 h-0 border-t-[5px] border-b-[5px] border-l-[7px] border-t-transparent border-b-transparent border-l-gray-300" />
              </div>
              {/* Vertical arrow (mobile) */}
              <div className="lg:hidden flex flex-col items-center py-1">
                <div className="w-0.5 h-4 bg-gray-300" />
                <div className="w-0 h-0 border-l-[5px] border-r-[5px] border-t-[7px] border-l-transparent border-r-transparent border-t-gray-300" />
              </div>
            </>
          )}
        </div>
      ))}
    </div>
  )
}

// ─── Vertical Connector ───────────────────────────────────────────────────────

function VerticalConnector() {
  return (
    <div className="flex flex-col items-center py-1">
      <div className="w-0.5 h-6 bg-gray-300" />
      <div className="w-0 h-0 border-l-[6px] border-r-[6px] border-t-[8px] border-l-transparent border-r-transparent border-t-gray-300" />
    </div>
  )
}

// ─── Storage Tier ─────────────────────────────────────────────────────────────

function StorageTier({ targets }: { targets: StorageTarget[] }) {
  return (
    <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
      {targets.map(target => (
        <div key={target.name} className="bg-white rounded-lg shadow p-4">
          <div className="text-xs font-medium text-gray-500 mb-1">{target.label}</div>
          <div className="text-2xl font-bold text-gray-900">
            {formatNumber(target.row_count)}
          </div>
          <div className="text-[11px] text-gray-400">rows</div>
          {target.scored_count !== undefined && target.scored_count > 0 && (
            <div className="text-[11px] text-gray-500 mt-1">
              {formatNumber(target.scored_count)} scored
            </div>
          )}
        </div>
      ))}
    </div>
  )
}

// ─── Run History Mini ─────────────────────────────────────────────────────────

function RunHistoryMini({ runs }: { runs: RunSummary[] }) {
  if (runs.length === 0) {
    return null
  }

  return (
    <section className="pt-4">
      <div className="flex items-center justify-between mb-3">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-gray-400">Recent Runs</h2>
        <a href="/runs" className="text-xs text-blue-600 hover:underline">View all</a>
      </div>
      <div className="bg-white rounded-lg shadow overflow-hidden overflow-x-auto">
        <table className="min-w-full divide-y divide-gray-200">
          <thead className="bg-gray-50">
            <tr>
              <th className="px-4 py-2.5 text-left text-[11px] font-medium text-gray-500 uppercase tracking-wider">Status</th>
              <th className="px-4 py-2.5 text-left text-[11px] font-medium text-gray-500 uppercase tracking-wider">Started</th>
              <th className="px-4 py-2.5 text-right text-[11px] font-medium text-gray-500 uppercase tracking-wider">Duration</th>
              <th className="px-4 py-2.5 text-right text-[11px] font-medium text-gray-500 uppercase tracking-wider">Discovered</th>
              <th className="px-4 py-2.5 text-right text-[11px] font-medium text-gray-500 uppercase tracking-wider">New</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-200">
            {runs.map(run => {
              const statusIcon = run.status === 'completed' ? '\u2705' : run.status === 'failed' ? '\u274c' : '\u23f3'
              return (
                <tr key={run.id} className="hover:bg-gray-50">
                  <td className="px-4 py-2 text-sm">
                    <span className="mr-1">{statusIcon}</span>
                    <span className="text-xs text-gray-600">{run.status}</span>
                  </td>
                  <td className="px-4 py-2 text-xs text-gray-600">
                    {formatDistanceToNow(new Date(run.started_at), { addSuffix: true })}
                  </td>
                  <td className="px-4 py-2 text-xs text-gray-600 text-right">
                    {run.duration_seconds !== null ? formatDuration(run.duration_seconds) : '---'}
                  </td>
                  <td className="px-4 py-2 text-xs text-gray-700 text-right font-medium">
                    {formatNumber(run.jobs_discovered)}
                  </td>
                  <td className="px-4 py-2 text-xs text-gray-700 text-right font-medium">
                    {formatNumber(run.jobs_new)}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </section>
  )
}

// ─── Helpers ──────────────────────────────────────────────────────────────────

function formatDuration(seconds: number): string {
  if (seconds < 60) return `${seconds}s`
  const min = Math.floor(seconds / 60)
  const sec = seconds % 60
  return sec > 0 ? `${min}m ${sec}s` : `${min}m`
}
