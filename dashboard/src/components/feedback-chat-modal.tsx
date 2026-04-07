'use client'

import { useState, useRef, useEffect } from 'react'
import { Job, FeedbackMessage } from '@/lib/types'
import { X, Send, Save, Loader2, MessageSquare } from 'lucide-react'

interface FeedbackChatModalProps {
  job: Job | null
  isOpen: boolean
  onClose: () => void
}

function ScoreBadgeSmall({ score }: { score: number }) {
  const pass = score >= 6

  return (
    <span
      className={`inline-flex items-center justify-center px-1.5 h-5 rounded text-[10px] font-bold ${
        pass ? 'bg-emerald-100 text-emerald-800' : 'bg-red-100 text-red-700'
      }`}
      title={`Score: ${score}/10`}
    >
      {pass ? 'Pass' : 'Fail'}
    </span>
  )
}

export function FeedbackChatModal({ job, isOpen, onClose }: FeedbackChatModalProps) {
  const [messages, setMessages] = useState<FeedbackMessage[]>([])
  const [input, setInput] = useState('')
  const [isLoading, setIsLoading] = useState(false)
  const [isSaving, setIsSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const messagesEndRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  // Reset state when modal opens with a new job
  useEffect(() => {
    if (isOpen && job) {
      setMessages([])
      setInput('')
      setIsLoading(false)
      setIsSaving(false)
      setSaved(false)
      setError(null)
      setTimeout(() => inputRef.current?.focus(), 100)
    }
  }, [isOpen, job?.id])

  // Auto-scroll to bottom
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages])

  useEffect(() => {
    if (!isOpen) return
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', handleKeyDown)
    return () => document.removeEventListener('keydown', handleKeyDown)
  }, [isOpen, onClose])

  if (!isOpen || !job) return null

  const jobContext = {
    title: job.title,
    company_name: job.company_name,
    location: job.location,
    resume_fit_score: job.resume_fit_score,
    resume_fit_reasoning: job.resume_fit_reasoning,
    resume_skills_gap: job.resume_skills_gap,
    resume_role_fit: job.resume_role_fit,
    resume_seniority_fit: job.resume_seniority_fit,
    resume_industry_fit: job.resume_industry_fit,
    resume_skills_fit: job.resume_skills_fit,
  }

  async function sendMessage() {
    const text = input.trim()
    if (!text || isLoading) return

    setError(null)
    const userMessage: FeedbackMessage = { role: 'user', content: text }
    const updatedMessages = [...messages, userMessage]
    setMessages(updatedMessages)
    setInput('')
    setIsLoading(true)

    try {
      const res = await fetch('/api/feedback/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ messages: updatedMessages, job: jobContext }),
      })

      const data = await res.json()
      if (!res.ok) throw new Error(data.error || 'Chat request failed')

      setMessages([...updatedMessages, { role: 'assistant', content: data.message }])
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Failed to get response'
      setError(msg)
    } finally {
      setIsLoading(false)
    }
  }

  async function saveFeedback() {
    if (messages.length === 0 || isSaving || !job) return

    setIsSaving(true)
    setError(null)

    try {
      const res = await fetch('/api/feedback', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          job_id: job.id,
          messages,
          job_context: jobContext,
        }),
      })

      const data = await res.json()
      if (!res.ok) throw new Error(data.error || 'Save failed')

      setSaved(true)
      setTimeout(() => onClose(), 1500)
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Failed to save feedback'
      setError(msg)
    } finally {
      setIsSaving(false)
    }
  }

  function handleKeyDown(e: React.KeyboardEvent) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      sendMessage()
    }
  }

  return (
    <div className="fixed inset-0 z-50 overflow-hidden">
      {/* Backdrop */}
      <div
        className="fixed inset-0 bg-black/50 backdrop-blur-sm"
        onClick={onClose}
      />

      {/* Modal */}
      <div className="flex min-h-full items-center justify-center p-4">
        <div className="relative w-full max-w-lg bg-white rounded-2xl shadow-2xl flex flex-col" style={{ maxHeight: '80vh' }}>
          {/* Header */}
          <div className="flex items-center justify-between px-4 py-3 border-b bg-gray-50 rounded-t-2xl">
            <div className="flex items-center gap-3 min-w-0">
              <MessageSquare size={18} className="text-purple-600 flex-shrink-0" />
              <div className="min-w-0">
                <div className="text-sm font-semibold text-gray-900 truncate">
                  Feedback: {job.title}
                </div>
                <div className="flex items-center gap-2 text-xs text-gray-500">
                  <span>{job.company_name}</span>
                  {job.resume_fit_score != null && (
                    <>
                      <span>·</span>
                      <ScoreBadgeSmall score={job.resume_fit_score} />
                    </>
                  )}
                </div>
              </div>
            </div>
            <button
              onClick={onClose}
              className="p-1.5 rounded-full hover:bg-gray-200 transition-colors"
            >
              <X size={18} />
            </button>
          </div>

          {/* Reasoning context (collapsed) */}
          {job.resume_fit_reasoning && (
            <div className="px-4 py-2 border-b bg-purple-50/50 text-xs text-gray-600">
              <span className="font-medium text-gray-700">AI reasoning: </span>
              {job.resume_fit_reasoning.startsWith('VERDICT:')
                ? job.resume_fit_reasoning.split('\n')[0].replace('VERDICT: ', '')
                : job.resume_fit_reasoning}
            </div>
          )}

          {/* Messages */}
          <div className="flex-1 overflow-y-auto p-4 space-y-3 min-h-[200px]">
            {messages.length === 0 && (
              <div className="text-center text-gray-400 text-sm py-8">
                Share your thoughts on this match.<br />
                Do you agree with the score? What excites or concerns you?
              </div>
            )}

            {messages.map((msg, i) => (
              <div
                key={i}
                className={`flex ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}
              >
                <div
                  className={`max-w-[80%] px-3 py-2 rounded-2xl text-sm leading-relaxed ${
                    msg.role === 'user'
                      ? 'bg-blue-600 text-white rounded-br-md'
                      : 'bg-gray-100 text-gray-800 rounded-bl-md'
                  }`}
                >
                  {msg.content}
                </div>
              </div>
            ))}

            {isLoading && (
              <div className="flex justify-start">
                <div className="bg-gray-100 px-3 py-2 rounded-2xl rounded-bl-md">
                  <Loader2 size={16} className="animate-spin text-gray-400" />
                </div>
              </div>
            )}

            <div ref={messagesEndRef} />
          </div>

          {/* Error */}
          {error && (
            <div className="px-4 py-2 bg-red-50 text-red-700 text-xs border-t">
              {error}
            </div>
          )}

          {/* Input + Actions */}
          <div className="border-t px-4 py-3 flex items-center gap-2">
            <input
              ref={inputRef}
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="Type your feedback..."
              disabled={isLoading || isSaving || saved}
              className="flex-1 border rounded-full px-4 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 disabled:opacity-50"
            />
            <button
              onClick={sendMessage}
              disabled={!input.trim() || isLoading || saved}
              className="p-2 rounded-full bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
              title="Send"
            >
              <Send size={16} />
            </button>
            <button
              onClick={saveFeedback}
              disabled={messages.length === 0 || isSaving || saved}
              className={`p-2 rounded-full transition-colors ${
                saved
                  ? 'bg-green-600 text-white'
                  : 'bg-gray-200 text-gray-700 hover:bg-gray-300 disabled:opacity-50 disabled:cursor-not-allowed'
              }`}
              title={saved ? 'Saved!' : 'Save feedback'}
            >
              {isSaving ? (
                <Loader2 size={16} className="animate-spin" />
              ) : (
                <Save size={16} />
              )}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
