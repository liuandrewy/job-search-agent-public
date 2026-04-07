// Shared constants, types, and helpers for the analytics page

// Source color map - consistent across all charts and chips
export const SOURCE_COLORS: Record<string, { bg: string; text: string; hex: string; light: string }> = {
  greenhouse_api: { bg: 'bg-green-500', text: 'text-green-700', hex: '#22c55e', light: 'bg-green-100' },
  google_pse:     { bg: 'bg-blue-500',  text: 'text-blue-700',  hex: '#3b82f6', light: 'bg-blue-100' },
  lever_api:      { bg: 'bg-purple-500', text: 'text-purple-700', hex: '#a855f7', light: 'bg-purple-100' },
  ashby_api:      { bg: 'bg-orange-500', text: 'text-orange-700', hex: '#f97316', light: 'bg-orange-100' },
  builtin:        { bg: 'bg-teal-500',  text: 'text-teal-700',  hex: '#14b8a6', light: 'bg-teal-100' },
  wellfound:      { bg: 'bg-pink-500',  text: 'text-pink-700',  hex: '#ec4899', light: 'bg-pink-100' },
  indeed:         { bg: 'bg-indigo-500', text: 'text-indigo-700', hex: '#6366f1', light: 'bg-indigo-100' },
  workday_api:    { bg: 'bg-amber-500', text: 'text-amber-700', hex: '#f59e0b', light: 'bg-amber-100' },
  yc_discovered:  { bg: 'bg-rose-500',  text: 'text-rose-700',  hex: '#f43f5e', light: 'bg-rose-100' },
  smartrecruiters_api: { bg: 'bg-cyan-500', text: 'text-cyan-700', hex: '#06b6d4', light: 'bg-cyan-100' },
  chiefofstaff_network: { bg: 'bg-lime-500', text: 'text-lime-700', hex: '#84cc16', light: 'bg-lime-100' },
  discovery_sprint: { bg: 'bg-violet-500', text: 'text-violet-700', hex: '#8b5cf6', light: 'bg-violet-100' },
}

// Friendly display names
export const SOURCE_LABELS: Record<string, string> = {
  greenhouse_api: 'Greenhouse',
  google_pse:     'Google PSE',
  lever_api:      'Lever',
  ashby_api:      'Ashby',
  builtin:        'BuiltIn',
  wellfound:      'Wellfound',
  indeed:         'Indeed',
  workday_api:    'Workday',
  yc_discovered:  'YC Discovery',
  smartrecruiters_api: 'SmartRecruiters',
  chiefofstaff_network: 'ChiefOfStaff',
  discovery_sprint: 'Discovery Sprint',
}

// Types for API responses

export interface SourcePerformance {
  name: string
  total_raw: number
  total_new: number
  total_errors: number
  last_success: string | null
}

export interface SourcesResponse {
  period_days: number
  sources: SourcePerformance[]
}

export interface TimeseriesPoint {
  date: string
  total: number
  [source: string]: string | number
}

export interface TimeseriesResponse {
  period_days: number
  series: TimeseriesPoint[]
}

export interface FunnelData {
  total_raw: number
  after_dedup: number
  passed_location: number
  passed_title_exclusion: number
  passed_title_inclusion: number
  primary_roles: number
}

export interface FunnelResponse {
  period_days: number
  funnel: FunnelData
}

// Company discovery types

export interface CompanyStats {
  period_days: number
  total_tracked: number
  total_active: number
  new_in_period: number
  by_provider: Record<string, number>
  discovery_by_source: Record<string, number>
  recent_companies: RecentCompany[]
}

export interface RecentCompany {
  name: string
  ats_provider: string
  ats_token: string
  created_at: string
  is_active: boolean
}

// Source health types
export interface SourceHealth {
  source: string
  status: 'active' | 'stale' | 'error' | 'inactive' | 'no_data'
  total_jobs: number
  jobs_in_period: number
  last_job_seen: string | null
  recent_errors: number
  last_error: { message: string; error_type: string; created_at: string } | null
  source_stats_available: boolean
  raw_found_in_period: number
  new_to_db_in_period: number
}

export interface RecentRun {
  status: string
  started_at: string
  completed_at: string | null
  error_message: string | null
}

export interface HealthResponse {
  period_days: number
  health: SourceHealth[]
  has_source_stats: boolean
  recent_runs: RecentRun[]
}

export interface LocationData {
  location: string
  total: number
  [source: string]: string | number
}

export interface LocationsResponse {
  period_days: number
  locations: LocationData[]
}

// Application source types (CRM)
export interface ApplicationJob {
  id: string
  title: string
  company: string
  url: string | null
  score: number | null
}

export interface ApplicationSourceEntry {
  source: string
  count: number
  jobs: ApplicationJob[]
}

export interface ApplicationSourcesResponse {
  total_applied: number
  by_source: ApplicationSourceEntry[]
}

// Heatmap types (Role Category x Industry)
export interface HeatmapCell {
  role_category: string
  industry: string
  count: number
}

export interface HeatmapResponse {
  cells: HeatmapCell[]
  role_categories: string[]
  industries: string[]
  total: number
}

// Token usage types (discovery sprint cost tracking)
export interface TokenUsagePhase {
  web_searches: number
  web_fetches: number
  bash_commands: number
  db_operations: number
}

export interface SprintTokenUsage {
  sprint_id: string
  prompt_variant: string
  date: string
  stats: {
    companies_added: number
    jobs_inserted: number
    candidates_added: number
    searches_run: number
  }
  token_usage: Record<string, TokenUsagePhase>
  estimated_total_tokens: number
}

export interface TokenUsageResponse {
  sprints: SprintTokenUsage[]
  available: boolean
}

// Token estimation multipliers
export const TOKEN_MULTIPLIERS = {
  web_searches: 1500,
  web_fetches: 3000,
  bash_commands: 800,
  db_operations: 500,
} as const

export const VARIANT_LABELS: Record<string, string> = {
  'discovery_sprint.md': 'Combined',
  'discovery_sprint_austin.md': 'Austin',
  'discovery_sprint_sfny.md': 'SF/NY',
  'discovery_sprint_ai_pm.md': 'AI PM',
}

export const VARIANT_COLORS: Record<string, string> = {
  'discovery_sprint.md': '#6366f1',
  'discovery_sprint_austin.md': '#22c55e',
  'discovery_sprint_sfny.md': '#3b82f6',
  'discovery_sprint_ai_pm.md': '#f97316',
}

export const PHASE_LABELS: Record<string, string> = {
  setup: 'Setup',
  round_1: 'R1: Job Boards',
  round_2: 'R2: Regional',
  round_3: 'R3: VC Mining',
  round_4: 'R4: Newsletters',
  round_5: 'R5: Watchlist',
  round_6: 'R6: Reprobes',
}

export function estimatePhaseTokens(phase: TokenUsagePhase): number {
  return (
    phase.web_searches * TOKEN_MULTIPLIERS.web_searches +
    phase.web_fetches * TOKEN_MULTIPLIERS.web_fetches +
    phase.bash_commands * TOKEN_MULTIPLIERS.bash_commands +
    phase.db_operations * TOKEN_MULTIPLIERS.db_operations
  )
}

export const STATUS_CONFIG: Record<string, { label: string; bg: string; text: string }> = {
  active:  { label: 'Active',  bg: 'bg-green-100', text: 'text-green-700' },
  stale:   { label: 'Stale',   bg: 'bg-yellow-100', text: 'text-yellow-700' },
  error:   { label: 'Error',   bg: 'bg-red-100', text: 'text-red-700' },
  inactive:{ label: 'Inactive',bg: 'bg-gray-100', text: 'text-gray-500' },
  no_data: { label: 'No Data', bg: 'bg-gray-100', text: 'text-gray-400' },
}

// Provider display constants (companies table stores 'greenhouse' not 'greenhouse_api')
export const PROVIDER_LABELS: Record<string, string> = {
  greenhouse: 'Greenhouse',
  lever: 'Lever',
  ashby: 'Ashby',
  workday: 'Workday',
}

export const PROVIDER_COLORS: Record<string, string> = {
  greenhouse: 'bg-green-100 text-green-700',
  lever: 'bg-purple-100 text-purple-700',
  ashby: 'bg-orange-100 text-orange-700',
  workday: 'bg-amber-100 text-amber-700',
}

// LLM Insights types

export type InsightSectionKey =
  | 'application_sources'
  | 'source_health'
  | 'source_performance'
  | 'filter_funnel'
  | 'jobs_over_time'
  | 'heatmap'
  | 'locations'
  | 'token_usage'

export interface InsightsSummaryPayload {
  sections: Record<InsightSectionKey, string>
}

export interface InsightsResponse {
  insights: Partial<Record<InsightSectionKey, string>>
}

// Helpers

export function getSourceColor(source: string): string {
  return SOURCE_COLORS[source]?.hex || '#9ca3af'
}

export function getSourceLabel(source: string): string {
  return SOURCE_LABELS[source] || source
}

export function getSourceBgClass(source: string): string {
  return SOURCE_COLORS[source]?.bg || 'bg-gray-400'
}

export function getSourceLightBgClass(source: string): string {
  return SOURCE_COLORS[source]?.light || 'bg-gray-100'
}

export function getSourceTextClass(source: string): string {
  return SOURCE_COLORS[source]?.text || 'text-gray-700'
}

export function formatNumber(n: number): string {
  if (n >= 1000) return `${(n / 1000).toFixed(1)}k`
  return n.toLocaleString()
}
