'use client'

import { useEffect, useState, useRef, useCallback } from 'react'
import { Job, JudgeReview } from '@/lib/types'
import { parseReasoning } from '@/lib/resume-match-utils'
import { supabase } from '@/lib/supabase'
import { JobActions } from './job-actions'
import { format, differenceInDays } from 'date-fns'
import { getSourceLabel } from './analytics/source-colors'
import { getJobOutboundUrl } from '@/lib/job-links'
import {
  X,
  ExternalLink,
  MapPin,
  Building2,
  Calendar,
  DollarSign,
  Briefcase,
  Clock,
  Loader2,
  Pencil,
  Globe,
  Check,
  XCircle,
} from 'lucide-react'

interface JobDetailModalProps {
  job: Job | null
  isOpen: boolean
  onClose: () => void
  onJobTracked?: (jobId: string, stage: string | null, appId: string | null) => void
  onJobHidden?: (jobId: string) => void
  onJobUpdated?: (jobId: string, updates: Partial<Job>) => void
  judgeReviewProp?: JudgeReview | null
}

type SaveFieldResult =
  | { ok: true }
  | { ok: false; error: string; code?: string }

// Parse salary text into min/max numbers
function parseSalaryInput(text: string): { min: number | null; max: number | null } {
  const rangeMatch = text.match(/\$?\s*([\d,.]+)\s*[kK]?\s*[-–—to]+\s*\$?\s*([\d,.]+)\s*[kK]?/i)
  if (rangeMatch) {
    let low = parseFloat(rangeMatch[1].replace(/,/g, ''))
    let high = parseFloat(rangeMatch[2].replace(/,/g, ''))
    if (low < 1000) low *= 1000
    if (high < 1000) high *= 1000
    return { min: Math.round(low), max: Math.round(high) }
  }
  const singleMatch = text.match(/\$?\s*([\d,.]+)\s*[kK]?/)
  if (singleMatch) {
    let val = parseFloat(singleMatch[1].replace(/,/g, ''))
    if (val < 1000) val *= 1000
    return { min: Math.round(val), max: Math.round(val) }
  }
  return { min: null, max: null }
}

// Decode HTML entities and strip HTML tags (used for snippet fallback)
function cleanHtml(text: string): string {
  if (!text) return ''
  let decoded = text
  decoded = decoded.replace(/&#(\d+);/g, (_, num) => String.fromCharCode(parseInt(num, 10)))
  decoded = decoded.replace(/&#x([0-9a-fA-F]+);/g, (_, hex) => String.fromCharCode(parseInt(hex, 16)))
  const entities: Record<string, string> = {
    '&lt;': '<', '&gt;': '>', '&quot;': '"', '&#39;': "'", '&apos;': "'",
    '&amp;': '&', '&nbsp;': ' ', '&ndash;': '–', '&mdash;': '—',
  }
  for (const [entity, char] of Object.entries(entities)) {
    decoded = decoded.split(entity).join(char)
  }
  decoded = decoded.replace(/<[^>]*>?/g, ' ').replace(/\s+/g, ' ')
  return decoded.trim()
}

// Detect whether content is HTML (vs markdown/plain text)
function isHtml(text: string): boolean {
  return /<(p|div|ul|ol|li|h[1-6]|br|table|strong|em)\b[^>]*>/i.test(text)
}

// Sanitize HTML to only allow safe tags (content comes from trusted ATS APIs)
const ALLOWED_TAGS = new Set([
  'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'p', 'br', 'hr',
  'ul', 'ol', 'li', 'strong', 'b', 'em', 'i', 'u',
  'a', 'div', 'span', 'table', 'thead', 'tbody', 'tr', 'th', 'td',
])

function sanitizeHtml(html: string): string {
  if (!html) return ''
  // Remove script, style, iframe, form tags and their content
  let clean = html.replace(/<(script|style|iframe|form)[^>]*>[\s\S]*?<\/\1>/gi, '')
  // Remove self-closing dangerous tags (img, input, embed, etc.)
  clean = clean.replace(/<(img|input|embed|object|source|link)[^>]*\/?>/gi, '')
  // Strip leftover CSS-like blocks (e.g. ".class { color: red; }" leaked text)
  clean = clean.replace(/[.#][a-zA-Z][\w-]*\s*\{[^}]*\}/g, '')
  // Clean up &nbsp; to regular spaces before empty-element removal
  clean = clean.replace(/&nbsp;/g, ' ')
  // Remove empty elements (contained only whitespace/br tags)
  // Repeat to handle nested empty containers
  for (let i = 0; i < 3; i++) {
    clean = clean.replace(/<(div|span|p|section|h[1-6])[^>]*>\s*(<br\s*\/?>)*\s*<\/\1>/gi, '')
  }
  // Strip disallowed tags but keep their content
  clean = clean.replace(/<\/?([a-zA-Z][a-zA-Z0-9]*)\b[^>]*>/g, (match, tag) => {
    if (ALLOWED_TAGS.has(tag.toLowerCase())) return match
    return ''
  })
  // Remove all attributes except href on <a> tags
  clean = clean.replace(/<([a-zA-Z][a-zA-Z0-9]*)\s+[^>]*>/g, (match, tag) => {
    if (tag.toLowerCase() === 'a') {
      const href = match.match(/href="[^"]*"|href='[^']*'/)
      return href ? `<a ${href[0]}>` : `<a>`
    }
    return `<${tag}>`
  })
  // Collapse excessive whitespace and blank lines
  clean = clean.replace(/(\s*<br\s*\/?>\s*){3,}/gi, '<br><br>')
  clean = clean.replace(/^\s+/, '')
  return clean
}

// Convert simple markdown (bold, bullets, newlines) to HTML
function simpleMarkdown(text: string): string {
  let html = text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
  // Headings: # → h2, ## → h3, ### → h4 (h1 reserved for page title)
  html = html.replace(/^###\s+(.+)$/gm, '<h4>$1</h4>')
  html = html.replace(/^##\s+(.+)$/gm, '<h3>$1</h3>')
  html = html.replace(/^#\s+(.+)$/gm, '<h2>$1</h2>')
  // Horizontal rules
  html = html.replace(/^---+$/gm, '<hr>')
  // Bold
  html = html.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
  // Links: [text](url)
  html = html.replace(/\[([^\]]+)\]\(([^)]+)\)/g, '<a href="$2">$1</a>')
  // Bullets: * or -
  html = html.replace(/^[*-]\s+(.+)$/gm, '<li>$1</li>')
  // Line breaks
  html = html.replace(/\n{2,}/g, '<br><br>')
  html = html.replace(/\n/g, '<br>')
  // Wrap consecutive <li> runs in <ul>
  html = html.replace(/(<li>[\s\S]*?<\/li>(?:<br>)?)+/g, (m) =>
    `<ul>${m.replace(/<br>/g, '')}</ul>`
  )
  return html
}

// Decode HTML entities (e.g. &lt;p&gt; → <p>) without stripping tags
function decodeEntities(text: string): string {
  let decoded = text
  decoded = decoded.replace(/&#(\d+);/g, (_, num) => String.fromCharCode(parseInt(num, 10)))
  decoded = decoded.replace(/&#x([0-9a-fA-F]+);/g, (_, hex) => String.fromCharCode(parseInt(hex, 16)))
  const entities: Record<string, string> = {
    '&lt;': '<', '&gt;': '>', '&quot;': '"', '&#39;': "'", '&apos;': "'",
    '&amp;': '&', '&nbsp;': ' ', '&ndash;': '–', '&mdash;': '—',
  }
  for (const [entity, char] of Object.entries(entities)) {
    decoded = decoded.split(entity).join(char)
  }
  return decoded
}

// Route description through the right renderer based on format
function renderDescription(text: string): string {
  if (!text) return ''
  // Check for entity-encoded HTML (e.g. &lt;p&gt;) and decode first
  if (/&lt;(p|div|ul|ol|li|h[1-6]|br|table|strong|em)\b/i.test(text)) {
    return sanitizeHtml(decodeEntities(text))
  }
  if (isHtml(text)) {
    return sanitizeHtml(text)
  }
  // Plain text or markdown — convert to HTML, then sanitize
  return sanitizeHtml(simpleMarkdown(text))
}

// Stage badge
function StageBadge({ stage }: { stage: string | null | undefined }) {
  if (!stage) return null

  const styles: Record<string, string> = {
    saved: 'bg-gray-100 text-gray-700',
    applied: 'bg-blue-100 text-blue-700',
    screening: 'bg-purple-100 text-purple-700',
    interview: 'bg-amber-100 text-amber-700',
    offer: 'bg-green-100 text-green-700',
    rejected_app: 'bg-red-100 text-red-700',
    rejected_interview: 'bg-orange-100 text-orange-700',
  }

  return (
    <span className={`inline-flex items-center px-2.5 py-1 rounded-full text-sm font-medium ${styles[stage] || styles.saved}`}>
      {stage.charAt(0).toUpperCase() + stage.slice(1)}
    </span>
  )
}

export function JobDetailModal({ job, isOpen, onClose, onJobTracked, onJobHidden, onJobUpdated, judgeReviewProp }: JobDetailModalProps) {
  const [fullDescription, setFullDescription] = useState<string | null>(null)
  const [scoreDetails, setScoreDetails] = useState<Partial<Job> | null>(null)
  const [judgeReview, setJudgeReview] = useState<JudgeReview | null>(null)

  // Inline editing state
  const [editingUrl, setEditingUrl] = useState(false)
  const [editUrlValue, setEditUrlValue] = useState('')
  const [editingSalary, setEditingSalary] = useState(false)
  const [editSalaryValue, setEditSalaryValue] = useState('')
  const [editingDesc, setEditingDesc] = useState(false)
  const [editDescValue, setEditDescValue] = useState('')
  const [saving, setSaving] = useState<string | null>(null) // which field is saving
  const [fetchingJd, setFetchingJd] = useState(false)
  const [fetchJdError, setFetchJdError] = useState<string | null>(null)

  // Local overrides for fields updated via inline edit
  const [localUrl, setLocalUrl] = useState<string | null>(null)
  const [localSalary, setLocalSalary] = useState<{ text?: string; min?: number; max?: number } | null>(null)
  const [urlSaveError, setUrlSaveError] = useState<string | null>(null)
  const urlInputRef = useRef<HTMLInputElement>(null)
  const salaryInputRef = useRef<HTMLInputElement>(null)

  // Reset edit state when modal closes
  useEffect(() => {
    if (!isOpen) {
      setEditingUrl(false)
      setEditingSalary(false)
      setEditingDesc(false)
      setFetchJdError(null)
      setUrlSaveError(null)
      setLocalUrl(null)
      setLocalSalary(null)
    }
  }, [isOpen])

  const saveField = useCallback(async (fields: Record<string, unknown>): Promise<SaveFieldResult> => {
    if (!job) return { ok: false, error: 'No job selected' }
    try {
      const res = await fetch('/api/jobs/update', {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ jobId: job.id, ...fields }),
      })

      if (!res.ok) {
        let errorMessage = 'Save failed'
        let errorCode: string | undefined

        try {
          const data = await res.json() as { error?: string; code?: string }
          errorMessage = data.error || errorMessage
          errorCode = data.code
        } catch {
          // Ignore invalid error JSON and keep fallback message.
        }

        return { ok: false, error: errorMessage, code: errorCode }
      }

      return { ok: true }
    } catch (e) {
      return { ok: false, error: e instanceof Error ? e.message : 'Save failed' }
    }
  }, [job])

  const handleSaveUrl = useCallback(async () => {
    const trimmed = editUrlValue.trim()
    if (!trimmed || trimmed === (localUrl || job?.canonical_url)) {
      setUrlSaveError(null)
      setEditingUrl(false)
      return
    }

    setSaving('url')
    setUrlSaveError(null)
    const result = await saveField({ canonical_url: trimmed })

    if (result.ok) {
      setLocalUrl(trimmed)
      onJobUpdated?.(job!.id, { canonical_url: trimmed } as Partial<Job>)
      setEditingUrl(false)
    } else {
      setUrlSaveError(result.error)
    }

    setSaving(null)
  }, [editUrlValue, localUrl, job, saveField, onJobUpdated])

  const handleSaveSalary = useCallback(async () => {
    const trimmed = editSalaryValue.trim()
    if (!trimmed) { setEditingSalary(false); return }
    setSaving('salary')
    const { min, max } = parseSalaryInput(trimmed)
    const fields: Record<string, unknown> = { salary_text: trimmed }
    if (min) fields.salary_min = min
    if (max) fields.salary_max = max
    const result = await saveField(fields)
    if (result.ok) {
      setLocalSalary({ text: trimmed, min: min ?? undefined, max: max ?? undefined })
      onJobUpdated?.(job!.id, { salary_text: trimmed, salary_min: min, salary_max: max } as unknown as Partial<Job>)
    }
    setSaving(null)
    setEditingSalary(false)
  }, [editSalaryValue, job, saveField, onJobUpdated])

  const handleSaveDesc = useCallback(async () => {
    setSaving('desc')
    const result = await saveField({ description_full: editDescValue })
    if (result.ok) {
      setFullDescription(editDescValue)
      onJobUpdated?.(job!.id, { description_full: editDescValue } as Partial<Job>)
    }
    setSaving(null)
    setEditingDesc(false)
  }, [editDescValue, job, saveField, onJobUpdated])

  const handleFetchJd = useCallback(async () => {
    if (!job) return
    setFetchingJd(true)
    setFetchJdError(null)
    try {
      const res = await fetch('/api/jobs/fetch-jd', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ jobId: job.id }),
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data.error || 'Failed to fetch JD')
      if (data.description_full) {
        setFullDescription(data.description_full)
      }
      if (data.salary_text) {
        setLocalSalary({
          text: data.salary_text,
          min: data.salary_min ?? undefined,
          max: data.salary_max ?? undefined,
        })
      }
      onJobUpdated?.(job.id, {
        description_full: data.description_full,
        salary_text: data.salary_text,
        salary_min: data.salary_min,
        salary_max: data.salary_max,
      } as unknown as Partial<Job>)
    } catch (e: unknown) {
      setFetchJdError(e instanceof Error ? e.message : 'Unknown error')
    } finally {
      setFetchingJd(false)
    }
  }, [job, onJobUpdated])

  useEffect(() => {
    if (!isOpen) return
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', handleKeyDown)
    return () => document.removeEventListener('keydown', handleKeyDown)
  }, [isOpen, onClose])

  // Lazy-load description + reasoning in a single query when modal opens
  useEffect(() => {
    if (!isOpen || !job) { setFullDescription(null); setScoreDetails(null); return }
    if (job.description_full && job.resume_fit_reasoning) {
      setFullDescription(job.description_full)
      return
    }
    let cancelled = false
    supabase
      .from('jobs')
      .select('description_full, resume_fit_reasoning')
      .eq('id', job.id)
      .single()
      .then(({ data }) => {
        if (cancelled || !data) return
        if (data.description_full) setFullDescription(data.description_full)
        if (data.resume_fit_reasoning) setScoreDetails(data as Partial<Job>)
      })
    return () => { cancelled = true }
  }, [isOpen, job])

  // Use judge review from prop if available, otherwise lazy-load
  useEffect(() => {
    if (!isOpen || !job) { setJudgeReview(null); return }
    if (judgeReviewProp !== undefined) {
      setJudgeReview(judgeReviewProp ?? null)
      return
    }
    let cancelled = false
    supabase
      .from('judge_reviews')
      .select('*')
      .eq('job_id', job.id)
      .order('scored_at', { ascending: false })
      .limit(1)
      .then(({ data }) => {
        if (!cancelled && data && data.length > 0) {
          setJudgeReview(data[0] as JudgeReview)
        }
      })
    return () => { cancelled = true }
  }, [isOpen, job, judgeReviewProp])

  if (!isOpen || !job) return null

  // Merge lazy-loaded score details onto the job for rendering
  const displayJob = scoreDetails ? { ...job, ...scoreDetails } : job

  const description = fullDescription || job.description_full || job.description_snippet || ''
  const daysAgo = job.posted_at
    ? differenceInDays(new Date(), new Date(job.posted_at))
    : job.first_seen_at ? differenceInDays(new Date(), new Date(job.first_seen_at)) : null

  return (
    <div className="fixed inset-0 z-50 overflow-y-auto">
      {/* Backdrop */}
      <div
        className="fixed inset-0 bg-black/50 backdrop-blur-sm transition-opacity"
        onClick={onClose}
      />

      {/* Modal */}
      <div className="flex min-h-full items-center justify-center p-4">
        <div className="relative w-full max-w-3xl bg-white rounded-2xl shadow-2xl overflow-hidden">
          {/* Header */}
          <div className="relative bg-gradient-to-r from-gray-900 to-gray-800 text-white p-6">
            <button
              onClick={onClose}
              className="absolute top-4 right-4 p-2 rounded-full hover:bg-white/10 transition-colors"
            >
              <X size={20} />
            </button>

            <div className="flex items-start gap-4">
              <div className="w-14 h-14 rounded-xl bg-white/10 flex items-center justify-center text-2xl font-bold">
                {(job.company_name || 'C')[0].toUpperCase()}
              </div>
              <div className="flex-1 min-w-0">
                <h2 className="text-xl font-bold truncate">{job.title}</h2>
                <div className="flex items-center gap-2 mt-1 text-gray-300">
                  <Building2 size={16} />
                  <span>{job.company_name || 'Unknown Company'}</span>
                </div>
                <div className="flex items-center gap-4 mt-2 text-sm text-gray-400">
                  {job.location && (
                    <div className="flex items-center gap-1">
                      <MapPin size={14} />
                      <span>{job.location}</span>
                    </div>
                  )}
                  {job.is_remote && (
                    <span className="px-2 py-0.5 bg-green-500/20 text-green-300 rounded text-xs">
                      Remote
                    </span>
                  )}
                </div>
              </div>
              <div className="flex flex-col items-end gap-2">
                <StageBadge stage={job.application_stage} />
              </div>
            </div>
          </div>

          {/* Content */}
          <div className="p-6 space-y-6">
            {/* Quick Stats */}
            <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
              <div className="bg-gray-50 rounded-xl p-4">
                <div className="flex items-center gap-2 text-gray-500 text-sm mb-1">
                  <Calendar size={14} />
                  <span>Posted</span>
                </div>
                <div className="font-semibold text-gray-900">
                  {daysAgo === null ? '—' : daysAgo === 0 ? 'Today' : `${daysAgo} days ago`}
                </div>
              </div>

              <div className="bg-gray-50 rounded-xl p-4">
                <div className="flex items-center gap-2 text-gray-500 text-sm mb-1">
                  <Briefcase size={14} />
                  <span>Department</span>
                </div>
                <div className="font-semibold text-gray-900 truncate">
                  {job.department || job.team || '—'}
                </div>
              </div>

              <div className="bg-gray-50 rounded-xl p-4">
                <div className="flex items-center gap-2 text-gray-500 text-sm mb-1">
                  <Clock size={14} />
                  <span>Type</span>
                </div>
                <div className="font-semibold text-gray-900">
                  {job.employment_type || 'Full-time'}
                </div>
              </div>

              <div className="bg-gray-50 rounded-xl p-4 group/salary">
                <div className="flex items-center gap-2 text-gray-500 text-sm mb-1">
                  <DollarSign size={14} />
                  <span>Salary</span>
                  {!editingSalary && (
                    <button
                      onClick={() => {
                        const current = localSalary?.text || job.salary_text || (job.salary_min && job.salary_max ? `$${(job.salary_min / 1000).toFixed(0)}k - $${(job.salary_max / 1000).toFixed(0)}k` : '')
                        setEditSalaryValue(current)
                        setEditingSalary(true)
                        setTimeout(() => salaryInputRef.current?.focus(), 0)
                      }}
                      className="opacity-0 group-hover/salary:opacity-100 transition-opacity p-0.5 hover:bg-gray-200 rounded"
                    >
                      <Pencil size={12} />
                    </button>
                  )}
                </div>
                {editingSalary ? (
                  <div className="flex items-center gap-1">
                    <input
                      ref={salaryInputRef}
                      value={editSalaryValue}
                      onChange={(e) => setEditSalaryValue(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') handleSaveSalary()
                        if (e.key === 'Escape') setEditingSalary(false)
                      }}
                      onBlur={handleSaveSalary}
                      placeholder="$100k - $150k"
                      className="w-full text-sm font-semibold bg-white border border-gray-300 rounded px-2 py-1 focus:outline-none focus:ring-2 focus:ring-blue-500"
                      disabled={saving === 'salary'}
                    />
                    {saving === 'salary' && <Loader2 size={14} className="animate-spin text-gray-400" />}
                  </div>
                ) : (
                  <div className="font-semibold text-gray-900 truncate">
                    {localSalary?.text || job.salary_text || (job.salary_min && job.salary_max
                      ? `$${(job.salary_min / 1000).toFixed(0)}k - $${(job.salary_max / 1000).toFixed(0)}k`
                      : '—')}
                  </div>
                )}
              </div>
            </div>

            {/* Judge Score + Verdict */}
            {judgeReview && (
              <div className="flex items-center gap-3">
                <span className={`inline-flex items-center justify-center w-10 h-10 rounded-full text-lg font-bold ${
                  judgeReview.adjusted_coverage !== null && judgeReview.adjusted_coverage >= 80 ? 'bg-emerald-100 text-emerald-800' :
                  judgeReview.adjusted_coverage !== null && judgeReview.adjusted_coverage >= 60 ? 'bg-blue-100 text-blue-800' :
                  judgeReview.adjusted_coverage !== null && judgeReview.adjusted_coverage >= 40 ? 'bg-yellow-100 text-yellow-800' :
                  'bg-red-100 text-red-800'
                }`}>
                  {judgeReview.adjusted_coverage !== null ? `${judgeReview.adjusted_coverage}%` : '—'}
                </span>
                <div className="flex flex-col">
                  <span className="text-sm font-medium text-gray-700">
                    Judge: {judgeReview.verdict.replace('_', ' ')}
                    {judgeReview.confidence !== 'high' && <span className="text-gray-400 ml-1">({judgeReview.confidence})</span>}
                  </span>
                  <span className="text-xs text-gray-500">{judgeReview.one_liner}</span>
                </div>
              </div>
            )}

            {/* Description */}
            <div>
              <div className="flex items-center gap-2 mb-2">
                <h3 className="text-sm font-medium text-gray-500 uppercase tracking-wider">
                  Description
                </h3>
                {!editingDesc && (
                  <>
                    <button
                      onClick={() => {
                        setEditDescValue(fullDescription || job.description_full || job.description_snippet || '')
                        setEditingDesc(true)
                      }}
                      className="p-1 hover:bg-gray-100 rounded transition-colors text-gray-400 hover:text-gray-600"
                      title="Edit description"
                    >
                      <Pencil size={14} />
                    </button>
                    <button
                      onClick={handleFetchJd}
                      disabled={fetchingJd}
                      className="inline-flex items-center gap-1 px-2 py-1 text-xs font-medium text-gray-600 bg-gray-100 hover:bg-gray-200 rounded transition-colors disabled:opacity-50"
                      title="Fetch JD from posting site"
                    >
                      {fetchingJd ? <Loader2 size={12} className="animate-spin" /> : <Globe size={12} />}
                      Fetch JD
                    </button>
                  </>
                )}
              </div>
              {fetchJdError && (
                <div className="text-xs text-red-600 bg-red-50 rounded px-3 py-1.5 mb-2">
                  {fetchJdError}
                </div>
              )}
              {editingDesc ? (
                <div className="space-y-2">
                  <textarea
                    value={editDescValue}
                    onChange={(e) => setEditDescValue(e.target.value)}
                    className="w-full h-80 bg-white border border-gray-300 rounded-xl p-4 text-gray-700 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-blue-500 resize-y"
                    onKeyDown={(e) => {
                      if (e.key === 'Escape') setEditingDesc(false)
                    }}
                  />
                  <div className="flex items-center gap-2">
                    <button
                      onClick={handleSaveDesc}
                      disabled={saving === 'desc'}
                      className="inline-flex items-center gap-1 px-3 py-1.5 text-sm font-medium text-white bg-gray-900 hover:bg-gray-800 rounded-lg transition-colors disabled:opacity-50"
                    >
                      {saving === 'desc' ? <Loader2 size={14} className="animate-spin" /> : <Check size={14} />}
                      Save
                    </button>
                    <button
                      onClick={() => setEditingDesc(false)}
                      className="inline-flex items-center gap-1 px-3 py-1.5 text-sm font-medium text-gray-600 hover:bg-gray-100 rounded-lg transition-colors"
                    >
                      <XCircle size={14} />
                      Cancel
                    </button>
                  </div>
                </div>
              ) : description ? (
                <div
                  className="job-description bg-gray-50 rounded-xl p-4 text-gray-700 text-sm max-h-[32rem] overflow-y-auto"
                  dangerouslySetInnerHTML={{ __html: renderDescription(description) }}
                />
              ) : (
                <div className="bg-gray-50 rounded-xl p-4 text-gray-400 text-sm italic">
                  No description available. Click "Fetch JD" to retrieve it.
                </div>
              )}
            </div>

            {/* Notes */}
            {job.notes && (
              <div>
                <h3 className="text-sm font-medium text-gray-500 uppercase tracking-wider mb-2">
                  Your Notes
                </h3>
                <div className="bg-yellow-50 rounded-xl p-4 text-gray-700">
                  {job.notes}
                </div>
              </div>
            )}

            {/* Metadata */}
            <div className="flex flex-wrap gap-2 text-xs text-gray-500">
              <span className="bg-gray-100 px-2 py-1 rounded">Source: {job.source ? getSourceLabel(job.source) : '—'}</span>
              <span className="bg-gray-100 px-2 py-1 rounded">
                Found: {job.first_seen_at ? format(new Date(job.first_seen_at), 'MMM d, yyyy') : '—'}
              </span>
            </div>
          </div>

          {/* Footer Actions */}
          <div className="border-t bg-gray-50 px-6 py-4 flex items-center justify-between">
            <div className="flex items-center gap-3">
              <JobActions
                jobId={job.id}
                applicationId={job.application_id}
                companyName={job.company_name || 'Unknown'}
                roleTitle={job.title}
                applyUrl={job.canonical_url}
                stage={job.application_stage}
                flaggedForRescore={job.flagged_for_rescore === true}
                onTrack={(jobId, stage, appId) => onJobTracked?.(jobId, stage, appId)}
                onHide={(jobId) => { onJobHidden?.(jobId); onClose(); }}
              />
            </div>
            {editingUrl ? (
              <div className="flex flex-col items-end gap-1">
                <div className="flex items-center gap-2">
                  <input
                    ref={urlInputRef}
                    value={editUrlValue}
                    onChange={(e) => {
                      setEditUrlValue(e.target.value)
                      if (urlSaveError) setUrlSaveError(null)
                    }}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') handleSaveUrl()
                      if (e.key === 'Escape') {
                        setUrlSaveError(null)
                        setEditingUrl(false)
                      }
                    }}
                    onBlur={handleSaveUrl}
                    placeholder="https://..."
                    className="w-64 text-sm bg-white border border-gray-300 rounded-lg px-3 py-2 focus:outline-none focus:ring-2 focus:ring-blue-500"
                    disabled={saving === 'url'}
                  />
                  {saving === 'url' && <Loader2 size={16} className="animate-spin text-gray-400" />}
                </div>
                {urlSaveError && (
                  <div className="max-w-64 text-right text-xs text-red-600">
                    {urlSaveError}
                  </div>
                )}
              </div>
            ) : (
              <div className="flex items-center gap-2">
                <a
                  href={(() => { const u = localUrl || getJobOutboundUrl(job) || job.canonical_url; return u?.startsWith('http') ? u : `https://${u}` })()}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-2 px-4 py-2 bg-gray-900 text-white rounded-lg hover:bg-gray-800 transition-colors"
                >
                  <span>View Job Posting</span>
                  <ExternalLink size={16} />
                </a>
                <button
                  onClick={() => {
                    setEditUrlValue(localUrl || job.canonical_url || '')
                    setUrlSaveError(null)
                    setEditingUrl(true)
                    setTimeout(() => urlInputRef.current?.focus(), 0)
                  }}
                  className="p-2 text-gray-400 hover:text-gray-600 hover:bg-gray-200 rounded-lg transition-colors"
                  title="Edit URL"
                >
                  <Pencil size={14} />
                </button>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
