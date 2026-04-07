'use client'

import { useState, useEffect, useCallback } from 'react'
import { Plus, Compass, MapPin, Globe, Play, DollarSign, Sparkles, Eraser, Bot, Mountain, ScanSearch, Monitor } from 'lucide-react'
import { toast } from '@/components/toast'
import { startEnrich, useEnrichRunning } from '@/components/enrich-progress-bar'

function notifyJobsUpdated() {
  window.dispatchEvent(new CustomEvent('jobs-updated'))
}

interface SubMenuItem {
  label: string
  className: string
  onClick: () => void
}

interface FabAction {
  label: string
  icon: typeof Compass
  color: string
  tooltip: string
  onClick: () => void
  loading?: boolean
  promptFile?: string    // if set, shows CLI sub-menu (Opus/Sonnet/Gemini)
  customSubMenu?: SubMenuItem[]  // custom sub-menu items
}

export function GlobalFab() {
  const [open, setOpen] = useState(false)
  const [subMenu, setSubMenu] = useState<string | null>(null)

  // API action loading states
  const enrichLoading = useEnrichRunning()
  const [cleanupLoading, setCleanupLoading] = useState(false)

  // ESC to close
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') { setOpen(false); setSubMenu(null) }
    }
    if (open) {
      document.addEventListener('keydown', onKey)
      return () => document.removeEventListener('keydown', onKey)
    }
  }, [open])

  // Reset sub-menu when FAB closes
  useEffect(() => {
    if (!open) setSubMenu(null)
  }, [open])

  // Clipboard helpers
  const copyCmdFor = useCallback((promptFile: string, cli: 'haiku' | 'sonnet' | 'gemini', label: string) => {
    const base = `cd "<your-project-path>"`
    const instruction = `"Read prompts/${promptFile} and execute every instruction in it."`
    const cliLabels = { haiku: 'Claude Haiku', sonnet: 'Claude Sonnet', gemini: 'Gemini' }
    const cmd = cli === 'gemini'
      ? `${base}; gemini ${instruction}`
      : `${base}; claude --model ${cli} ${instruction}`
    navigator.clipboard.writeText(cmd)
    toast(`${label} (${cliLabels[cli]}) copied — paste into terminal`)
    setOpen(false)
    setSubMenu(null)
  }, [])

  // Run Pipeline (Local — single run with all sources + enrichment)
  const copyLocalPipeline = useCallback(() => {
    const cmd = `cd "<your-project-path>"; py -m src.main`
    navigator.clipboard.writeText(cmd)
    toast('Pipeline command copied — paste into PowerShell')
    setOpen(false)
    setSubMenu(null)
  }, [])

  // Enrich Jobs — uses the footer progress bar
  const enrichJobs = useCallback(() => {
    setOpen(false)
    startEnrich()
  }, [])

  // Cleanup Jobs
  const cleanupJobs = useCallback(async () => {
    setOpen(false)
    setCleanupLoading(true)
    toast('Cleaning up jobs...', { type: 'info' })

    try {
      const res = await fetch('/api/jobs/cleanup', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({}),
      })
      const data = await res.json()

      if (res.ok) {
        toast(data.message)
        if (data.total > 0) notifyJobsUpdated()
      } else {
        toast(`Error: ${data.error}`, { type: 'error' })
      }
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : 'Unknown error'
      toast(`Error: ${msg}`, { type: 'error' })
    } finally {
      setCleanupLoading(false)
    }
  }, [])

  // Triage & Grade CLI copy helpers
  const copyTriageGradeCmd = useCallback((mode: 'full' | 'triage' | 'grade') => {
    const base = `cd "<your-project-path>"`
    const flags = mode === 'triage' ? '--triage-only' : mode === 'grade' ? '--grade-only' : ''
    const cmd = `${base}; py scripts/triage_and_grade.py ${flags}`.trim()
    navigator.clipboard.writeText(cmd)
    const labels = { full: 'Full pipeline', triage: 'Triage only', grade: 'Grade + Judge only' }
    toast(`${labels[mode]} copied — paste into terminal`)
    setOpen(false)
    setSubMenu(null)
  }, [])

  // Browser scrape CLI copy helpers (BuiltIn + Wellfound)
  const copyBrowserScrapeCmd = useCallback((mode: 'both' | 'builtin' | 'wellfound') => {
    const base = `cd "<your-project-path>"`
    const flag = mode === 'builtin' ? ' --builtin-only' : mode === 'wellfound' ? ' --wellfound-only' : ''
    const cmd = `${base}; py scripts/browser_scrape.py${flag}`
    navigator.clipboard.writeText(cmd)
    const labels = { both: 'Both', builtin: 'BuiltIn', wellfound: 'Wellfound' }
    toast(`${labels[mode]} scrape copied — paste into terminal`)
    setOpen(false)
    setSubMenu(null)
  }, [])

  // Company discovery CLI copy helpers
  const copyDiscoveryCmd = useCallback((source: 'wellfound' | 'indeed' | 'wellfound indeed', mode: 'dry-run' | 'save') => {
    const base = `cd "<your-project-path>"`
    const flags = mode === 'save' ? '--save' : '--dry-run'
    const cmd = `${base}; python -X utf8 scripts/discover_companies_multi.py --sources ${source} ${flags}`
    navigator.clipboard.writeText(cmd)
    const label = source === 'wellfound indeed' ? 'Both' : source.charAt(0).toUpperCase() + source.slice(1)
    toast(`${label} discovery (${mode}) copied — paste into terminal`)
    setOpen(false)
    setSubMenu(null)
  }, [])

  const addJobsGroup: FabAction[] = [
    {
      label: 'Sprint: Austin',
      icon: Compass,
      color: 'bg-pink-100 text-pink-600',
      tooltip: 'Discovery sprint focused on Austin / Remote roles',
      promptFile: 'discovery_sprint_austin.md',
      onClick: () => setSubMenu(subMenu === 'Sprint: Austin' ? null : 'Sprint: Austin'),
    },
    {
      label: 'Sprint: SF/NY',
      icon: MapPin,
      color: 'bg-violet-100 text-violet-600',
      tooltip: 'Discovery sprint focused on San Francisco / NYC roles',
      promptFile: 'discovery_sprint_sfny.md',
      onClick: () => setSubMenu(subMenu === 'Sprint: SF/NY' ? null : 'Sprint: SF/NY'),
    },
    {
      label: 'Sprint: Seattle',
      icon: Mountain,
      color: 'bg-teal-100 text-teal-600',
      tooltip: 'Discovery sprint focused on Seattle metro roles',
      promptFile: 'discovery_sprint_seattle.md',
      onClick: () => setSubMenu(subMenu === 'Sprint: Seattle' ? null : 'Sprint: Seattle'),
    },
    {
      label: 'Sprint: AI PM',
      icon: Bot,
      color: 'bg-cyan-100 text-cyan-600',
      tooltip: 'Discovery sprint for AI Agent PM roles (all locations)',
      promptFile: 'discovery_sprint_ai_pm.md',
      onClick: () => setSubMenu(subMenu === 'Sprint: AI PM' ? null : 'Sprint: AI PM'),
    },
    {
      label: 'Discover Companies',
      icon: Globe,
      color: 'bg-emerald-100 text-emerald-600',
      tooltip: 'Scrape Wellfound + Indeed via CDP, find new companies, probe ATS slugs',
      onClick: () => setSubMenu(subMenu === 'Discover Companies' ? null : 'Discover Companies'),
      customSubMenu: [
        {
          label: 'Dry Run',
          className: 'border-gray-300 bg-white text-gray-700 hover:bg-gray-100',
          onClick: () => copyDiscoveryCmd('wellfound indeed', 'dry-run'),
        },
        {
          label: 'Save to DB',
          className: 'border-emerald-300 bg-emerald-50 text-emerald-700 hover:bg-emerald-100',
          onClick: () => copyDiscoveryCmd('wellfound indeed', 'save'),
        },
      ],
    },
    {
      label: 'Browser Scrape',
      icon: Monitor,
      color: 'bg-orange-100 text-orange-600',
      tooltip: 'BuiltIn + Wellfound (slow, browser-based — run separately)',
      onClick: () => setSubMenu(subMenu === 'Browser Scrape' ? null : 'Browser Scrape'),
      customSubMenu: [
        {
          label: 'Both',
          className: 'border-orange-300 bg-orange-50 text-orange-700 hover:bg-orange-100',
          onClick: () => copyBrowserScrapeCmd('both'),
        },
        {
          label: 'BuiltIn',
          className: 'border-gray-300 bg-white text-gray-700 hover:bg-gray-100',
          onClick: () => copyBrowserScrapeCmd('builtin'),
        },
        {
          label: 'Wellfound',
          className: 'border-gray-300 bg-white text-gray-700 hover:bg-gray-100',
          onClick: () => copyBrowserScrapeCmd('wellfound'),
        },
      ],
    },
    {
      label: 'Run Pipeline',
      icon: Play,
      color: 'bg-blue-100 text-blue-600',
      tooltip: 'Run the full scraping pipeline (API sources only)',
      onClick: () => setSubMenu(subMenu === 'Run Pipeline' ? null : 'Run Pipeline'),
      customSubMenu: [
        {
          label: 'Local',
          className: 'border-blue-300 bg-blue-50 text-blue-700 hover:bg-blue-100',
          onClick: copyLocalPipeline,
        },
      ],
    },
  ]

  const improveDataGroup: FabAction[] = [
    {
      label: 'Triage & Grade',
      icon: ScanSearch,
      color: 'bg-indigo-100 text-indigo-600',
      tooltip: 'Triage untriaged jobs, then run DeepSeek grader + Kimi judge on passes',
      onClick: () => setSubMenu(subMenu === 'Triage & Grade' ? null : 'Triage & Grade'),
      customSubMenu: [
        {
          label: 'Full',
          className: 'border-indigo-300 bg-indigo-50 text-indigo-700 hover:bg-indigo-100',
          onClick: () => copyTriageGradeCmd('full'),
        },
        {
          label: 'Triage',
          className: 'border-gray-300 bg-white text-gray-700 hover:bg-gray-100',
          onClick: () => copyTriageGradeCmd('triage'),
        },
        {
          label: 'Grade',
          className: 'border-gray-300 bg-white text-gray-700 hover:bg-gray-100',
          onClick: () => copyTriageGradeCmd('grade'),
        },
      ],
    },
    {
      label: 'Salary & Location',
      icon: DollarSign,
      color: 'bg-amber-100 text-amber-600',
      tooltip: 'Standardize salaries and normalize locations via Claude',
      promptFile: 'salary_and_locations.md',
      onClick: () => setSubMenu(subMenu === 'Salary & Location' ? null : 'Salary & Location'),
    },
    {
      label: 'Enrich',
      icon: Sparkles,
      color: 'bg-purple-100 text-purple-600',
      tooltip: 'Pull full descriptions for pending jobs',
      onClick: () => setSubMenu(subMenu === 'Enrich' ? null : 'Enrich'),
      loading: enrichLoading,
      customSubMenu: [
        {
          label: 'API',
          className: 'border-purple-300 bg-purple-50 text-purple-700 hover:bg-purple-100',
          onClick: enrichJobs,
        },
        {
          label: 'Browser (Sonnet)',
          className: 'border-gray-300 bg-white text-gray-700 hover:bg-gray-100',
          onClick: () => copyCmdFor('enrich_browser.md', 'sonnet', 'Browser Enrich'),
        },
      ],
    },
    {
      label: 'Cleanup',
      icon: Eraser,
      color: 'bg-red-100 text-red-600',
      tooltip: 'Auto-hide low-scored and stale jobs',
      onClick: cleanupJobs,
      loading: cleanupLoading,
    },
  ]

  function renderGroup(label: string, actions: FabAction[]) {
    return (
      <div>
        <div className="px-3 py-1.5 text-[11px] font-semibold text-gray-400 uppercase tracking-wider">
          {label}
        </div>
        {actions.map(action => {
          const Icon = action.icon
          const hasSubMenu = action.promptFile || action.customSubMenu
          const isSubMenuOpen = hasSubMenu && subMenu === action.label
          return (
            <div key={action.label}>
              <button
                onClick={action.onClick}
                disabled={action.loading}
                title={action.tooltip}
                className={`w-full flex items-center gap-3 px-3 py-2.5 hover:bg-gray-50 disabled:opacity-50 disabled:cursor-not-allowed text-left ${isSubMenuOpen ? 'bg-gray-50' : ''}`}
              >
                <div className={`w-8 h-8 rounded-full flex items-center justify-center flex-shrink-0 ${action.color}`}>
                  <Icon className="w-4 h-4" />
                </div>
                <span className="text-sm text-gray-700 font-medium">
                  {action.loading ? `${action.label}...` : action.label}
                </span>
              </button>
              {isSubMenuOpen && (
                <div className="px-3 pb-2 flex gap-1.5">
                  {action.promptFile ? (
                    <>
                      <button
                        onClick={() => copyCmdFor(action.promptFile!, 'haiku', action.label)}
                        className="flex-1 px-2.5 py-1.5 text-xs font-medium rounded-md border border-green-300 bg-green-50 text-green-700 hover:bg-green-100 transition-colors"
                      >
                        Haiku
                      </button>
                      <button
                        onClick={() => copyCmdFor(action.promptFile!, 'sonnet', action.label)}
                        className="flex-1 px-2.5 py-1.5 text-xs font-medium rounded-md border border-gray-300 bg-white text-gray-700 hover:bg-gray-100 transition-colors"
                      >
                        Sonnet
                      </button>
                      <button
                        onClick={() => copyCmdFor(action.promptFile!, 'gemini', action.label)}
                        className="flex-1 px-2.5 py-1.5 text-xs font-medium rounded-md border border-gray-300 bg-white text-gray-700 hover:bg-gray-100 transition-colors"
                      >
                        Gemini
                      </button>
                    </>
                  ) : action.customSubMenu?.map(item => (
                    <button
                      key={item.label}
                      onClick={item.onClick}
                      className={`flex-1 px-2.5 py-1.5 text-xs font-medium rounded-md border transition-colors ${item.className}`}
                    >
                      {item.label}
                    </button>
                  ))}
                </div>
              )}
            </div>
          )
        })}
      </div>
    )
  }

  return (
    <>
      {/* Backdrop */}
      {open && (
        <div
          className="fixed inset-0 z-30"
          onClick={() => setOpen(false)}
        />
      )}

      {/* Speed-dial menu */}
      {open && (
        <div className="hidden md:block fixed bottom-20 right-6 z-40 w-56 bg-white rounded-xl shadow-xl border border-gray-200 py-2 overflow-hidden">
          {renderGroup('Add Jobs', addJobsGroup)}
          <div className="border-t border-gray-100 my-1" />
          {renderGroup('Improve Data', improveDataGroup)}
        </div>
      )}

      {/* FAB button */}
      <button
        onClick={() => setOpen(o => !o)}
        className="hidden md:flex fixed bottom-6 right-6 z-40 w-14 h-14 bg-blue-600 hover:bg-blue-700 text-white rounded-full shadow-lg items-center justify-center transition-transform"
        title="Actions"
      >
        <Plus className={`w-6 h-6 transition-transform duration-200 ${open ? 'rotate-45' : ''}`} />
      </button>

    </>
  )
}
