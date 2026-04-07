'use client'

import { useEffect, useState, useCallback, useRef } from 'react'
import { X, Loader2, CheckCircle2, AlertCircle, Play, ClipboardCheck, Globe, Terminal, RotateCw } from 'lucide-react'

interface EnrichProgress {
  status: 'idle' | 'ingesting' | 'done' | 'error'
  started_at?: string
  completed_at?: string
  total?: number
  success?: number
  fail?: number
  updated?: number
  failed?: number
  errors?: string[]
  error?: string
}

interface Candidate {
  jk: string
  title: string
  company_name: string
}

type Step = 'checking' | 'ready' | 'waiting' | 'running' | 'done'

export interface IndeedEnrichState {
  step: Step
  error: string | null
}

export const INITIAL_ENRICH_STATE: IndeedEnrichState = {
  step: 'checking',
  error: null,
}

interface Props {
  isOpen: boolean
  onClose: () => void
  state: IndeedEnrichState
  setState: (s: IndeedEnrichState | ((prev: IndeedEnrichState) => IndeedEnrichState)) => void
  onJobsEnriched: () => void
}

function elapsed(startedAt?: string): string {
  if (!startedAt) return ''
  const sec = Math.floor((Date.now() - new Date(startedAt).getTime()) / 1000)
  if (sec < 60) return `${sec}s`
  return `${Math.floor(sec / 60)}m ${sec % 60}s`
}

function generateEnrichScript(dashboardUrl: string, candidates: Candidate[]): string {
  const jobList = JSON.stringify(candidates.map(c => ({ jk: c.jk, title: c.title, company: c.company_name })))

  return `(async () => {
  const ORIGIN = '${dashboardUrl}';
  const jobs = ${jobList};
  console.log('Indeed Enricher: ' + jobs.length + ' jobs to enrich');

  const results = [];
  let success = 0, fail = 0;

  for (let i = 0; i < jobs.length; i++) {
    const job = jobs[i];
    console.log('[' + (i + 1) + '/' + jobs.length + '] Fetching: ' + job.title + ' @ ' + job.company);

    try {
      const res = await fetch('/viewjob?jk=' + job.jk);
      if (!res.ok) {
        console.log('  HTTP ' + res.status + ', skipping');
        fail++;
        continue;
      }

      const html = await res.text();

      // Check for CAPTCHA / unusual traffic
      if (html.includes('unusual traffic') || html.includes('captcha') || html.includes('hcaptcha')) {
        console.log('  CAPTCHA detected! Stopping early with partial results.');
        break;
      }

      const doc = new DOMParser().parseFromString(html, 'text/html');
      const descEl = doc.querySelector('#jobDescriptionText');
      if (!descEl) {
        console.log('  No description found');
        fail++;
        continue;
      }

      const description = descEl.innerHTML.trim();

      // Try to extract employment type
      const typeEl = doc.querySelector('[data-testid="jobsearch-JobInfoHeader-employmentType"]') ||
        doc.querySelector('.jobsearch-JobMetadataHeader-item');
      const employment_type = typeEl?.textContent?.trim() || undefined;

      // Try to extract salary
      const salaryEl = doc.querySelector('#salaryInfoAndJobType span') ||
        doc.querySelector('[data-testid="attribute_snippet_testid"]');
      const salary = salaryEl?.textContent?.trim() || undefined;

      results.push({ jk: job.jk, description, employment_type, salary });
      success++;
      console.log('  OK (' + description.length + ' chars)');
    } catch (e) {
      console.error('  Error:', e);
      fail++;
    }

    // Delay: 3-5s between fetches, 15-25s break every 20 jobs
    if (i < jobs.length - 1) {
      if ((i + 1) % 20 === 0) {
        const pause = 15000 + Math.random() * 10000;
        console.log('  Pausing ' + Math.round(pause / 1000) + 's (every 20 jobs)...');
        await new Promise(r => setTimeout(r, pause));
      } else {
        await new Promise(r => setTimeout(r, 3000 + Math.random() * 2000));
      }
    }
  }

  const payload = {
    type: 'indeed-enrich-results',
    enrichments: results,
    stats: { success, fail, total: jobs.length }
  };
  window.__indeedEnrichPayload = payload;
  console.log('Done! ' + success + '/' + jobs.length + ' enriched (' + fail + ' failed).');

  let sent = false;
  if (window.opener) {
    try { window.opener.postMessage(payload, ORIGIN); console.log('Sent to dashboard via postMessage.'); sent = true; } catch(e) {}
  }
  try { copy(JSON.stringify(payload)); console.log('Results copied to clipboard.'); } catch(e) { console.log('Could not copy to clipboard.'); }
  if (!sent) console.log('Go back to the dashboard and click "Paste Results".');
  else console.log('If the dashboard did not update, click "Paste Results" on the modal.');
  console.log('Backup: type copy(JSON.stringify(window.__indeedEnrichPayload)) to re-copy.');
})();`
}

export function IndeedEnrichModal({ isOpen, onClose, state, setState, onJobsEnriched }: Props) {
  const [progress, setProgress] = useState<EnrichProgress | null>(null)
  const [candidates, setCandidates] = useState<Candidate[]>([])
  const [candidateCount, setCandidateCount] = useState(0)
  const pollingRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const submittedRef = useRef(false)

  const pollStatus = useCallback(async () => {
    try {
      const res = await fetch('/api/indeed/enrich-status')
      const data: EnrichProgress = await res.json()
      setProgress(data)

      if (data.status === 'ingesting') {
        setState((s) => ({ ...s, step: 'running', error: null }))
      } else if (data.status === 'done') {
        setState((s) => ({ ...s, step: 'done', error: null }))
        if (data.updated && data.updated > 0) onJobsEnriched()
        stopPolling()
      } else if (data.status === 'error') {
        setState((s) => ({ ...s, step: 'ready', error: data.error || 'Enrichment failed' }))
        stopPolling()
      }
    } catch {
      // keep trying
    }
  }, [setState, onJobsEnriched])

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

  const submitEnrichments = useCallback(async (enrichments: unknown[], stats: unknown) => {
    if (submittedRef.current) return
    submittedRef.current = true
    setState((s) => ({ ...s, step: 'running', error: null }))
    startPolling()
    try {
      const res = await fetch('/api/indeed/enrich-ingest', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ enrichments, stats }),
      })
      if (!res.ok) {
        const data = await res.json().catch(() => ({ error: `HTTP ${res.status}` }))
        submittedRef.current = false
        stopPolling()
        setState((s) => ({ ...s, step: 'waiting', error: data.error || 'Ingest failed — click Paste Results to retry' }))
      }
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : String(e)
      submittedRef.current = false
      stopPolling()
      setState((s) => ({ ...s, step: 'waiting', error: msg }))
    }
  }, [setState])

  // Listen for postMessage from Indeed tab
  useEffect(() => {
    if (!isOpen || state.step !== 'waiting') return

    function handleMessage(event: MessageEvent) {
      if (event.origin !== 'https://www.indeed.com') return
      if (!event.data || event.data.type !== 'indeed-enrich-results') return
      if (!Array.isArray(event.data.enrichments) || event.data.enrichments.length === 0) return
      submitEnrichments(event.data.enrichments, event.data.stats)
    }

    window.addEventListener('message', handleMessage)
    return () => window.removeEventListener('message', handleMessage)
  }, [isOpen, state.step, submitEnrichments])

  // Read clipboard fallback
  async function handlePaste() {
    try {
      const text = await navigator.clipboard.readText()
      const data = JSON.parse(text)
      if (data.type !== 'indeed-enrich-results' || !Array.isArray(data.enrichments) || data.enrichments.length === 0) {
        setState((s) => ({ ...s, error: 'Clipboard does not contain enrichment data. Make sure the script finished running.' }))
        return
      }
      submitEnrichments(data.enrichments, data.stats)
    } catch {
      setState((s) => ({ ...s, error: 'Could not read clipboard. Make sure the script finished and try again.' }))
    }
  }

  useEffect(() => {
    return () => stopPolling()
  }, [])

  // On modal open, check server state and sync UI accordingly
  const checkStatus = useCallback(async () => {
    setState((s) => ({ ...s, step: 'checking', error: null }))

    // Check if a run is actively in progress
    try {
      const statusRes = await fetch('/api/indeed/enrich-status')
      const statusData: EnrichProgress = await statusRes.json()
      setProgress(statusData)

      if (statusData.status === 'ingesting') {
        setState((s) => ({ ...s, step: 'running', error: null }))
        startPolling()
        return
      }
      // For 'done', 'error', 'idle' — always fall through to load
      // fresh candidates. A stale 'done' from a previous run should
      // not prevent discovering new unenriched jobs.
      if (statusData.status === 'error') {
        setState((s) => ({ ...s, step: 'ready', error: statusData.error || 'Previous enrichment failed' }))
      }
    } catch {
      // ignore
    }

    // Load candidates (always, unless actively ingesting)
    try {
      const res = await fetch('/api/indeed/enrich-candidates')
      const data = await res.json()
      setCandidates(data.candidates || [])
      setCandidateCount(data.total || 0)
    } catch {
      // ignore
    }

    submittedRef.current = false
    setState((s) => ({ ...s, step: 'ready', error: s.error }))
  }, [setState, onJobsEnriched])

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

  async function handleStart() {
    submittedRef.current = false
    await fetch('/api/indeed/enrich-status', { method: 'POST' })
    const script = generateEnrichScript(window.location.origin, candidates)
    navigator.clipboard.writeText(script)
    window.open('https://www.indeed.com/viewjob?jk=' + candidates[0]?.jk, '_blank')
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
          <h2 className="text-lg font-semibold">Indeed Enrich Descriptions</h2>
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
              <span>Loading candidates...</span>
            </div>
          )}

          {/* Ready */}
          {state.step === 'ready' && (
            <div className="space-y-4">
              {candidates.length === 0 ? (
                <div className="text-center py-6">
                  <CheckCircle2 size={32} className="mx-auto text-green-500 mb-2" />
                  <p className="text-sm text-gray-600">All Indeed jobs already have descriptions.</p>
                </div>
              ) : (
                <>
                  <p className="text-sm text-gray-600">
                    <span className="font-semibold text-gray-900">{candidateCount}</span> Indeed jobs need full descriptions.
                    This script fetches each job page from indeed.com using your browser session.
                  </p>
                  <p className="text-xs text-gray-500">
                    Estimated time: ~{Math.ceil(candidates.length * 5 / 60)} minutes ({candidates.length} jobs, 3-5s each).
                  </p>

                  {/* Sample of candidates */}
                  <div className="bg-gray-50 rounded-md p-3 max-h-32 overflow-y-auto">
                    <div className="text-xs text-gray-500 mb-1">Sample jobs:</div>
                    <ul className="space-y-0.5">
                      {candidates.slice(0, 5).map((c) => (
                        <li key={c.jk} className="text-sm text-gray-700 truncate">
                          {c.title} @ {c.company_name}
                        </li>
                      ))}
                      {candidates.length > 5 && (
                        <li className="text-xs text-gray-400">...and {candidates.length - 5} more</li>
                      )}
                    </ul>
                  </div>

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
                    Start Enrichment ({candidates.length} jobs)
                  </button>
                </>
              )}
            </div>
          )}

          {/* Waiting */}
          {state.step === 'waiting' && (
            <div className="space-y-5">
              <div className="space-y-3">
                <div className="flex items-start gap-3">
                  <div className="w-6 h-6 rounded-full bg-green-100 flex items-center justify-center flex-shrink-0 mt-0.5">
                    <ClipboardCheck size={14} className="text-green-600" />
                  </div>
                  <div>
                    <div className="text-sm font-medium text-green-700">Script copied to clipboard</div>
                  </div>
                </div>

                <div className="flex items-start gap-3">
                  <div className="w-6 h-6 rounded-full bg-green-100 flex items-center justify-center flex-shrink-0 mt-0.5">
                    <Globe size={14} className="text-green-600" />
                  </div>
                  <div>
                    <div className="text-sm font-medium text-green-700">Indeed tab opened</div>
                  </div>
                </div>

                <div className="flex items-start gap-3">
                  <div className="w-6 h-6 rounded-full bg-blue-100 flex items-center justify-center flex-shrink-0 mt-0.5">
                    <Terminal size={14} className="text-blue-600" />
                  </div>
                  <div>
                    <div className="text-sm font-medium text-gray-900">Paste the script in Indeed&apos;s console</div>
                    <div className="text-xs text-gray-500 mt-1 space-y-1">
                      <div>In the Indeed tab that just opened:</div>
                      <div className="flex items-center gap-2">
                        <kbd className="px-1.5 py-0.5 bg-gray-100 border rounded text-[11px] font-mono">F12</kbd>
                        <span>to open DevTools</span>
                      </div>
                      <div className="flex items-center gap-2">
                        <span>Click the</span>
                        <kbd className="px-1.5 py-0.5 bg-gray-100 border rounded text-[11px] font-mono">Console</kbd>
                        <span>tab</span>
                      </div>
                      <div className="flex items-center gap-2">
                        <kbd className="px-1.5 py-0.5 bg-gray-100 border rounded text-[11px] font-mono">Ctrl+V</kbd>
                        <span>then</span>
                        <kbd className="px-1.5 py-0.5 bg-gray-100 border rounded text-[11px] font-mono">Enter</kbd>
                      </div>
                    </div>
                  </div>
                </div>

                <div className="flex items-start gap-3">
                  <div className="w-6 h-6 rounded-full bg-gray-100 flex items-center justify-center flex-shrink-0 mt-0.5">
                    <Loader2 size={14} className="text-gray-400 animate-spin" />
                  </div>
                  <div>
                    <div className="text-sm text-gray-400">Waiting for results (~{Math.ceil(candidates.length * 5 / 60)} min)...</div>
                    <div className="text-xs text-gray-400 mt-0.5">May auto-detect, or paste results below.</div>
                  </div>
                </div>
              </div>

              {state.error && (
                <div className="flex items-start gap-2 text-sm text-red-600 bg-red-50 rounded-md px-3 py-2">
                  <AlertCircle size={16} className="mt-0.5 flex-shrink-0" />
                  <span>{state.error}</span>
                </div>
              )}

              <button
                onClick={handlePaste}
                className="w-full px-4 py-2.5 text-sm rounded-md font-medium bg-blue-600 text-white hover:bg-blue-700 flex items-center justify-center gap-2"
              >
                <ClipboardCheck size={16} />
                Paste Results from Clipboard
              </button>

              <div className="text-xs text-gray-400 text-center">
                After the script finishes, it copies results to your clipboard. Click above to paste them in.
              </div>

              <button
                onClick={() => {
                  navigator.clipboard.writeText(generateEnrichScript(window.location.origin, candidates))
                }}
                className="w-full px-3 py-1.5 text-xs rounded-md font-medium bg-white border border-gray-200 text-gray-500 hover:bg-gray-50 flex items-center justify-center gap-1.5"
              >
                <RotateCw size={12} />
                Re-copy script to clipboard
              </button>
            </div>
          )}

          {/* Running */}
          {state.step === 'running' && (
            <div className="space-y-4 py-2">
              <div className="flex items-center gap-3">
                <Loader2 size={20} className="animate-spin text-blue-600" />
                <div className="flex-1">
                  <span className="font-medium text-gray-800">
                    Saving enriched descriptions...
                  </span>
                </div>
                {progress?.started_at && (
                  <span className="text-xs text-gray-400">{elapsed(progress.started_at)}</span>
                )}
              </div>
              <p className="text-xs text-gray-400 text-center">
                You can close this modal and come back to check progress.
              </p>
            </div>
          )}

          {/* Done */}
          {state.step === 'done' && progress && (
            <div className="space-y-4">
              <div className="flex items-center gap-2 text-green-600 font-medium">
                <CheckCircle2 size={20} />
                Enrichment complete
              </div>

              <div className="bg-gray-50 rounded-md p-4 space-y-2 text-sm">
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <span className="text-gray-500">Descriptions saved:</span>{' '}
                    <span className="font-medium text-green-600">{progress.updated ?? 0}</span>
                  </div>
                  <div>
                    <span className="text-gray-500">Failed:</span>{' '}
                    <span className="font-medium">{progress.failed ?? 0}</span>
                  </div>
                  <div>
                    <span className="text-gray-500">Script fetched:</span>{' '}
                    <span className="font-medium">{progress.success ?? 0}/{progress.total ?? 0}</span>
                  </div>
                </div>
              </div>

              {progress.errors && progress.errors.length > 0 && (
                <div className="bg-red-50 rounded-md p-3 text-sm">
                  <div className="flex items-center gap-1 text-red-600 font-medium mb-1">
                    <AlertCircle size={14} />
                    {progress.errors.length} error{progress.errors.length !== 1 ? 's' : ''}
                  </div>
                  <ul className="text-red-700 space-y-0.5 text-xs max-h-24 overflow-y-auto">
                    {progress.errors.map((e, i) => (
                      <li key={i}>{e}</li>
                    ))}
                  </ul>
                </div>
              )}

              <div className="flex gap-3">
                <button
                  onClick={() => {
                    setProgress(null)
                    submittedRef.current = false
                    setState({ step: 'checking', error: null })
                  }}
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
          )}
        </div>
      </div>
    </div>
  )
}
