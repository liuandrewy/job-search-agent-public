'use client'

import { useEffect, useState, useCallback, useRef } from 'react'
import { X, Loader2, CheckCircle2, AlertCircle, Play, ClipboardCheck, Terminal, RotateCw } from 'lucide-react'

// Progress data from the server
interface RunProgress {
  status: 'idle' | 'upserting' | 'done' | 'error'
  started_at?: string
  completed_at?: string
  pages_fetched?: number
  jobs_found?: number
  new_jobs?: number
  existing_jobs?: number
  errors?: string[]
  sample_titles?: string[]
  error?: string
}

type Step = 'checking' | 'ready' | 'waiting' | 'running' | 'done'

export interface IndeedState {
  step: Step
  error: string | null
}

export const INITIAL_INDEED_STATE: IndeedState = {
  step: 'checking',
  error: null,
}

interface Props {
  isOpen: boolean
  onClose: () => void
  state: IndeedState
  setState: (s: IndeedState | ((prev: IndeedState) => IndeedState)) => void
  onJobsAdded: () => void
}

function elapsed(startedAt?: string): string {
  if (!startedAt) return ''
  const sec = Math.floor((Date.now() - new Date(startedAt).getTime()) / 1000)
  if (sec < 60) return `${sec}s`
  return `${Math.floor(sec / 60)}m ${sec % 60}s`
}

function generateCommand(dashboardUrl: string): string {
  return `py scripts/indeed_cdp_scrape.py --dashboard-url ${dashboardUrl}`
}

export function IndeedModal({ isOpen, onClose, state, setState, onJobsAdded }: Props) {
  const [progress, setProgress] = useState<RunProgress | null>(null)
  const pollingRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const submittedRef = useRef(false)

  // Poll for progress
  const pollStatus = useCallback(async () => {
    try {
      const res = await fetch('/api/indeed/status')
      const data: RunProgress = await res.json()
      setProgress(data)

      if (data.status === 'upserting') {
        setState((s) => ({ ...s, step: 'running', error: null }))
      } else if (data.status === 'done') {
        setState((s) => ({ ...s, step: 'done', error: null }))
        if (data.new_jobs && data.new_jobs > 0) onJobsAdded()
        stopPolling()
      } else if (data.status === 'error') {
        setState((s) => ({ ...s, step: 'ready', error: data.error || 'Ingest failed' }))
        stopPolling()
      }
    } catch {
      // Network error during poll, keep trying
    }
  }, [setState, onJobsAdded])

  function startPolling() {
    stopPolling()
    pollingRef.current = setInterval(pollStatus, 2000)
    pollStatus()
  }

  function stopPolling() {
    if (pollingRef.current) {
      clearInterval(pollingRef.current)
      pollingRef.current = null
    }
  }

  useEffect(() => {
    return () => stopPolling()
  }, [])

  // On modal open, check server state and sync UI accordingly
  const checkStatus = useCallback(async () => {
    setState((s) => ({ ...s, step: 'checking', error: null }))
    try {
      const statusRes = await fetch('/api/indeed/status')
      const statusData: RunProgress = await statusRes.json()
      setProgress(statusData)

      if (statusData.status === 'upserting') {
        setState((s) => ({ ...s, step: 'running', error: null }))
        startPolling()
        return
      }
    } catch {
      // ignore
    }
    submittedRef.current = false
    setState((s) => ({ ...s, step: 'ready', error: null }))
  }, [setState, onJobsAdded])

  useEffect(() => {
    if (isOpen && state.step === 'checking') {
      checkStatus()
    }
  }, [isOpen, state.step, checkStatus])

  // Stop polling when modal closes
  useEffect(() => {
    if (!isOpen) {
      stopPolling()
    }
  }, [isOpen])

  // Close on Escape key
  useEffect(() => {
    if (!isOpen) return
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', handleKeyDown)
    return () => document.removeEventListener('keydown', handleKeyDown)
  }, [isOpen, onClose])

  // One-click start: reset stale progress, copy terminal command, poll
  async function handleStart() {
    submittedRef.current = false
    await fetch('/api/indeed/status', { method: 'POST' })
    const command = generateCommand(window.location.origin)
    navigator.clipboard.writeText(command)
    setState((s) => ({ ...s, step: 'waiting', error: null }))
    startPolling()
  }

  if (!isOpen) return null

  return (
    <div
      className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4"
      onClick={onClose}
    >
      <div
        className="bg-white rounded-lg shadow-xl max-w-md w-full max-h-[80vh] overflow-y-auto"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-4 border-b">
          <h2 className="text-lg font-semibold">Indeed Scraper</h2>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600">
            <X size={20} />
          </button>
        </div>

        {/* Body */}
        <div className="px-5 py-4">
          {/* Checking */}
          {state.step === 'checking' && (
            <div className="flex items-center gap-3 py-8 justify-center text-gray-600">
              <Loader2 size={20} className="animate-spin" />
              <span>Checking status...</span>
            </div>
          )}

          {/* Ready — single start button */}
          {state.step === 'ready' && (
            <div className="space-y-4">
              <p className="text-sm text-gray-600">
                Scrapes 18 Strategy &amp; Ops queries in Austin, TX (2 pages each) via Chrome CDP and saves new jobs to the database.
              </p>
              <p className="text-xs text-gray-500">
                Clicking Start copies a terminal command to your clipboard. Paste it in your terminal to launch the scraper.
                A Chrome window will open automatically, run the scraper, and send results back here.
              </p>

              {state.error && (
                <div className="flex items-start gap-2 text-sm text-red-600 bg-red-50 rounded-md px-3 py-2">
                  <AlertCircle size={16} className="mt-0.5 flex-shrink-0" />
                  <span>{state.error}</span>
                </div>
              )}

              <button
                onClick={handleStart}
                className="w-full px-4 py-3 text-sm rounded-md font-medium bg-blue-600 text-white hover:bg-blue-700 flex items-center justify-center gap-2"
              >
                <Play size={16} />
                Start Indeed Scraper
              </button>
            </div>
          )}

          {/* Waiting — guided steps after clicking Start */}
          {state.step === 'waiting' && (
            <div className="space-y-5">
              <div className="space-y-3">
                {/* Step 1: done */}
                <div className="flex items-start gap-3">
                  <div className="w-6 h-6 rounded-full bg-green-100 flex items-center justify-center flex-shrink-0 mt-0.5">
                    <ClipboardCheck size={14} className="text-green-600" />
                  </div>
                  <div>
                    <div className="text-sm font-medium text-green-700">Command copied to clipboard</div>
                  </div>
                </div>

                {/* Step 2: action needed */}
                <div className="flex items-start gap-3">
                  <div className="w-6 h-6 rounded-full bg-blue-100 flex items-center justify-center flex-shrink-0 mt-0.5">
                    <Terminal size={14} className="text-blue-600" />
                  </div>
                  <div>
                    <div className="text-sm font-medium text-gray-900">Run it in your terminal</div>
                    <div className="text-xs text-gray-500 mt-1 space-y-1">
                      <div>Open a terminal in the project root and paste:</div>
                      <div className="bg-gray-100 border rounded px-2 py-1.5 font-mono text-[11px] text-gray-700 break-all select-all">
                        {generateCommand(typeof window !== 'undefined' ? window.location.origin : 'http://localhost:3000')}
                      </div>
                      <div className="text-gray-400">
                        Chrome will open automatically, scrape Indeed, and send results back here.
                      </div>
                    </div>
                  </div>
                </div>

                {/* Step 3: waiting */}
                <div className="flex items-start gap-3">
                  <div className="w-6 h-6 rounded-full bg-gray-100 flex items-center justify-center flex-shrink-0 mt-0.5">
                    <Loader2 size={14} className="text-gray-400 animate-spin" />
                  </div>
                  <div>
                    <div className="text-sm text-gray-400">Waiting for results (~3 minutes)...</div>
                    <div className="text-xs text-gray-400 mt-0.5">Progress will appear here automatically.</div>
                  </div>
                </div>
              </div>

              {state.error && (
                <div className="flex items-start gap-2 text-sm text-red-600 bg-red-50 rounded-md px-3 py-2">
                  <AlertCircle size={16} className="mt-0.5 flex-shrink-0" />
                  <span>{state.error}</span>
                </div>
              )}

              {/* Re-copy button in case they need it again */}
              <button
                onClick={() => {
                  navigator.clipboard.writeText(generateCommand(window.location.origin))
                }}
                className="w-full px-3 py-1.5 text-xs rounded-md font-medium bg-white border border-gray-200 text-gray-500 hover:bg-gray-50 flex items-center justify-center gap-1.5"
              >
                <RotateCw size={12} />
                Re-copy command
              </button>
            </div>
          )}

          {/* Running — server processing */}
          {state.step === 'running' && (
            <div className="space-y-4 py-2">
              <ProgressView progress={progress} />
              <p className="text-xs text-gray-400 text-center">
                You can close this modal and come back to check progress.
              </p>
            </div>
          )}

          {/* Done */}
          {state.step === 'done' && progress && (
            <DoneView
              progress={progress}
              onRunAgain={() => {
                setProgress(null)
                submittedRef.current = false
                setState((s) => ({ ...s, step: 'ready' }))
              }}
              onClose={onClose}
            />
          )}
        </div>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Progress display during running
// ---------------------------------------------------------------------------

function ProgressView({ progress }: { progress: RunProgress | null }) {
  if (!progress || progress.status === 'idle') {
    return (
      <div className="flex items-center gap-3 py-6 justify-center text-gray-600">
        <Loader2 size={20} className="animate-spin" />
        <span>Receiving jobs from browser...</span>
      </div>
    )
  }

  const p = progress
  const time = elapsed(p.started_at)

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-3">
        <Loader2 size={20} className="animate-spin text-blue-600" />
        <div className="flex-1">
          <span className="font-medium text-gray-800">Saving {p.jobs_found ?? 0} jobs to database...</span>
        </div>
        {time && <span className="text-xs text-gray-400">{time}</span>}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Done display
// ---------------------------------------------------------------------------

function DoneView({
  progress,
  onRunAgain,
  onClose,
}: {
  progress: RunProgress
  onRunAgain: () => void
  onClose: () => void
}) {
  const p = progress

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2 text-green-600 font-medium">
        <CheckCircle2 size={20} />
        Scrape complete
      </div>

      <div className="bg-gray-50 rounded-md p-4 space-y-2 text-sm">
        <div className="grid grid-cols-2 gap-2">
          <div>
            <span className="text-gray-500">Pages fetched:</span>{' '}
            <span className="font-medium">{p.pages_fetched ?? 0}</span>
          </div>
          <div>
            <span className="text-gray-500">Total found:</span>{' '}
            <span className="font-medium">{p.jobs_found ?? 0}</span>
          </div>
          <div>
            <span className="text-gray-500">New jobs:</span>{' '}
            <span className="font-medium text-green-600">{p.new_jobs ?? 0}</span>
          </div>
          <div>
            <span className="text-gray-500">Already seen:</span>{' '}
            <span className="font-medium">{p.existing_jobs ?? 0}</span>
          </div>
        </div>

        {p.sample_titles && p.sample_titles.length > 0 && (
          <div className="pt-2 border-t">
            <div className="text-gray-500 mb-1">Sample jobs:</div>
            <ul className="space-y-0.5">
              {p.sample_titles.map((t, i) => (
                <li key={i} className="text-gray-700 truncate">
                  {t}
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>

      {p.errors && p.errors.length > 0 && (
        <div className="bg-red-50 rounded-md p-3 text-sm">
          <div className="flex items-center gap-1 text-red-600 font-medium mb-1">
            <AlertCircle size={14} />
            {p.errors.length} error{p.errors.length !== 1 ? 's' : ''}
          </div>
          <ul className="text-red-700 space-y-0.5 text-xs max-h-24 overflow-y-auto">
            {p.errors.map((e, i) => (
              <li key={i}>{e}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="flex gap-3">
        <button
          onClick={onRunAgain}
          className="flex-1 px-4 py-2 text-sm rounded-md font-medium bg-white border border-gray-300 text-gray-700 hover:bg-gray-50"
        >
          Run Again
        </button>
        <button
          onClick={onClose}
          className="flex-1 px-4 py-2 text-sm rounded-md font-medium bg-blue-600 text-white hover:bg-blue-700"
        >
          Close
        </button>
      </div>
    </div>
  )
}
