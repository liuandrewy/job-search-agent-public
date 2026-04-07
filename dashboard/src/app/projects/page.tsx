'use client'

import { useEffect, useState } from 'react'
import { Loading } from '@/components/loading'

interface ActiveProject {
  name: string
  goal: string
  status: string
  keyFiles: string[]
  notes: string
}

interface BacklogItem {
  number: number
  title: string
  detail: string
  hasSpec: boolean
}

interface CompletedItem {
  name: string
  date: string
  summary: string
}

interface ProjectsData {
  lastUpdated: string
  active: ActiveProject[]
  backlog: {
    p0: BacklogItem[]
    p1: BacklogItem[]
    p2: BacklogItem[]
    p3: BacklogItem[]
  }
  completed: {
    recent: CompletedItem[]
    totalCount: number
  }
}

const PRIORITY_STYLES: Record<string, { label: string; header: string; dot: string }> = {
  p0: { label: 'P0 Critical', header: 'text-red-700', dot: 'bg-red-500' },
  p1: { label: 'P1 High', header: 'text-orange-700', dot: 'bg-orange-500' },
  p2: { label: 'P2 Medium', header: 'text-yellow-700', dot: 'bg-yellow-500' },
  p3: { label: 'P3 Low', header: 'text-gray-500', dot: 'bg-gray-400' },
}

function ActiveCard({ project }: { project: ActiveProject }) {
  return (
    <div className="bg-white rounded-lg border-l-4 border-l-blue-500 border border-gray-200 p-4 shadow-sm">
      <h3 className="font-semibold text-gray-900 text-sm">{project.name}</h3>
      <p className="text-xs text-gray-500 mt-1">{project.status}</p>
      {project.keyFiles.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-1">
          {project.keyFiles.map(f => (
            <span key={f} className="inline-block px-1.5 py-0.5 bg-gray-100 text-gray-600 rounded text-xs font-mono truncate max-w-[200px]" title={f}>
              {f.split('/').pop()}
            </span>
          ))}
        </div>
      )}
      {project.notes && (
        <p className="text-xs text-gray-400 mt-2 line-clamp-2">{project.notes}</p>
      )}
    </div>
  )
}

function BacklogCard({ item }: { item: BacklogItem }) {
  return (
    <div className="bg-white rounded-lg border border-gray-200 p-3 shadow-sm">
      <div className="flex items-start gap-2">
        <span className="text-xs text-gray-400 font-mono mt-0.5">#{item.number}</span>
        <div className="min-w-0">
          <h4 className="font-medium text-gray-900 text-sm">{item.title}</h4>
          <p className="text-xs text-gray-500 mt-0.5 line-clamp-2">{item.detail}</p>
          {item.hasSpec && (
            <span className="inline-block mt-1 px-1.5 py-0.5 bg-blue-50 text-blue-600 rounded text-xs">
              Has spec
            </span>
          )}
        </div>
      </div>
    </div>
  )
}

function CompletedCard({ item }: { item: CompletedItem }) {
  return (
    <div className="bg-gray-50 rounded-lg border border-gray-200 p-3">
      <h4 className="font-medium text-gray-600 text-sm">{item.name}</h4>
      <div className="flex items-center gap-2 mt-0.5">
        {item.date && <span className="text-xs text-gray-400">{item.date}</span>}
      </div>
      {item.summary && <p className="text-xs text-gray-400 mt-1 line-clamp-2">{item.summary}</p>}
    </div>
  )
}

export default function ProjectsPage() {
  const [data, setData] = useState<ProjectsData | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    fetch('/api/projects')
      .then(res => {
        if (!res.ok) throw new Error('Failed to fetch projects')
        return res.json()
      })
      .then(setData)
      .catch(e => setError(e.message))
      .finally(() => setLoading(false))
  }, [])

  if (loading) return <Loading />
  if (error) return <div className="text-red-500 p-8">Error: {error}</div>
  if (!data) return null

  const backlogCount = data.backlog.p0.length + data.backlog.p1.length + data.backlog.p2.length + data.backlog.p3.length

  return (
    <div>
      <div className="flex items-center justify-between mb-6">
        <h1 className="text-2xl font-bold">Projects</h1>
        <span className="text-sm text-gray-400">Updated {data.lastUpdated}</span>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Active Column */}
        <div>
          <div className="flex items-center gap-2 mb-3">
            <div className="w-2 h-2 rounded-full bg-blue-500" />
            <h2 className="text-sm font-semibold text-gray-700 uppercase tracking-wider">
              Active
            </h2>
            <span className="text-xs text-gray-400 bg-gray-100 rounded-full px-2 py-0.5">
              {data.active.length}
            </span>
          </div>
          <div className="space-y-3">
            {data.active.map(p => (
              <ActiveCard key={p.name} project={p} />
            ))}
          </div>
        </div>

        {/* Backlog Column */}
        <div>
          <div className="flex items-center gap-2 mb-3">
            <div className="w-2 h-2 rounded-full bg-amber-500" />
            <h2 className="text-sm font-semibold text-gray-700 uppercase tracking-wider">
              Backlog
            </h2>
            <span className="text-xs text-gray-400 bg-gray-100 rounded-full px-2 py-0.5">
              {backlogCount}
            </span>
          </div>
          <div className="space-y-4">
            {(['p0', 'p1', 'p2', 'p3'] as const).map(priority => {
              const items = data.backlog[priority]
              if (items.length === 0) return null
              const style = PRIORITY_STYLES[priority]
              return (
                <div key={priority}>
                  <div className="flex items-center gap-1.5 mb-2">
                    <div className={`w-1.5 h-1.5 rounded-full ${style.dot}`} />
                    <h3 className={`text-xs font-semibold uppercase tracking-wider ${style.header}`}>
                      {style.label}
                    </h3>
                  </div>
                  <div className="space-y-2">
                    {items.map(item => (
                      <BacklogCard key={item.number} item={item} />
                    ))}
                  </div>
                </div>
              )
            })}
          </div>
        </div>

        {/* Completed Column */}
        <div>
          <div className="flex items-center gap-2 mb-3">
            <div className="w-2 h-2 rounded-full bg-green-500" />
            <h2 className="text-sm font-semibold text-gray-700 uppercase tracking-wider">
              Completed
            </h2>
            <span className="text-xs text-gray-400 bg-gray-100 rounded-full px-2 py-0.5">
              {data.completed.totalCount} total
            </span>
          </div>
          <div className="space-y-2">
            {data.completed.recent.map(item => (
              <CompletedCard key={item.name} item={item} />
            ))}
          </div>
          {data.completed.totalCount > 5 && (
            <p className="text-xs text-gray-400 mt-3 text-center">
              + {data.completed.totalCount - 5} more in STATUS.md
            </p>
          )}
        </div>
      </div>
    </div>
  )
}
