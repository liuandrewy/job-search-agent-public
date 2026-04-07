'use client'

import { useSyncExternalStore } from 'react'
import { X, Sparkles, CheckCircle, AlertCircle, Loader2 } from 'lucide-react'

// ---------------------------------------------------------------------------
// Module-level store (same pattern as toast.tsx — no context provider needed)
// ---------------------------------------------------------------------------

type EnrichStatus = 'idle' | 'running' | 'success' | 'error'

interface EnrichState {
  status: EnrichStatus
  message: string
  summary: { enriched: number; marked: number; skipped: number; errors: number; total: number } | null
}

let state: EnrichState = { status: 'idle', message: '', summary: null }
const listeners = new Set<() => void>()

function emit() {
  listeners.forEach(fn => fn())
}

function setState(next: EnrichState) {
  state = next
  emit()
}

function subscribe(cb: () => void) {
  return () => { listeners.delete(cb) }
  // Fixed: must add first
}

function subscribeFn(cb: () => void) {
  listeners.add(cb)
  return () => { listeners.delete(cb) }
}

function getSnapshot() {
  return state
}

/** Trigger enrichment — call from anywhere (e.g. GlobalFab). */
export async function startEnrich() {
  if (state.status === 'running') return // prevent double-click

  setState({ status: 'running', message: 'Enriching job descriptions...', summary: null })

  try {
    const res = await fetch('/api/enrich', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({}),
    })
    const data = await res.json()

    if (res.ok) {
      setState({
        status: 'success',
        message: data.message || 'Enrichment complete',
        summary: data.summary || null,
      })
      window.dispatchEvent(new CustomEvent('jobs-updated'))
    } else {
      setState({
        status: 'error',
        message: data.error || 'Enrichment failed',
        summary: null,
      })
    }
  } catch (e: unknown) {
    const msg = e instanceof Error ? e.message : 'Unknown error'
    setState({ status: 'error', message: msg, summary: null })
  }
}

/** Dismiss the bar. */
export function dismissEnrich() {
  setState({ status: 'idle', message: '', summary: null })
}

/** Check if enrichment is currently running (for disabling buttons). */
export function useEnrichRunning(): boolean {
  const s = useSyncExternalStore(subscribeFn, getSnapshot, getSnapshot)
  return s.status === 'running'
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function EnrichProgressBar() {
  const s = useSyncExternalStore(subscribeFn, getSnapshot, getSnapshot)

  if (s.status === 'idle') return null

  const isRunning = s.status === 'running'
  const isSuccess = s.status === 'success'
  const isError = s.status === 'error'

  return (
    <div
      className={`fixed bottom-0 left-0 right-0 z-50 border-t shadow-lg transition-all duration-300 ${
        isRunning ? 'bg-purple-50 border-purple-200' :
        isSuccess ? 'bg-green-50 border-green-200' :
        'bg-red-50 border-red-200'
      }`}
    >
      {/* Indeterminate progress bar */}
      {isRunning && (
        <div className="h-1 w-full bg-purple-100 overflow-hidden">
          <div className="h-full bg-purple-500 animate-enrich-progress" />
        </div>
      )}

      {/* Content row */}
      <div className="flex items-center gap-3 px-4 py-2.5 max-w-screen-xl mx-auto">
        {/* Icon */}
        {isRunning && <Loader2 className="w-4 h-4 text-purple-600 animate-spin flex-shrink-0" />}
        {isSuccess && <CheckCircle className="w-4 h-4 text-green-600 flex-shrink-0" />}
        {isError && <AlertCircle className="w-4 h-4 text-red-600 flex-shrink-0" />}

        {/* Label */}
        <Sparkles className={`w-4 h-4 flex-shrink-0 ${
          isRunning ? 'text-purple-500' : isSuccess ? 'text-green-500' : 'text-red-500'
        }`} />

        {/* Message */}
        <span className={`text-sm font-medium ${
          isRunning ? 'text-purple-700' : isSuccess ? 'text-green-700' : 'text-red-700'
        }`}>
          {s.message}
        </span>

        {/* Summary chips */}
        {s.summary && (
          <div className="hidden sm:flex items-center gap-2 ml-2">
            {s.summary.enriched > 0 && (
              <span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium bg-green-100 text-green-700">
                {s.summary.enriched} enriched
              </span>
            )}
            {s.summary.skipped > 0 && (
              <span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium bg-gray-100 text-gray-600">
                {s.summary.skipped} skipped
              </span>
            )}
            {s.summary.errors > 0 && (
              <span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium bg-red-100 text-red-700">
                {s.summary.errors} errors
              </span>
            )}
          </div>
        )}

        {/* Spacer */}
        <div className="flex-1" />

        {/* Close button (only when not running) */}
        {!isRunning && (
          <button
            onClick={dismissEnrich}
            className={`p-1 rounded-md transition-colors ${
              isSuccess
                ? 'hover:bg-green-200 text-green-500'
                : 'hover:bg-red-200 text-red-500'
            }`}
            title="Dismiss"
          >
            <X className="w-4 h-4" />
          </button>
        )}
      </div>
    </div>
  )
}
