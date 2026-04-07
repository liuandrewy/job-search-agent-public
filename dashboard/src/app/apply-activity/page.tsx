'use client'

import { useEffect, useState, useMemo } from 'react'
import { supabase } from '@/lib/supabase'
import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer,
  Line, ComposedChart, Cell,
} from 'recharts'
import { CalendarDays, TrendingUp, Zap, Trophy, Flame } from 'lucide-react'
import { format, parseISO, differenceInDays, eachDayOfInterval, startOfDay, subDays, isWeekend } from 'date-fns'

// ── Types ──────────────────────────────────────────────────────────────────
type RangeKey = '30' | '60' | '90' | 'all'

interface DayBucket {
  date: string        // YYYY-MM-DD
  count: number
  ma7: number | null  // 7-day moving average
  isWeekend: boolean
  label: string       // e.g. "Mar 14"
}

// ── Gradient palette ───────────────────────────────────────────────────────
const BAR_COLORS = {
  zero:    '#e2e8f0',   // slate-200
  low:     '#93c5fd',   // blue-300
  mid:     '#3b82f6',   // blue-500
  high:    '#1d4ed8',   // blue-700
  peak:    '#7c3aed',   // violet-600
} as const

function barColor(count: number, maxCount: number): string {
  if (count === 0) return BAR_COLORS.zero
  const ratio = count / maxCount
  if (ratio >= 0.85) return BAR_COLORS.peak
  if (ratio >= 0.5)  return BAR_COLORS.high
  if (ratio >= 0.25) return BAR_COLORS.mid
  return BAR_COLORS.low
}

// ── Custom tooltip ─────────────────────────────────────────────────────────
function CustomTooltip({ active, payload, label }: { active?: boolean; payload?: Array<{ value: number; dataKey: string }>; label?: string }) {
  if (!active || !payload?.length) return null
  const count = payload.find(p => p.dataKey === 'count')?.value ?? 0
  const ma = payload.find(p => p.dataKey === 'ma7')?.value
  return (
    <div className="bg-white/95 backdrop-blur-sm border border-gray-200 rounded-xl px-4 py-3 shadow-xl">
      <p className="text-sm font-semibold text-gray-800">{label}</p>
      <p className="text-2xl font-bold text-blue-600 mt-0.5">
        {count} app{count !== 1 ? 's' : ''}
      </p>
      {ma != null && (
        <p className="text-xs text-gray-500 mt-1">
          7-day avg: <span className="font-medium text-violet-600">{ma.toFixed(1)}</span>
        </p>
      )}
    </div>
  )
}

// ── Stat card ──────────────────────────────────────────────────────────────
function StatCard({ icon: Icon, label, value, sub, accent }: {
  icon: typeof CalendarDays
  label: string
  value: string | number
  sub?: string
  accent: string
}) {
  return (
    <div className="bg-white rounded-2xl border border-gray-100 shadow-sm hover:shadow-md transition-shadow px-5 py-4 flex items-start gap-4">
      <div className={`rounded-xl p-2.5 ${accent}`}>
        <Icon size={20} className="text-white" />
      </div>
      <div className="min-w-0">
        <p className="text-xs font-medium text-gray-500 uppercase tracking-wide">{label}</p>
        <p className="text-2xl font-bold text-gray-900 mt-0.5 truncate">{value}</p>
        {sub && <p className="text-xs text-gray-400 mt-0.5">{sub}</p>}
      </div>
    </div>
  )
}

// ── Page ────────────────────────────────────────────────────────────────────
export default function ApplyActivityPage() {
  const [applications, setApplications] = useState<Array<{ applied_at: string }>>([])
  const [loading, setLoading] = useState(true)
  const [range, setRange] = useState<RangeKey>('60')

  // Fetch all applications that have an applied_at date
  useEffect(() => {
    async function fetch() {
      setLoading(true)
      const { data, error } = await supabase
        .from('applications')
        .select('applied_at')
        .not('applied_at', 'is', null)
        .order('applied_at', { ascending: true })

      if (error) {
        console.error('Failed to fetch applications:', error)
        setApplications([])
      } else {
        setApplications((data ?? []) as Array<{ applied_at: string }>)
      }
      setLoading(false)
    }
    fetch()
  }, [])

  // Build chart data bucketed by day
  const { chartData, stats } = useMemo(() => {
    if (applications.length === 0) {
      return { chartData: [], stats: { total: 0, avg: 0, peak: 0, peakDate: '', streak: 0, activeDays: 0 } }
    }

    // Count apps per day
    const countByDay: Record<string, number> = {}
    for (const app of applications) {
      const day = app.applied_at.split('T')[0]
      countByDay[day] = (countByDay[day] || 0) + 1
    }

    // Determine date range
    const allDates = Object.keys(countByDay).sort()
    const firstDate = parseISO(allDates[0])
    const today = startOfDay(new Date())

    let rangeStart: Date
    if (range === 'all') {
      rangeStart = firstDate
    } else {
      rangeStart = subDays(today, parseInt(range))
      if (rangeStart < firstDate) rangeStart = firstDate
    }

    // Fill every day in the range
    const days = eachDayOfInterval({ start: rangeStart, end: today })
    const buckets: DayBucket[] = days.map(d => {
      const key = format(d, 'yyyy-MM-dd')
      return {
        date: key,
        count: countByDay[key] || 0,
        ma7: null,
        isWeekend: isWeekend(d),
        label: format(d, 'MMM d'),
      }
    })

    // Compute 7-day moving average
    for (let i = 0; i < buckets.length; i++) {
      if (i >= 6) {
        let sum = 0
        for (let j = i - 6; j <= i; j++) sum += buckets[j].count
        buckets[i].ma7 = sum / 7
      }
    }

    // Stats
    const totalInRange = buckets.reduce((s, b) => s + b.count, 0)
    const activeDays = buckets.filter(b => b.count > 0).length
    const peak = Math.max(...buckets.map(b => b.count), 0)
    const peakBucket = buckets.find(b => b.count === peak)
    const avg = buckets.length > 0 ? totalInRange / buckets.length : 0

    // Current streak (consecutive days with ≥1 app, counting back from today)
    let streak = 0
    for (let i = buckets.length - 1; i >= 0; i--) {
      if (buckets[i].count > 0) streak++
      else break
    }

    return {
      chartData: buckets,
      stats: {
        total: totalInRange,
        avg: Math.round(avg * 10) / 10,
        peak,
        peakDate: peakBucket?.label ?? '',
        streak,
        activeDays,
      },
    }
  }, [applications, range])

  const maxCount = Math.max(...chartData.map(d => d.count), 1)

  // Decide tick interval based on range to avoid label clutter
  const tickInterval = chartData.length <= 35 ? 0
    : chartData.length <= 65 ? 1
    : chartData.length <= 100 ? 2
    : Math.floor(chartData.length / 30)

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="relative overflow-hidden rounded-2xl bg-gradient-to-br from-blue-600 via-blue-500 to-violet-600 px-8 py-7 text-white shadow-lg">
        <div className="absolute -right-12 -top-12 h-48 w-48 rounded-full bg-white/10 blur-2xl" />
        <div className="absolute -left-8 -bottom-16 h-40 w-40 rounded-full bg-violet-400/20 blur-2xl" />
        <div className="relative flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-bold tracking-tight">Application Activity</h1>
            <p className="text-blue-100 text-sm mt-1">
              {applications.length} total applications sent &middot; grouped by send date
            </p>
          </div>
          {/* Range selector */}
          <div className="flex gap-1 bg-white/15 rounded-xl p-1 backdrop-blur-sm">
            {([['30', '30d'], ['60', '60d'], ['90', '90d'], ['all', 'All']] as [RangeKey, string][]).map(([key, label]) => (
              <button
                key={key}
                onClick={() => setRange(key)}
                className={`px-3.5 py-1.5 rounded-lg text-sm font-medium transition-all ${
                  range === key
                    ? 'bg-white text-blue-700 shadow-sm'
                    : 'text-white/80 hover:text-white hover:bg-white/10'
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
      </div>

      {loading ? (
        <div className="flex items-center justify-center h-64">
          <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-blue-600" />
        </div>
      ) : (
        <>
          {/* Stat cards */}
          <div className="grid grid-cols-2 lg:grid-cols-5 gap-4">
            <StatCard icon={CalendarDays} label="Total Sent" value={stats.total} accent="bg-blue-500" />
            <StatCard icon={TrendingUp} label="Avg / Day" value={stats.avg} accent="bg-emerald-500" />
            <StatCard icon={Trophy} label="Peak Day" value={stats.peak} sub={stats.peakDate} accent="bg-violet-500" />
            <StatCard icon={Flame} label="Streak" value={`${stats.streak}d`} sub="consecutive days" accent="bg-orange-500" />
            <StatCard icon={Zap} label="Active Days" value={stats.activeDays} sub={`of ${chartData.length}`} accent="bg-cyan-500" />
          </div>

          {/* Chart */}
          <div className="bg-white rounded-2xl border border-gray-100 shadow-sm p-6">
            <h2 className="text-lg font-semibold text-gray-800 mb-1">Applications per Day</h2>
            <p className="text-xs text-gray-400 mb-5">
              Bars colored by volume &middot; purple line = 7-day moving average
            </p>
            <ResponsiveContainer width="100%" height={380}>
              <ComposedChart data={chartData} margin={{ top: 8, right: 12, bottom: 4, left: 0 }}>
                <defs>
                  <linearGradient id="barGrad" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="#3b82f6" stopOpacity={0.9} />
                    <stop offset="100%" stopColor="#3b82f6" stopOpacity={0.5} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" vertical={false} />
                <XAxis
                  dataKey="label"
                  tick={{ fontSize: 11, fill: '#94a3b8' }}
                  tickLine={false}
                  axisLine={{ stroke: '#e2e8f0' }}
                  interval={tickInterval}
                  angle={chartData.length > 45 ? -35 : 0}
                  textAnchor={chartData.length > 45 ? 'end' : 'middle'}
                  height={chartData.length > 45 ? 60 : 30}
                />
                <YAxis
                  tick={{ fontSize: 12, fill: '#94a3b8' }}
                  tickLine={false}
                  axisLine={false}
                  allowDecimals={false}
                />
                <Tooltip content={<CustomTooltip />} cursor={{ fill: '#f1f5f9' }} />
                <Bar dataKey="count" radius={[4, 4, 0, 0]} maxBarSize={28}>
                  {chartData.map((entry, i) => (
                    <Cell key={`c-${i}`} fill={barColor(entry.count, maxCount)} />
                  ))}
                </Bar>
                <Line
                  type="monotone"
                  dataKey="ma7"
                  stroke="#7c3aed"
                  strokeWidth={2.5}
                  dot={false}
                  strokeDasharray="6 3"
                  connectNulls
                />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        </>
      )}
    </div>
  )
}
