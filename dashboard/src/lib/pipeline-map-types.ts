// Types for the Pipeline Map page

export interface SourceNodeData {
  name: string
  label: string
  status: 'active' | 'stale' | 'error' | 'inactive' | 'no_data'
  raw_found: number
  new_to_db: number
  companies_queried: number
  errors: number
  last_success: string | null
}

export interface ProcessingStage {
  name: string
  label: string
  input: number
  output: number
  pass_rate: number // 0-100
  detail?: string
}

export interface StorageTarget {
  name: string
  label: string
  row_count: number
  scored_count?: number
}

export interface RunSummary {
  id: string
  status: string
  started_at: string
  completed_at: string | null
  duration_seconds: number | null
  jobs_discovered: number
  jobs_new: number
  error_message: string | null
}

export interface PipelineMapData {
  sources: SourceNodeData[]
  processing: ProcessingStage[]
  storage: StorageTarget[]
  recent_runs: RunSummary[]
  summary: {
    last_run_at: string | null
    last_run_duration: number | null
    last_run_status: string | null
    runs_completed: number
    runs_failed: number
    total_sources_active: number
    total_jobs_discovered: number
    total_jobs_in_db: number
  }
}
