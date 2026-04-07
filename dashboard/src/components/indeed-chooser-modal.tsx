'use client'

import { useEffect, useState } from 'react'
import { X, Search, FileText, Loader2 } from 'lucide-react'

interface Props {
  isOpen: boolean
  onClose: () => void
  onChooseScrape: () => void
  onChooseEnrich: () => void
}

export function IndeedChooserModal({ isOpen, onClose, onChooseScrape, onChooseEnrich }: Props) {
  const [enrichCount, setEnrichCount] = useState<number | null>(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    if (!isOpen) return
    setLoading(true)
    fetch('/api/indeed/enrich-candidates')
      .then(res => res.json())
      .then(data => {
        setEnrichCount(data.total ?? data.candidates?.length ?? 0)
        setLoading(false)
      })
      .catch(() => {
        setEnrichCount(0)
        setLoading(false)
      })
  }, [isOpen])

  useEffect(() => {
    if (!isOpen) return
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', handleKeyDown)
    return () => document.removeEventListener('keydown', handleKeyDown)
  }, [isOpen, onClose])

  if (!isOpen) return null

  const enrichDisabled = !loading && enrichCount === 0

  return (
    <div
      className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4"
      onClick={onClose}
    >
      <div
        className="bg-white rounded-lg shadow-xl max-w-sm w-full"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-4 border-b">
          <h2 className="text-lg font-semibold">Indeed</h2>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600">
            <X size={20} />
          </button>
        </div>

        {/* Body */}
        <div className="px-5 py-4 space-y-3">
          {/* Scrape card */}
          <button
            onClick={() => { onClose(); onChooseScrape() }}
            className="w-full flex items-start gap-4 p-4 rounded-lg border border-gray-200 hover:border-blue-300 hover:bg-blue-50/50 transition-colors text-left"
          >
            <div className="w-10 h-10 rounded-lg bg-blue-100 flex items-center justify-center flex-shrink-0">
              <Search size={20} className="text-blue-600" />
            </div>
            <div>
              <div className="font-medium text-gray-900">Scrape New Jobs</div>
              <div className="text-sm text-gray-500 mt-0.5">
                Search Indeed for Strategy &amp; Ops roles and import new listings.
              </div>
            </div>
          </button>

          {/* Enrich card */}
          <button
            onClick={() => { onClose(); onChooseEnrich() }}
            disabled={enrichDisabled}
            className={`w-full flex items-start gap-4 p-4 rounded-lg border transition-colors text-left ${
              enrichDisabled
                ? 'border-gray-100 bg-gray-50 cursor-not-allowed opacity-60'
                : 'border-gray-200 hover:border-green-300 hover:bg-green-50/50'
            }`}
          >
            <div className={`w-10 h-10 rounded-lg flex items-center justify-center flex-shrink-0 ${
              enrichDisabled ? 'bg-gray-100' : 'bg-green-100'
            }`}>
              <FileText size={20} className={enrichDisabled ? 'text-gray-400' : 'text-green-600'} />
            </div>
            <div className="flex-1">
              <div className="flex items-center gap-2">
                <span className={`font-medium ${enrichDisabled ? 'text-gray-400' : 'text-gray-900'}`}>
                  Enrich Descriptions
                </span>
                {loading ? (
                  <Loader2 size={14} className="animate-spin text-gray-400" />
                ) : enrichCount !== null && enrichCount > 0 ? (
                  <span className="px-1.5 py-0.5 text-xs font-medium rounded-full bg-green-100 text-green-700">
                    {enrichCount}
                  </span>
                ) : null}
              </div>
              <div className={`text-sm mt-0.5 ${enrichDisabled ? 'text-gray-400' : 'text-gray-500'}`}>
                {enrichDisabled
                  ? 'No jobs need enrichment right now.'
                  : 'Fetch full descriptions for existing Indeed jobs via browser console.'}
              </div>
            </div>
          </button>
        </div>
      </div>
    </div>
  )
}
