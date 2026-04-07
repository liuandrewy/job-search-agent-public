export interface JdRequirement {
  id: number
  text: string
  type: 'responsibility' | 'experience' | 'skill' | 'education' | 'other'
  required: boolean
}

export interface RequirementGrade {
  requirement_id: number
  grade: 'strong_match' | 'match' | 'partial' | 'gap'
  evidence: string | null
  gap_detail: string | null
}

export interface RequirementMatch {
  id: string
  job_id: string
  model: string
  grades: RequirementGrade[]
  summary: string | null
  strong_match_count: number
  match_count: number
  partial_count: number
  gap_count: number
  industry_fit: 'strong' | 'moderate' | 'weak' | null
  industry_overlap: string[] | null
  company_domain: string[] | null
  scored_at: string
  prompt_version: string
}

export interface SkillGap {
  gap: string
  severity: 'blocker' | 'positionable' | 'irrelevant'
}

export interface StructuredReasoning {
  verdict: string
  why: string
  concerns: string
  preferences: string
  positioning: string
}

export interface Job {
  id: string
  company_id: string | null
  company_name: string
  title: string
  location: string | null
  location_normalized: string | null
  canonical_url: string
  description_snippet: string | null
  description_full: string | null
  source: string
  fit_category: 'high' | 'medium' | 'low' | 'exclude' | null
  external_id: string | null
  enriched_at: string | null
  enrichment_failure_reason: string | null
  is_hidden: boolean
  is_applied: boolean
  notes: string | null
  first_seen_at: string
  last_seen_at: string
  created_at: string
  updated_at: string
  posted_at: string | null
  department: string | null
  team: string | null
  employment_type: string | null
  is_remote: boolean
  // Role tier
  role_tier: 'primary' | null
  // Salary info
  salary_min: number | null
  salary_max: number | null
  salary_currency: string | null
  salary_text: string | null
  // CRM integration
  application_id: string | null
  application_stage?: string | null
  // Search expansion fields
  location_bucket: 'austin' | 'sf_ny' | 'seattle' | 'remote' | null
  search_track: 'strategy_ops' | 'pm_agent_builder' | null
  passes_title_filter: boolean | null
  has_jd: boolean | null
  flagged_for_rescore: boolean | null
  // Triage verdict (computed from resume_fit_score: >= 6 = PASS, < 6 = FAIL)
  triage_verdict: 'PASS' | 'FAIL' | null
  // Resume match fields
  resume_fit_score: number | null
  resume_fit_reasoning: string | null
  resume_skills_gap: SkillGap[] | string[] | null
  resume_scored_at: string | null
  // Resume match dimensions (1-10)
  resume_role_fit: number | null
  resume_seniority_fit: number | null
  resume_industry_fit: number | null
  resume_skills_fit: number | null
  // Resume preference dimensions (1-10)
  resume_energy_fit: number | null
  resume_autonomy_fit: number | null
  resume_sustainability_fit: number | null
  // Resume likelihood score (1-10, how likely to get the job)
  resume_likelihood_score: number | null
  // Resume match metadata
  resume_description_quality: 'full' | 'snippet' | 'none' | null
  resume_seniority_match: 'under' | 'match' | 'over' | null
  resume_salary_available: boolean | null
  resume_scored_by: string | null
  // JD requirement match
  jd_requirements: JdRequirement[] | null
  // Deduplication
  duplicate_of: string | null
  // Joined fields
  companies?: { name: string } | null
}

export interface JudgeReview {
  id: string
  job_id: string
  model: string
  verdict: 'strong_fit' | 'good_fit' | 'marginal' | 'poor_fit'
  confidence: 'high' | 'medium' | 'low'
  adjusted_coverage: number | null
  narrative_fit: string
  hiring_manager_reaction: string
  strongest_signal: string | null
  red_flag: string | null
  one_liner: string
  key_requirements: { text: string; importance: string }[]
  requirement_gaps: { text: string; severity: string; detail: string }[]
  industry_fit: 'strong' | 'moderate' | 'weak' | null
  industry_reasoning: string | null
  scored_at: string
}

export interface Company {
  id: string
  name: string
  ats_provider: string
  ats_token: string
  careers_url: string | null
  is_active: boolean
  created_at: string
  updated_at: string
}

export interface PipelineRun {
  id: string
  status: 'running' | 'completed' | 'failed'
  started_at: string
  completed_at: string | null
  jobs_discovered: number
  jobs_new: number
  jobs_scored: number
  error_message: string | null
  created_at: string
}

export interface PipelineError {
  id: string
  run_id: string
  source: string
  identifier: string | null
  error_type: string
  message: string
  stack_trace: string | null
  created_at: string
}

export interface FeedbackMessage {
  role: 'user' | 'assistant'
  content: string
}

export interface JobFeedback {
  id: string
  job_id: string
  messages: FeedbackMessage[]
  extracted_preferences: {
    liked: string[]
    disliked: string[]
    preference_updates: string[]
    score_opinion: 'too_high' | 'too_low' | 'accurate'
  } | null
  created_at: string
}
