'use client'

import { Check, X } from 'lucide-react'

export function ScoreBadge({ score }: { score: number }) {
  const pass = score >= 6

  return (
    <span
      className={`inline-flex items-center justify-center gap-0.5 px-2 h-7 rounded-full text-xs font-bold ${
        pass ? 'bg-emerald-100 text-emerald-800' : 'bg-red-100 text-red-700'
      }`}
      title={`Score: ${score}/10`}
    >
      {pass ? <Check size={12} strokeWidth={3} /> : <X size={12} strokeWidth={3} />}
      {pass ? 'Pass' : 'Fail'}
    </span>
  )
}

function likelihoodColor(score: number) {
  if (score >= 7) return 'text-emerald-600 bg-emerald-50'
  if (score >= 5) return 'text-blue-600 bg-blue-50'
  if (score >= 3) return 'text-amber-600 bg-amber-50'
  return 'text-red-600 bg-red-50'
}

export function DualScoreBadge({ fit, likelihood, flaggedForRescore }: { fit: number; likelihood: number | null; flaggedForRescore?: boolean }) {
  const pass = fit >= 6

  return (
    <div className="flex items-center gap-1">
      <span
        className={`inline-flex items-center justify-center gap-0.5 px-2 h-7 rounded-full text-xs font-bold ${
          pass ? 'bg-emerald-100 text-emerald-800' : 'bg-red-100 text-red-700'
        } ${flaggedForRescore ? 'ring-2 ring-amber-400' : ''}`}
        title={`Score: ${fit}/10${flaggedForRescore ? ' (pending rescore)' : ''}`}
      >
        {pass ? <Check size={12} strokeWidth={3} /> : <X size={12} strokeWidth={3} />}
        {pass ? 'Pass' : 'Fail'}
      </span>
      {likelihood != null && (
        <span className={`inline-flex items-center justify-center w-6 h-6 rounded-full text-xs font-semibold ${likelihoodColor(likelihood)}`} title={`Likelihood: ${likelihood}/10`}>
          {likelihood}
        </span>
      )}
    </div>
  )
}
