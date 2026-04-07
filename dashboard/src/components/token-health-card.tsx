'use client'

import { useState, useEffect } from 'react'
import { AlertTriangle, Skull, TrendingDown, RefreshCw, XCircle, Wrench, Check } from 'lucide-react'

interface TokenHealthDetail {
  company_id?: string
  company_name?: string
  provider?: string
  token: string
  issue: 'token_mismatch' | 'token_dead' | 'zero_result_streak'
  message: string
  streak?: number
  source: 'audit' | 'pipeline'
}

interface TokenHealthSummary {
  mismatched: number
  dead: number
  zero_result_streaks: number
  details: TokenHealthDetail[]
}

export function TokenHealthCard() {
  const [health, setHealth] = useState<TokenHealthSummary | null>(null)
  const [loading, setLoading] = useState(true)
  const [auditing, setAuditing] = useState(false)
  const [expanded, setExpanded] = useState(false)
  const [copiedToken, setCopiedToken] = useState<string | null>(null)

  useEffect(() => {
    fetchHealth()
  }, [])

  async function fetchHealth() {
    try {
      const resp = await fetch('/api/token-health')
      if (resp.ok) {
        setHealth(await resp.json())
      }
    } catch (e) {
      console.error('Failed to fetch token health:', e)
    } finally {
      setLoading(false)
    }
  }

  async function runAudit() {
    setAuditing(true)
    try {
      const resp = await fetch('/api/token-health/audit', { method: 'POST' })
      if (resp.ok) {
        // Refresh health data after audit
        await fetchHealth()
      }
    } catch (e) {
      console.error('Audit failed:', e)
    } finally {
      setAuditing(false)
    }
  }

  async function deactivateCompany(companyId: string) {
    try {
      const resp = await fetch('/api/token-health/deactivate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ company_id: companyId }),
      })
      if (resp.ok) {
        await fetchHealth()
      }
    } catch (e) {
      console.error('Deactivate failed:', e)
    }
  }

  function buildFixAllPrompt(details: TokenHealthDetail[]): string {
    const fixable = details.filter(d => d.company_id)
    if (fixable.length === 0) return ''

    const companyLines = fixable.map((d, i) => {
      const issue = d.issue === 'token_dead'
        ? 'Dead (404)'
        : d.issue === 'token_mismatch'
        ? `Mismatch — ${d.message}`
        : `Zero-result streak (${d.streak} runs)`

      return `${i + 1}. **${d.company_name}** — provider: ${d.provider || 'greenhouse'}, token: \`${d.token}\`, id: \`${d.company_id}\`
   Issue: ${issue}`
    }).join('\n')

    return `Fix ${fixable.length} bad ATS token${fixable.length > 1 ? 's' : ''} in the job search pipeline database.

## Companies to fix

${companyLines}

## Process for each company

For each company above, do the following in sequence:

1. **Web search** for "{company name} careers" or "{company name} greenhouse jobs" to find their actual job board URL
2. **Extract the token** from the URL. Greenhouse pattern: \`boards.greenhouse.io/{token}\` or \`job-boards.greenhouse.io/{token}\`
3. **Verify the candidate token** by calling: \`GET https://boards-api.greenhouse.io/v1/boards/{candidate_token}\`
   - Confirm HTTP 200 and the board \`name\` field matches the company
   - Confirm it has active job listings (fetch \`/v1/boards/{token}/jobs\` and check count > 0)
4. **If not on Greenhouse**, check Lever (\`api.lever.co/v0/postings/{token}\`), Ashby (\`jobs.ashbyhq.com/{token}\`), or Workday
5. **Update the database** using the Supabase client:
   - If same provider with correct token found: \`UPDATE companies SET ats_token = '{correct_token}', zero_result_streak = 0 WHERE id = '{company_id}'\`
   - If different provider: \`UPDATE companies SET ats_token = '{correct_token}', ats_provider = '{new_provider}', zero_result_streak = 0 WHERE id = '{company_id}'\`
   - If the company shut down or has no public job board: \`UPDATE companies SET is_active = false WHERE id = '{company_id}'\`
6. **Log what you did** for each company (token changed, provider changed, or deactivated)

After fixing all companies, print a summary table of what changed.`
  }

  async function copyFixAllPrompt() {
    if (!health) return
    const prompt = buildFixAllPrompt(health.details)
    await navigator.clipboard.writeText(prompt)
    setCopiedToken('__all__')
    setTimeout(() => setCopiedToken(null), 2000)
  }

  if (loading) {
    return (
      <div className="bg-white rounded-lg shadow p-6 mb-6 animate-pulse">
        <div className="h-6 bg-gray-200 rounded w-32 mb-4"></div>
        <div className="h-4 bg-gray-200 rounded w-64"></div>
      </div>
    )
  }

  if (!health) return null

  const totalIssues = health.mismatched + health.dead + health.zero_result_streaks
  const borderColor = totalIssues > 0 ? 'border-amber-200' : 'border-green-200'
  const bgColor = totalIssues > 0 ? 'bg-amber-50' : 'bg-green-50'

  return (
    <div className={`rounded-lg shadow border ${borderColor} ${bgColor} mb-6`}>
      <div className="p-4">
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-lg font-semibold text-gray-900">Token Health</h2>
          <div className="flex items-center gap-2">
            {totalIssues > 0 && (
              <button
                onClick={copyFixAllPrompt}
                className="flex items-center gap-1.5 px-3 py-1.5 text-sm bg-blue-600 text-white border border-blue-700 rounded-md hover:bg-blue-700"
              >
                {copiedToken === '__all__' ? <Check size={14} /> : <Wrench size={14} />}
                {copiedToken === '__all__' ? 'Copied!' : 'Fix All'}
              </button>
            )}
            <button
              onClick={runAudit}
              disabled={auditing}
              className="flex items-center gap-1.5 px-3 py-1.5 text-sm bg-white border border-gray-300 rounded-md hover:bg-gray-50 disabled:opacity-50"
            >
              <RefreshCw size={14} className={auditing ? 'animate-spin' : ''} />
              {auditing ? 'Auditing...' : 'Run Audit'}
            </button>
          </div>
        </div>

        <div className="flex flex-wrap gap-6 text-sm">
          <div className="flex items-center gap-1.5">
            <AlertTriangle size={14} className="text-amber-600" />
            <span className="text-gray-700">
              <span className="font-semibold">{health.mismatched}</span> mismatched
            </span>
          </div>
          <div className="flex items-center gap-1.5">
            <Skull size={14} className="text-red-600" />
            <span className="text-gray-700">
              <span className="font-semibold">{health.dead}</span> dead
            </span>
          </div>
          <div className="flex items-center gap-1.5">
            <TrendingDown size={14} className="text-orange-600" />
            <span className="text-gray-700">
              <span className="font-semibold">{health.zero_result_streaks}</span> zero-result streaks
            </span>
          </div>
        </div>

        {totalIssues > 0 && (
          <button
            onClick={() => setExpanded(!expanded)}
            className="mt-3 text-sm text-blue-600 hover:text-blue-800"
          >
            {expanded ? 'Hide details' : `Show ${totalIssues} flagged token${totalIssues > 1 ? 's' : ''}`}
          </button>
        )}
      </div>

      {expanded && health.details.length > 0 && (
        <div className="border-t border-gray-200">
          <table className="min-w-full divide-y divide-gray-200">
            <thead className="bg-white/50">
              <tr>
                <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 uppercase">Company</th>
                <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 uppercase">Token</th>
                <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 uppercase">Issue</th>
                <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 uppercase">Detail</th>
                <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 uppercase">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-200 bg-white/30">
              {health.details.map((d, i) => (
                <tr key={`${d.token}-${i}`}>
                  <td className="px-4 py-2 text-sm text-gray-900">
                    {d.company_name || '-'}
                  </td>
                  <td className="px-4 py-2 text-sm font-mono text-gray-700">
                    {d.token}
                  </td>
                  <td className="px-4 py-2">
                    <IssueChip issue={d.issue} />
                  </td>
                  <td className="px-4 py-2 text-sm text-gray-600 max-w-xs truncate">
                    {d.message}
                  </td>
                  <td className="px-4 py-2">
                    {d.company_id && (
                      <button
                        onClick={() => deactivateCompany(d.company_id!)}
                        className="flex items-center gap-1 text-xs text-red-600 hover:text-red-800"
                      >
                        <XCircle size={12} />
                        Deactivate
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

function IssueChip({ issue }: { issue: string }) {
  const config = {
    token_mismatch: { label: 'Mismatch', bg: 'bg-amber-100', text: 'text-amber-800' },
    token_dead: { label: 'Dead', bg: 'bg-red-100', text: 'text-red-800' },
    zero_result_streak: { label: 'Zero Results', bg: 'bg-orange-100', text: 'text-orange-800' },
  }[issue] || { label: issue, bg: 'bg-gray-100', text: 'text-gray-800' }

  return (
    <span className={`px-2 py-0.5 rounded text-xs font-medium ${config.bg} ${config.text}`}>
      {config.label}
    </span>
  )
}
