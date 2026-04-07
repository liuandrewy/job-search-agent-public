'use client'

import { useEffect, useState, useCallback, useRef } from 'react'
import { X, Loader2, CheckCircle2, AlertCircle, ExternalLink, Play } from 'lucide-react'

// Progress data from the server
interface RunProgress {
  status: 'idle' | 'scraping' | 'upserting' | 'enriching' | 'done' | 'error'
  started_at?: string
  completed_at?: string
  paths_completed?: number
  total_paths?: number
  current_path?: string
  current_page?: number
  pages_fetched?: number
  jobs_found?: number
  new_jobs?: number
  existing_jobs?: number
  enriched?: number
  enrich_failed?: number
  enrich_total?: number
  errors?: string[]
  sample_titles?: string[]
  error?: string
}

type Step = 'checking' | 'setup' | 'ready' | 'running' | 'done'

export interface WellfoundState {
  step: Step
  error: string | null
}

export const INITIAL_WELLFOUND_STATE: WellfoundState = {
  step: 'checking',
  error: null,
}

interface Props {
  isOpen: boolean
  onClose: () => void
  state: WellfoundState
  setState: (s: WellfoundState | ((prev: WellfoundState) => WellfoundState)) => void
  onJobsAdded: () => void
}

function formatPath(path: string): string {
  // "/role/l/strategy-operations/austin" → "strategy-operations / austin"
  const parts = path.replace('/role/l/', '').split('/')
  return parts.join(' / ')
}

function elapsed(startedAt?: string): string {
  if (!startedAt) return ''
  const sec = Math.floor((Date.now() - new Date(startedAt).getTime()) / 1000)
  if (sec < 60) return `${sec}s`
  return `${Math.floor(sec / 60)}m ${sec % 60}s`
}

export function WellfoundModal({ isOpen, onClose, state, setState, onJobsAdded }: Props) {
  const [cookieInput, setCookieInput] = useState('')
  const [saving, setSaving] = useState(false)
  const [progress, setProgress] = useState<RunProgress | null>(null)
  const pollingRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const fireAndForgetRef = useRef(false)

  // Poll for progress
  const pollStatus = useCallback(async () => {
    try {
      const res = await fetch('/api/wellfound/status')
      const data: RunProgress = await res.json()
      setProgress(data)

      if (data.status === 'scraping' || data.status === 'upserting' || data.status === 'enriching') {
        setState((s) => ({ ...s, step: 'running', error: null }))
      } else if (data.status === 'done') {
        setState((s) => ({ ...s, step: 'done', error: null }))
        if (data.new_jobs && data.new_jobs > 0) onJobsAdded()
        stopPolling()
      } else if (data.status === 'error') {
        setState((s) => ({ ...s, step: 'ready', error: data.error || 'Scraper failed' }))
        stopPolling()
      }
    } catch {
      // Network error during poll, keep trying
    }
  }, [setState, onJobsAdded])

  function startPolling() {
    stopPolling()
    pollingRef.current = setInterval(pollStatus, 2000)
    pollStatus() // immediate first poll
  }

  function stopPolling() {
    if (pollingRef.current) {
      clearInterval(pollingRef.current)
      pollingRef.current = null
    }
  }

  // Clean up on unmount
  useEffect(() => {
    return () => stopPolling()
  }, [])

  const checkCookies = useCallback(async () => {
    setState((s) => ({ ...s, step: 'checking', error: null }))

    // First check if a run is already in progress
    try {
      const statusRes = await fetch('/api/wellfound/status')
      const statusData: RunProgress = await statusRes.json()

      if (statusData.status === 'scraping' || statusData.status === 'upserting' || statusData.status === 'enriching') {
        setProgress(statusData)
        setState((s) => ({ ...s, step: 'running', error: null }))
        startPolling()
        return
      }
    } catch {
      // ignore, proceed to cookie check
    }

    try {
      const res = await fetch('/api/wellfound/validate', { method: 'POST' })
      const data = await res.json()
      if (data.valid) {
        setState((s) => ({ ...s, step: 'ready' }))
      } else {
        setState((s) => ({ ...s, step: 'setup', error: null }))
      }
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : String(e)
      setState((s) => ({ ...s, step: 'setup', error: msg }))
    }
  }, [setState])

  // Check cookies / resume progress when modal opens
  useEffect(() => {
    if (isOpen && state.step === 'checking') {
      checkCookies()
    }
  }, [isOpen, state.step, checkCookies])

  // When modal reopens while running, resume polling
  useEffect(() => {
    if (isOpen && state.step === 'running' && !pollingRef.current) {
      startPolling()
    }
    if (!isOpen) {
      stopPolling()
    }
  }, [isOpen, state.step])

  // Close on Escape key
  useEffect(() => {
    if (!isOpen) return
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', handleKeyDown)
    return () => document.removeEventListener('keydown', handleKeyDown)
  }, [isOpen, onClose])

  async function saveCookies() {
    setSaving(true)
    setState((s) => ({ ...s, error: null }))

    try {
      const res = await fetch('/api/wellfound/cookies', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ cookies_json: cookieInput }),
      })
      const data = await res.json()

      if (data.saved) {
        setCookieInput('')
        setState((s) => ({ ...s, step: 'ready', error: null }))
      } else {
        setState((s) => ({ ...s, error: data.error || 'Failed to save cookies' }))
      }
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : String(e)
      setState((s) => ({ ...s, error: msg }))
    } finally {
      setSaving(false)
    }
  }

  async function runScraper() {
    setState((s) => ({ ...s, step: 'running', error: null }))
    setProgress(null)
    fireAndForgetRef.current = true
    startPolling()

    // Fire POST — don't block the UI on the response
    fetch('/api/wellfound/run', { method: 'POST' })
      .then(async (res) => {
        if (!res.ok) {
          const data = await res.json().catch(() => ({ error: `HTTP ${res.status}` }))
          setState((s) => ({ ...s, step: 'ready', error: data.error || 'Scraper failed' }))
          stopPolling()
        }
      })
      .catch((e: unknown) => {
        const msg = e instanceof Error ? e.message : String(e)
        setState((s) => ({ ...s, step: 'ready', error: msg }))
        stopPolling()
      })
      .finally(() => {
        fireAndForgetRef.current = false
      })
  }

  if (!isOpen) return null

  return (
    <div
      className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4"
      onClick={onClose}
    >
      <div
        className="bg-white rounded-lg shadow-xl max-w-lg w-full max-h-[80vh] overflow-y-auto"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-4 border-b">
          <h2 className="text-lg font-semibold">Wellfound Scraper</h2>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600">
            <X size={20} />
          </button>
        </div>

        {/* Body */}
        <div className="px-5 py-4">
          {/* Checking step */}
          {state.step === 'checking' && (
            <div className="flex items-center gap-3 py-8 justify-center text-gray-600">
              <Loader2 size={20} className="animate-spin" />
              <span>Checking Wellfound cookies...</span>
            </div>
          )}

          {/* Setup step */}
          {state.step === 'setup' && (
            <div className="space-y-4">
              <p className="text-sm text-gray-600">
                Wellfound requires authenticated session cookies. Follow these steps to get them:
              </p>
              <ol className="text-sm text-gray-700 space-y-2 list-decimal list-inside">
                <li>
                  Open{' '}
                  <a
                    href="https://wellfound.com/role/l/strategy-operations/austin"
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-blue-600 hover:underline inline-flex items-center gap-1"
                  >
                    Wellfound <ExternalLink size={12} />
                  </a>{' '}
                  and log in
                </li>
                <li>Open the browser console (F12 &rarr; Console)</li>
                <li>
                  Run this command{' '}
                  <button
                    type="button"
                    onClick={() => {
                      navigator.clipboard.writeText(
                        `copy(Object.fromEntries(document.cookie.split('; ').map(c => c.split(/=(.*)/s).slice(0,2))))`
                      )
                    }}
                    className="text-blue-600 hover:underline text-xs"
                  >
                    (click to copy)
                  </button>
                  <code className="block mt-1 bg-gray-100 px-2 py-1 rounded text-xs break-all select-all">
                    copy(Object.fromEntries(document.cookie.split(&apos;; &apos;).map(c =&gt; c.split(/=(.*)/s).slice(0,2))))
                  </code>
                </li>
                <li>Paste the result below (it shows &quot;undefined&quot; in the console &mdash; that&apos;s normal, the JSON is on your clipboard)</li>
              </ol>

              <textarea
                value={cookieInput}
                onChange={(e) => setCookieInput(e.target.value)}
                placeholder='{"_wellfound_session": "...", "datadome": "...", ...}'
                className="w-full h-32 border rounded-md px-3 py-2 text-sm font-mono bg-gray-50 focus:outline-none focus:ring-2 focus:ring-blue-500"
              />

              {state.error && (
                <div className="flex items-start gap-2 text-sm text-red-600 bg-red-50 rounded-md px-3 py-2">
                  <AlertCircle size={16} className="mt-0.5 flex-shrink-0" />
                  <span>{state.error}</span>
                </div>
              )}

              <button
                onClick={saveCookies}
                disabled={saving || !cookieInput.trim()}
                className={`w-full px-4 py-2 text-sm rounded-md font-medium ${
                  saving || !cookieInput.trim()
                    ? 'bg-gray-100 text-gray-400 cursor-not-allowed'
                    : 'bg-blue-600 text-white hover:bg-blue-700'
                }`}
              >
                {saving ? (
                  <span className="flex items-center justify-center gap-2">
                    <Loader2 size={16} className="animate-spin" />
                    Validating & Saving...
                  </span>
                ) : (
                  'Validate & Save'
                )}
              </button>
            </div>
          )}

          {/* Ready step */}
          {state.step === 'ready' && (
            <div className="space-y-4">
              <div className="flex items-center gap-2 text-green-600">
                <CheckCircle2 size={20} />
                <span className="font-medium">Cookies valid</span>
              </div>

              {state.error && (
                <div className="flex items-start gap-2 text-sm text-red-600 bg-red-50 rounded-md px-3 py-2">
                  <AlertCircle size={16} className="mt-0.5 flex-shrink-0" />
                  <span>{state.error}</span>
                </div>
              )}

              <p className="text-sm text-gray-600">
                Scrapes all pages of 6 search queries for Strategy & Ops roles in Austin and US-wide,
                then enriches new jobs with full descriptions.
              </p>

              <button
                onClick={runScraper}
                className="w-full px-4 py-2 text-sm rounded-md font-medium bg-blue-600 text-white hover:bg-blue-700 flex items-center justify-center gap-2"
              >
                <Play size={16} />
                Run Wellfound Scraper
              </button>

              <button
                onClick={() => setState((s) => ({ ...s, step: 'setup', error: null }))}
                className="text-sm text-gray-500 hover:text-gray-700 underline"
              >
                Update cookies
              </button>
            </div>
          )}

          {/* Running step — live progress */}
          {state.step === 'running' && (
            <div className="space-y-4 py-2">
              <ProgressView progress={progress} />
              <p className="text-xs text-gray-400 text-center">
                You can close this modal and come back to check progress.
              </p>
            </div>
          )}

          {/* Done step */}
          {state.step === 'done' && progress && (
            <DoneView
              progress={progress}
              onRunAgain={() => {
                setProgress(null)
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
        <span>Starting...</span>
      </div>
    )
  }

  const p = progress
  const time = elapsed(p.started_at)

  return (
    <div className="space-y-3">
      {/* Phase indicator */}
      <div className="flex items-center gap-3">
        <Loader2 size={20} className="animate-spin text-blue-600" />
        <div className="flex-1">
          {p.status === 'scraping' && (
            <span className="font-medium text-gray-800">
              Scraping{p.total_paths ? ` (query ${(p.paths_completed ?? 0) + 1}/${p.total_paths})` : '...'}
            </span>
          )}
          {p.status === 'upserting' && (
            <span className="font-medium text-gray-800">Saving {p.jobs_found} jobs to database...</span>
          )}
          {p.status === 'enriching' && (
            <span className="font-medium text-gray-800">
              Enriching descriptions ({p.enriched ?? 0}/{p.enrich_total ?? '?'})...
            </span>
          )}
        </div>
        {time && <span className="text-xs text-gray-400">{time}</span>}
      </div>

      {/* Scraping details */}
      {p.status === 'scraping' && (
        <div className="bg-gray-50 rounded-md p-3 space-y-1.5 text-sm">
          {p.current_path && (
            <div className="text-gray-600 text-xs font-mono truncate">
              {formatPath(p.current_path)} &middot; page {p.current_page}
            </div>
          )}
          <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-gray-700">
            <div><span className="text-gray-500">Pages fetched:</span> {p.pages_fetched ?? 0}</div>
            <div><span className="text-gray-500">Jobs found:</span> {p.jobs_found ?? 0}</div>
          </div>
          {/* Progress bar */}
          {p.total_paths && p.total_paths > 0 && (
            <div className="w-full bg-gray-200 rounded-full h-1.5 mt-1">
              <div
                className="bg-blue-600 h-1.5 rounded-full transition-all duration-500"
                style={{ width: `${Math.min(100, ((p.paths_completed ?? 0) / p.total_paths) * 100)}%` }}
              />
            </div>
          )}
        </div>
      )}

      {/* Enriching details */}
      {p.status === 'enriching' && (
        <div className="bg-gray-50 rounded-md p-3 space-y-1.5 text-sm">
          <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-gray-700">
            <div><span className="text-gray-500">Enriched:</span> {p.enriched ?? 0}</div>
            <div><span className="text-gray-500">Failed:</span> {p.enrich_failed ?? 0}</div>
          </div>
          {(p.enrich_failed ?? 0) > 0 && (
            <div className="text-xs text-amber-600">
              {p.enrich_failed} job{p.enrich_failed !== 1 ? 's' : ''} couldn&apos;t be enriched
            </div>
          )}
          {/* Progress bar */}
          {p.enrich_total && p.enrich_total > 0 && (
            <div className="w-full bg-gray-200 rounded-full h-1.5 mt-1">
              <div
                className="bg-orange-500 h-1.5 rounded-full transition-all duration-500"
                style={{ width: `${Math.min(100, (((p.enriched ?? 0) + (p.enrich_failed ?? 0)) / p.enrich_total) * 100)}%` }}
              />
            </div>
          )}
        </div>
      )}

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
          <div>
            <span className="text-gray-500">Enriched:</span>{' '}
            <span className="font-medium">{p.enriched ?? 0}</span>
            {(p.enrich_failed ?? 0) > 0 && (
              <span className="text-red-500 text-xs ml-1">({p.enrich_failed} failed)</span>
            )}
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
