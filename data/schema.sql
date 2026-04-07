-- job-search-agent: Full schema creation script
-- Generated 2026-04-07
-- Run against a fresh Supabase project

CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

CREATE TABLE IF NOT EXISTS activity_log (
  id uuid NOT NULL DEFAULT gen_random_uuid(),
  application_id uuid NOT NULL,
  event_type text NOT NULL,
  content text,
  old_value text,
  new_value text,
  metadata jsonb,
  created_at timestamp without time zone DEFAULT now(),
  PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS applicant_profile (
  id uuid NOT NULL DEFAULT gen_random_uuid(),
  user_id text NOT NULL DEFAULT 'default'::text,
  first_name text,
  last_name text,
  email text,
  phone text,
  linkedin_url text,
  current_company text,
  resume_path text,
  additional_info text,
  created_at timestamp with time zone DEFAULT now(),
  updated_at timestamp with time zone DEFAULT now(),
  PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS application_stage_history (
  id uuid NOT NULL DEFAULT gen_random_uuid(),
  application_id uuid NOT NULL,
  stage text NOT NULL,
  entered_at timestamp with time zone NOT NULL DEFAULT now(),
  exited_at timestamp with time zone,
  duration_hours numeric,
  created_at timestamp with time zone NOT NULL DEFAULT now(),
  PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS applications (
  id uuid NOT NULL DEFAULT gen_random_uuid(),
  job_id uuid,
  company_name text NOT NULL,
  role_title text NOT NULL,
  apply_url text,
  stage text NOT NULL DEFAULT 'saved'::text,
  resume_version text,
  recruiter_name text,
  recruiter_email text,
  hiring_manager_name text,
  salary_offer text,
  created_at timestamp without time zone DEFAULT now(),
  updated_at timestamp without time zone DEFAULT now(),
  applied_at timestamp without time zone,
  rejected_at timestamp without time zone,
  offer_at timestamp without time zone,
  closed_at timestamp without time zone,
  notes_summary text,
  rejected_after_stage text,
  source text NOT NULL DEFAULT 'manual'::text,
  salary_min integer,
  salary_max integer,
  bonus_pct numeric,
  equity_notes text,
  PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS apply_queue (
  id uuid NOT NULL DEFAULT gen_random_uuid(),
  session_id uuid NOT NULL,
  job_id uuid NOT NULL,
  queue_order integer NOT NULL DEFAULT 0,
  status text NOT NULL DEFAULT 'pending'::text,
  user_command text,
  cover_letter text,
  error_message text,
  created_at timestamp with time zone DEFAULT now(),
  updated_at timestamp with time zone DEFAULT now(),
  form_complexity text,
  form_probed_at timestamp with time zone,
  form_fields_json jsonb,
  ats_provider text,
  ats_token text,
  ats_job_id text,
  applied_at timestamp with time zone,
  ats_confirmation_id text,
  submit_method text DEFAULT 'api'::text,
  PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS apply_sessions (
  id uuid NOT NULL DEFAULT gen_random_uuid(),
  status text NOT NULL DEFAULT 'pending'::text,
  total_jobs integer NOT NULL DEFAULT 0,
  applied_count integer NOT NULL DEFAULT 0,
  skipped_count integer NOT NULL DEFAULT 0,
  errored_count integer NOT NULL DEFAULT 0,
  created_at timestamp with time zone DEFAULT now(),
  updated_at timestamp with time zone DEFAULT now(),
  started_at timestamp with time zone,
  completed_at timestamp with time zone,
  PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS companies (
  id uuid NOT NULL DEFAULT uuid_generate_v4(),
  name text NOT NULL,
  ats_provider character varying(50) NOT NULL,
  ats_token text NOT NULL,
  careers_url text,
  is_active boolean NOT NULL DEFAULT true,
  created_at timestamp with time zone NOT NULL DEFAULT now(),
  updated_at timestamp with time zone NOT NULL DEFAULT now(),
  zero_result_streak integer NOT NULL DEFAULT 0,
  industry text,
  canonical_company_id uuid,
  PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS company_aliases (
  id uuid NOT NULL DEFAULT uuid_generate_v4(),
  company_id uuid NOT NULL,
  alias_normalized text NOT NULL,
  created_at timestamp with time zone NOT NULL DEFAULT now(),
  PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS dashboard_sessions (
  id uuid NOT NULL DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL,
  token text NOT NULL,
  expires_at timestamp with time zone NOT NULL,
  created_at timestamp with time zone NOT NULL DEFAULT now(),
  PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS dashboard_users (
  id uuid NOT NULL DEFAULT gen_random_uuid(),
  email text NOT NULL,
  password_hash text NOT NULL,
  password_salt text NOT NULL,
  created_at timestamp with time zone NOT NULL DEFAULT now(),
  PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS dedupe_decisions (
  id uuid NOT NULL DEFAULT uuid_generate_v4(),
  run_id uuid,
  incoming_variant_id uuid,
  incoming_job_key text,
  incoming_canonical_url text,
  incoming_company_name text,
  incoming_title text,
  matched_job_id uuid,
  decision text NOT NULL,
  match_signal text NOT NULL DEFAULT 'none'::text,
  confidence numeric,
  reason_json jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamp with time zone NOT NULL DEFAULT now(),
  PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS discovery_candidates (
  id uuid NOT NULL DEFAULT gen_random_uuid(),
  name text NOT NULL,
  ats_platform text,
  careers_url text,
  roles_found text[],
  location text,
  source_round text,
  notes text,
  times_seen integer DEFAULT 1,
  first_seen_at timestamp with time zone DEFAULT now(),
  last_seen_at timestamp with time zone DEFAULT now(),
  promoted_at timestamp with time zone,
  dismissed_at timestamp with time zone,
  PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS job_feedback (
  id uuid NOT NULL DEFAULT gen_random_uuid(),
  job_id uuid,
  messages jsonb NOT NULL,
  extracted_preferences jsonb,
  created_at timestamp with time zone DEFAULT now(),
  PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS job_profile (
  id uuid NOT NULL DEFAULT gen_random_uuid(),
  user_id text NOT NULL DEFAULT 'default'::text,
  target_roles text NOT NULL DEFAULT ''::text,
  excluded_roles text NOT NULL DEFAULT ''::text,
  location_preferences text NOT NULL DEFAULT ''::text,
  seniority_min_years integer NOT NULL DEFAULT 0,
  seniority_max_years integer NOT NULL DEFAULT 15,
  additional_instructions text NOT NULL DEFAULT ''::text,
  created_at timestamp with time zone NOT NULL DEFAULT now(),
  updated_at timestamp with time zone NOT NULL DEFAULT now(),
  background text DEFAULT ''::text,
  target_criteria text DEFAULT ''::text,
  exclusion_criteria text DEFAULT ''::text,
  feedback_preferences text,
  PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS job_requirements (
  id uuid NOT NULL DEFAULT gen_random_uuid(),
  job_id uuid NOT NULL,
  requirement_id integer NOT NULL,
  text text NOT NULL,
  type text NOT NULL,
  required boolean NOT NULL DEFAULT true,
  created_at timestamp with time zone DEFAULT now(),
  PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS job_sources (
  id uuid NOT NULL DEFAULT uuid_generate_v4(),
  raw_job_id uuid NOT NULL,
  job_id uuid NOT NULL,
  created_at timestamp with time zone NOT NULL DEFAULT now(),
  PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS job_variants (
  id uuid NOT NULL DEFAULT uuid_generate_v4(),
  job_id uuid NOT NULL,
  source text NOT NULL,
  observed_url text,
  canonical_url text,
  provider text,
  provider_company_token text,
  external_id text,
  location_raw text,
  location_normalized text,
  validation_state text NOT NULL DEFAULT 'unverified'::text,
  validation_checked_at timestamp with time zone,
  validation_reason text,
  first_seen_at timestamp with time zone NOT NULL DEFAULT now(),
  last_seen_at timestamp with time zone NOT NULL DEFAULT now(),
  created_at timestamp with time zone NOT NULL DEFAULT now(),
  updated_at timestamp with time zone NOT NULL DEFAULT now(),
  PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS jobs (
  id uuid NOT NULL DEFAULT uuid_generate_v4(),
  canonical_url text NOT NULL,
  title character varying(500) NOT NULL,
  company_name text NOT NULL,
  company_id uuid,
  location text,
  description_snippet text,
  posted_at timestamp with time zone,
  source character varying(100) NOT NULL,
  external_id text,
  fit_category character varying(50),
  fit_reasoning text,
  scored_at timestamp with time zone,
  is_hidden boolean NOT NULL DEFAULT false,
  is_applied boolean NOT NULL DEFAULT false,
  notes text,
  first_seen_at timestamp with time zone NOT NULL DEFAULT now(),
  last_seen_at timestamp with time zone NOT NULL DEFAULT now(),
  created_at timestamp with time zone NOT NULL DEFAULT now(),
  updated_at timestamp with time zone NOT NULL DEFAULT now(),
  department text,
  employment_type text,
  is_remote boolean DEFAULT false,
  application_id uuid,
  salary_min integer,
  salary_max integer,
  salary_currency text,
  salary_text text,
  team text,
  description_html text,
  raw_payload jsonb,
  role_tier character varying(20) DEFAULT 'primary'::character varying,
  description_full text,
  enriched_at timestamp with time zone,
  is_seen boolean DEFAULT false,
  resume_fit_score integer,
  resume_fit_reasoning text,
  resume_skills_gap text[],
  resume_scored_at timestamp with time zone,
  resume_role_fit integer,
  resume_seniority_fit integer,
  resume_industry_fit integer,
  resume_skills_fit integer,
  resume_description_quality text,
  resume_seniority_match text,
  resume_salary_available boolean,
  location_normalized text,
  location_bucket text,
  search_track text,
  resume_scored_by text,
  resume_likelihood_score integer,
  duplicate_of uuid,
  role_category text,
  resume_energy_fit integer,
  resume_autonomy_fit integer,
  resume_sustainability_fit integer,
  passes_title_filter boolean,
  locations_list text[],
  flagged_for_rescore boolean DEFAULT false,
  enrichment_failure_reason text,
  jd_requirements jsonb,
  triage_verdict text,
  triage_fail_reason text,
  triage_run_at timestamp with time zone,
  identity_key text,
  validation_state text DEFAULT 'unverified'::text,
  dedupe_confidence numeric,
  dedupe_reason jsonb,
  outbound_url text,
  PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS judge_reviews (
  id uuid NOT NULL DEFAULT gen_random_uuid(),
  job_id uuid NOT NULL,
  model text NOT NULL DEFAULT 'kimi'::text,
  verdict text NOT NULL,
  confidence text NOT NULL,
  adjusted_coverage integer,
  narrative_fit text NOT NULL,
  hiring_manager_reaction text NOT NULL,
  strongest_signal text,
  red_flag text,
  one_liner text NOT NULL,
  key_requirements jsonb NOT NULL DEFAULT '[]'::jsonb,
  requirement_gaps jsonb NOT NULL DEFAULT '[]'::jsonb,
  industry_fit text,
  industry_reasoning text,
  thinking_trace text,
  scored_at timestamp with time zone NOT NULL DEFAULT now(),
  created_at timestamp with time zone NOT NULL DEFAULT now(),
  PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS pipeline_errors (
  id uuid NOT NULL DEFAULT uuid_generate_v4(),
  run_id uuid NOT NULL,
  source character varying(100) NOT NULL,
  identifier text,
  error_type character varying(100) NOT NULL,
  message text NOT NULL,
  stack_trace text,
  created_at timestamp with time zone NOT NULL DEFAULT now(),
  PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS pipeline_runs (
  id uuid NOT NULL DEFAULT uuid_generate_v4(),
  status character varying(50) NOT NULL DEFAULT 'running'::character varying,
  started_at timestamp with time zone NOT NULL DEFAULT now(),
  completed_at timestamp with time zone,
  jobs_discovered integer DEFAULT 0,
  jobs_new integer DEFAULT 0,
  jobs_scored integer DEFAULT 0,
  error_message text,
  created_at timestamp with time zone NOT NULL DEFAULT now(),
  source_stats jsonb,
  PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS raw_jobs (
  id uuid NOT NULL DEFAULT uuid_generate_v4(),
  run_id uuid NOT NULL,
  source character varying(100) NOT NULL,
  title character varying(500) NOT NULL,
  apply_url text NOT NULL,
  snippet text,
  company_token text,
  external_id text,
  raw_data jsonb DEFAULT '{}'::jsonb,
  created_at timestamp with time zone NOT NULL DEFAULT now(),
  department text,
  posted_at timestamp without time zone,
  employment_type text,
  is_remote boolean DEFAULT false,
  salary_min integer,
  salary_max integer,
  salary_currency character varying(10),
  salary_text text,
  team text,
  first_seen_at timestamp with time zone NOT NULL DEFAULT now(),
  last_seen_at timestamp with time zone NOT NULL DEFAULT now(),
  PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS requirement_matches (
  id uuid NOT NULL DEFAULT gen_random_uuid(),
  job_id uuid NOT NULL,
  model text NOT NULL,
  grades jsonb NOT NULL DEFAULT '[]'::jsonb,
  summary text,
  strong_match_count integer NOT NULL DEFAULT 0,
  match_count integer NOT NULL DEFAULT 0,
  partial_count integer NOT NULL DEFAULT 0,
  gap_count integer NOT NULL DEFAULT 0,
  scored_at timestamp with time zone NOT NULL DEFAULT now(),
  prompt_version text NOT NULL DEFAULT 'v1'::text,
  created_at timestamp with time zone NOT NULL DEFAULT now(),
  industry_fit text,
  industry_overlap text[],
  company_domain text[],
  PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS source_parameters (
  id uuid NOT NULL DEFAULT uuid_generate_v4(),
  source text NOT NULL,
  parameter_key text NOT NULL,
  parameter_value jsonb NOT NULL,
  description text,
  updated_at timestamp with time zone NOT NULL DEFAULT now(),
  updated_by text NOT NULL DEFAULT 'migration'::text,
  PRIMARY KEY (id)
);

-- Indexes
CREATE INDEX idx_activity_log_app ON public.activity_log USING btree (application_id);
CREATE INDEX idx_activity_log_created ON public.activity_log USING btree (created_at DESC);
CREATE UNIQUE INDEX applicant_profile_user_id_key ON public.applicant_profile USING btree (user_id);
CREATE INDEX idx_stage_history_app_id ON public.application_stage_history USING btree (application_id);
CREATE INDEX idx_stage_history_entered ON public.application_stage_history USING btree (entered_at);
CREATE INDEX idx_stage_history_stage ON public.application_stage_history USING btree (stage);
CREATE INDEX idx_applications_created ON public.applications USING btree (created_at DESC);
CREATE INDEX idx_applications_job_id ON public.applications USING btree (job_id);
CREATE INDEX idx_applications_stage ON public.applications USING btree (stage);
CREATE INDEX idx_apply_queue_session_id ON public.apply_queue USING btree (session_id);
CREATE INDEX idx_apply_queue_session_order ON public.apply_queue USING btree (session_id, queue_order);
CREATE INDEX idx_apply_queue_status ON public.apply_queue USING btree (status);
CREATE UNIQUE INDEX uq_apply_queue_session_job ON public.apply_queue USING btree (session_id, job_id);
CREATE INDEX idx_companies_active ON public.companies USING btree (is_active) WHERE (is_active = true);
CREATE INDEX idx_companies_ats_provider ON public.companies USING btree (ats_provider);
CREATE INDEX idx_companies_canonical ON public.companies USING btree (canonical_company_id) WHERE (canonical_company_id IS NOT NULL);
CREATE INDEX idx_companies_industry ON public.companies USING btree (industry) WHERE (industry IS NOT NULL);
CREATE UNIQUE INDEX unique_ats_provider_token ON public.companies USING btree (ats_provider, ats_token);
CREATE UNIQUE INDEX idx_company_aliases_alias_normalized ON public.company_aliases USING btree (alias_normalized);
CREATE INDEX idx_company_aliases_company_id ON public.company_aliases USING btree (company_id);
CREATE UNIQUE INDEX dashboard_sessions_token_key ON public.dashboard_sessions USING btree (token);
CREATE INDEX idx_dashboard_sessions_token ON public.dashboard_sessions USING btree (token);
CREATE UNIQUE INDEX dashboard_users_email_key ON public.dashboard_users USING btree (email);
CREATE INDEX idx_dedupe_decisions_decision ON public.dedupe_decisions USING btree (decision);
CREATE INDEX idx_dedupe_decisions_matched_job_id ON public.dedupe_decisions USING btree (matched_job_id);
CREATE INDEX idx_dedupe_decisions_run_id ON public.dedupe_decisions USING btree (run_id);
CREATE UNIQUE INDEX discovery_candidates_name_key ON public.discovery_candidates USING btree (name);
CREATE INDEX idx_discovery_candidates_active ON public.discovery_candidates USING btree (last_seen_at DESC) WHERE ((promoted_at IS NULL) AND (dismissed_at IS NULL));
CREATE INDEX idx_job_feedback_job_id ON public.job_feedback USING btree (job_id);
CREATE UNIQUE INDEX job_profile_user_unique ON public.job_profile USING btree (user_id);
CREATE UNIQUE INDEX job_requirements_job_id_requirement_id_key ON public.job_requirements USING btree (job_id, requirement_id);
CREATE INDEX idx_job_sources_job_id ON public.job_sources USING btree (job_id);
CREATE INDEX idx_job_sources_raw_job_id ON public.job_sources USING btree (raw_job_id);
CREATE UNIQUE INDEX unique_raw_to_canonical ON public.job_sources USING btree (raw_job_id, job_id);
CREATE INDEX idx_job_variants_canonical_url ON public.job_variants USING btree (canonical_url);
CREATE INDEX idx_job_variants_job_id ON public.job_variants USING btree (job_id);
CREATE INDEX idx_job_variants_provider_token_external ON public.job_variants USING btree (provider, provider_company_token, external_id);
CREATE UNIQUE INDEX idx_job_variants_source_observed_url ON public.job_variants USING btree (source, observed_url) WHERE (observed_url IS NOT NULL);
CREATE INDEX idx_jobs_app_id ON public.jobs USING btree (application_id);
CREATE INDEX idx_jobs_canonical_url ON public.jobs USING btree (canonical_url);
CREATE INDEX idx_jobs_company_id ON public.jobs USING btree (company_id);
CREATE INDEX idx_jobs_company_name ON public.jobs USING btree (company_name);
CREATE INDEX idx_jobs_enrichment_queue ON public.jobs USING btree (fit_category, first_seen_at DESC) WHERE (((source)::text = 'indeed'::text) AND (enriched_at IS NULL));
CREATE INDEX idx_jobs_fit_category ON public.jobs USING btree (fit_category);
CREATE INDEX idx_jobs_flagged_rescore ON public.jobs USING btree (flagged_for_rescore) WHERE (flagged_for_rescore = true);
CREATE UNIQUE INDEX idx_jobs_greenhouse_alias_canonical_unique ON public.jobs USING btree (regexp_replace(canonical_url, '^https?://job-boards(\\.eu)?\\.greenhouse\\.io'::text, 'https://boards.greenhouse.io'::text, 'i'::text)) WHERE (canonical_url ~* '^https?://(job-boards(\\.eu)?\\.greenhouse\\.io|boards\\.greenhouse\\.io)/'::text);
CREATE INDEX idx_jobs_has_salary ON public.jobs USING btree (salary_min) WHERE (salary_min IS NOT NULL);
CREATE INDEX idx_jobs_high_fit ON public.jobs USING btree (updated_at DESC) WHERE (((fit_category)::text = 'high'::text) AND (is_hidden = false));
CREATE UNIQUE INDEX idx_jobs_identity_key_unique ON public.jobs USING btree (identity_key) WHERE (identity_key IS NOT NULL);
CREATE INDEX idx_jobs_is_remote ON public.jobs USING btree (is_remote) WHERE (is_remote = true);
CREATE UNIQUE INDEX idx_jobs_lever_ashby_casefold_unique ON public.jobs USING btree (lower(regexp_replace(canonical_url, '^https?://(www\.)?'::text, 'https://'::text))) WHERE ((canonical_url ~* '^https?://(www\\.)?jobs\\.(lever\\.co|ashbyhq\\.com)/'::text) AND (duplicate_of IS NULL));
CREATE INDEX idx_jobs_location_bucket ON public.jobs USING btree (location_bucket);
CREATE INDEX idx_jobs_location_normalized ON public.jobs USING btree (location_normalized);
CREATE INDEX idx_jobs_locations_list ON public.jobs USING gin (locations_list);
CREATE INDEX idx_jobs_match_feed_keyset ON public.jobs USING btree (resume_fit_score DESC, updated_at DESC, id DESC) WHERE ((is_hidden = false) AND (duplicate_of IS NULL) AND (location_bucket IS NOT NULL) AND (resume_fit_score IS NOT NULL));
CREATE INDEX idx_jobs_match_feed_track_keyset ON public.jobs USING btree (search_track, resume_fit_score DESC, updated_at DESC, id DESC) WHERE ((is_hidden = false) AND (duplicate_of IS NULL) AND (location_bucket IS NOT NULL) AND (resume_fit_score IS NOT NULL));
CREATE INDEX idx_jobs_match_feed_triage_keyset ON public.jobs USING btree (triage_verdict, resume_fit_score DESC, updated_at DESC, id DESC) WHERE ((is_hidden = false) AND (duplicate_of IS NULL) AND (location_bucket IS NOT NULL) AND (resume_fit_score IS NOT NULL));
CREATE INDEX idx_jobs_not_duplicate ON public.jobs USING btree (duplicate_of) WHERE (duplicate_of IS NULL);
CREATE INDEX idx_jobs_posted_at ON public.jobs USING btree (posted_at DESC NULLS LAST);
CREATE INDEX idx_jobs_resume_fit_score ON public.jobs USING btree (resume_fit_score DESC NULLS LAST) WHERE (resume_fit_score IS NOT NULL);
CREATE INDEX idx_jobs_resume_match_filtered ON public.jobs USING btree (resume_fit_score DESC NULLS LAST, first_seen_at DESC) WHERE ((is_hidden = false) AND (duplicate_of IS NULL) AND (passes_title_filter = false) AND (location_bucket IS NOT NULL));
CREATE INDEX idx_jobs_resume_match_scored ON public.jobs USING btree (resume_fit_score DESC) WHERE ((is_hidden = false) AND (duplicate_of IS NULL) AND (resume_fit_score IS NOT NULL));
CREATE INDEX idx_jobs_role_category ON public.jobs USING btree (role_category) WHERE (role_category IS NOT NULL);
CREATE INDEX idx_jobs_role_tier ON public.jobs USING btree (role_tier);
CREATE INDEX idx_jobs_search_track ON public.jobs USING btree (search_track);
CREATE INDEX idx_jobs_title_company_normalized ON public.jobs USING btree (lower(btrim((title)::text)), lower(btrim(company_name)));
CREATE INDEX idx_jobs_unenriched ON public.jobs USING btree (id) WHERE ((description_full IS NULL) AND (fit_category IS NOT NULL));
CREATE INDEX idx_jobs_unenriched_indeed ON public.jobs USING btree (first_seen_at DESC) WHERE (((source)::text = 'indeed'::text) AND (enriched_at IS NULL) AND ((fit_category)::text = ANY ((ARRAY['high'::character varying, 'medium'::character varying])::text[])));
CREATE INDEX idx_jobs_unscored ON public.jobs USING btree (id) WHERE (fit_category IS NULL);
CREATE INDEX idx_jobs_validation_state ON public.jobs USING btree (validation_state);
CREATE INDEX idx_jobs_visible_bucket ON public.jobs USING btree (location_bucket) WHERE (is_hidden = false);
CREATE INDEX idx_jobs_visible_first_seen ON public.jobs USING btree (first_seen_at DESC) WHERE ((is_hidden = false) AND (duplicate_of IS NULL));
CREATE INDEX idx_jobs_visible_score ON public.jobs USING btree (resume_fit_score) WHERE (is_hidden = false);
CREATE UNIQUE INDEX jobs_canonical_url_key ON public.jobs USING btree (canonical_url);
CREATE INDEX idx_judge_reviews_verdict ON public.judge_reviews USING btree (verdict);
CREATE UNIQUE INDEX judge_reviews_job_id_model_key ON public.judge_reviews USING btree (job_id, model);
CREATE INDEX idx_pipeline_errors_created_at ON public.pipeline_errors USING btree (created_at DESC);
CREATE INDEX idx_pipeline_errors_run_id ON public.pipeline_errors USING btree (run_id);
CREATE INDEX idx_pipeline_errors_source ON public.pipeline_errors USING btree (source);
CREATE INDEX idx_pipeline_runs_started_at ON public.pipeline_runs USING btree (started_at DESC);
CREATE INDEX idx_pipeline_runs_status ON public.pipeline_runs USING btree (status);
CREATE INDEX idx_raw_jobs_apply_url ON public.raw_jobs USING btree (apply_url);
CREATE INDEX idx_raw_jobs_run_id ON public.raw_jobs USING btree (run_id);
CREATE INDEX idx_raw_jobs_run_id_id ON public.raw_jobs USING btree (run_id, id);
CREATE INDEX idx_raw_jobs_source ON public.raw_jobs USING btree (source);
CREATE UNIQUE INDEX uq_raw_jobs_source_apply_url ON public.raw_jobs USING btree (source, apply_url);
CREATE INDEX idx_requirement_matches_job_id ON public.requirement_matches USING btree (job_id);
CREATE UNIQUE INDEX requirement_matches_job_id_model_key ON public.requirement_matches USING btree (job_id, model);
CREATE INDEX idx_source_parameters_source ON public.source_parameters USING btree (source);
CREATE UNIQUE INDEX unique_source_param ON public.source_parameters USING btree (source, parameter_key);

-- Views
CREATE OR REPLACE VIEW jobs_match_eligible_v1 AS
 SELECT id,
    company_id,
    company_name,
    title,
    location,
    location_normalized,
    canonical_url,
    source,
    fit_category,
    external_id,
    enriched_at,
    is_hidden,
    is_applied,
    notes,
    first_seen_at,
    last_seen_at,
    created_at,
    updated_at,
    posted_at,
    department,
    team,
    employment_type,
    is_remote,
    role_tier,
    salary_min,
    salary_max,
    salary_currency,
    salary_text,
    application_id,
    location_bucket,
    search_track,
    passes_title_filter,
    resume_fit_score,
    resume_fit_reasoning,
    resume_skills_gap,
    resume_scored_at,
    resume_role_fit,
    resume_seniority_fit,
    resume_industry_fit,
    resume_skills_fit,
    resume_energy_fit,
    resume_autonomy_fit,
    resume_sustainability_fit,
    resume_likelihood_score,
    resume_description_quality,
    resume_seniority_match,
    resume_salary_available,
    resume_scored_by,
    duplicate_of,
    flagged_for_rescore,
    jd_requirements,
    outbound_url,
    (description_full IS NOT NULL) AS has_jd,
    triage_verdict
   FROM jobs
  WHERE ((is_hidden = false) AND (duplicate_of IS NULL) AND (location_bucket IS NOT NULL) AND (resume_fit_score IS NOT NULL) AND (passes_title_filter = true));

-- =============================================================================
-- Trigger Functions
-- =============================================================================

CREATE OR REPLACE FUNCTION public.update_updated_at_column()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$function$;

CREATE OR REPLACE FUNCTION public.set_triage_verdict_from_score()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
    IF NEW.resume_fit_score IS NOT NULL THEN
        NEW.triage_verdict := CASE
            WHEN NEW.resume_fit_score >= 6 THEN 'PASS'
            ELSE 'FAIL'
        END;
    END IF;
    RETURN NEW;
END;
$function$;

CREATE OR REPLACE FUNCTION public.set_application_fields()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.stage IN ('rejected_app', 'rejected_interview') THEN
            NEW.rejected_after_stage := 'applied';
        END IF;
        RETURN NEW;
    END IF;

    IF TG_OP = 'UPDATE' AND OLD.stage IS DISTINCT FROM NEW.stage THEN
        IF NEW.stage IN ('rejected_app', 'rejected_interview') THEN
            NEW.rejected_after_stage := OLD.stage;
        END IF;

        IF OLD.stage IN ('rejected_app', 'rejected_interview') AND
           NEW.stage NOT IN ('rejected_app', 'rejected_interview') THEN
            NEW.rejected_after_stage := NULL;
        END IF;
    END IF;

    RETURN NEW;
END;
$function$;

CREATE OR REPLACE FUNCTION public.log_application_stage_history()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
    IF TG_OP = 'INSERT' THEN
        INSERT INTO application_stage_history (application_id, stage, entered_at)
        VALUES (NEW.id, NEW.stage, COALESCE(NEW.applied_at, now()));
        RETURN NEW;
    END IF;

    IF TG_OP = 'UPDATE' AND OLD.stage IS DISTINCT FROM NEW.stage THEN
        UPDATE application_stage_history
        SET exited_at = now()
        WHERE application_id = NEW.id
          AND stage = OLD.stage
          AND exited_at IS NULL;

        INSERT INTO application_stage_history (application_id, stage, entered_at)
        VALUES (NEW.id, NEW.stage, now());
    END IF;

    RETURN NEW;
END;
$function$;

-- =============================================================================
-- RPC Functions
-- =============================================================================

CREATE OR REPLACE FUNCTION public.normalize_company_for_dedup(company_name text)
 RETURNS text
 LANGUAGE sql
 IMMUTABLE
AS $function$
  SELECT COALESCE(
    CASE regexp_replace(
           regexp_replace(
             regexp_replace(
               lower(btrim(COALESCE(company_name, ''))),
               '\m(inc\.?|llc|ltd\.?|corp\.?|corporation|co\.?|company|technologies|technology|industries|labs|software|holdings|group|careers|jobs|hiring)\M',
               '', 'gi'
             ),
             '[^a-z0-9]', '', 'g'
           ),
           '\s+', '', 'g'
         )
      WHEN 'gomotive' THEN 'motive'
      WHEN 'doordashusa' THEN 'doordash'
      WHEN 'crusoeenergy' THEN 'crusoe'
      WHEN 'commureathelas' THEN 'commure'
      WHEN 'realtorcomcareers' THEN 'realtorcom'
      WHEN 'happyrobotai' THEN 'happyrobot'
      WHEN 'andurilindustries' THEN 'anduril'
      WHEN 'worldlabs' THEN 'world'
      WHEN 'sonarsource' THEN 'sonar'
      ELSE regexp_replace(
             regexp_replace(
               regexp_replace(
                 lower(btrim(COALESCE(company_name, ''))),
                 '\m(inc\.?|llc|ltd\.?|corp\.?|corporation|co\.?|company|technologies|technology|industries|labs|software|holdings|group|careers|jobs|hiring)\M',
                 '', 'gi'
               ),
               '[^a-z0-9]', '', 'g'
             ),
             '\s+', '', 'g'
           )
    END,
    ''
  );
$function$;

CREATE OR REPLACE FUNCTION public.batch_set_duplicate_of(p_updates jsonb)
 RETURNS integer
 LANGUAGE plpgsql
AS $function$
DECLARE
  updated_count integer := 0;
  rec jsonb;
BEGIN
  FOR rec IN SELECT * FROM jsonb_array_elements(p_updates) LOOP
    UPDATE public.jobs SET
      duplicate_of = CASE WHEN rec->>'duplicate_of' = '' THEN NULL ELSE (rec->>'duplicate_of')::uuid END,
      is_hidden = COALESCE((rec->>'is_hidden')::boolean, is_hidden),
      updated_at = now()
    WHERE id = (rec->>'id')::uuid
      AND (rec->>'duplicate_of' = '' OR id != (rec->>'duplicate_of')::uuid);
    updated_count := updated_count + 1;
  END LOOP;
  RETURN updated_count;
END;
$function$;

CREATE OR REPLACE FUNCTION public.bulk_carry_forward_fields(p_pairs jsonb)
 RETURNS integer
 LANGUAGE plpgsql
AS $function$
DECLARE
  updated_count integer := 0;
  pair jsonb;
  p_id uuid;
  d_id uuid;
BEGIN
  FOR pair IN SELECT * FROM jsonb_array_elements(p_pairs) LOOP
    p_id := (pair->>'primary_id')::uuid;
    d_id := (pair->>'donor_id')::uuid;

    UPDATE public.jobs p SET
      description_full     = COALESCE(p.description_full, d.description_full),
      enriched_at          = COALESCE(p.enriched_at, d.enriched_at),
      salary_min           = COALESCE(p.salary_min, d.salary_min),
      salary_max           = COALESCE(p.salary_max, d.salary_max),
      salary_text          = COALESCE(p.salary_text, d.salary_text),
      location_normalized  = COALESCE(p.location_normalized, d.location_normalized),
      location_bucket      = COALESCE(p.location_bucket, d.location_bucket),
      triage_verdict       = COALESCE(p.triage_verdict, d.triage_verdict),
      triage_fail_reason   = COALESCE(p.triage_fail_reason, d.triage_fail_reason),
      triage_run_at        = COALESCE(p.triage_run_at, d.triage_run_at),
      jd_requirements      = COALESCE(p.jd_requirements, d.jd_requirements),
      resume_fit_score     = GREATEST(COALESCE(p.resume_fit_score, 0), COALESCE(d.resume_fit_score, 0)),
      resume_fit_reasoning = CASE
        WHEN COALESCE(d.resume_fit_score, 0) > COALESCE(p.resume_fit_score, 0) THEN d.resume_fit_reasoning
        ELSE COALESCE(p.resume_fit_reasoning, d.resume_fit_reasoning)
      END,
      resume_scored_at     = CASE
        WHEN COALESCE(d.resume_fit_score, 0) > COALESCE(p.resume_fit_score, 0) THEN d.resume_scored_at
        ELSE COALESCE(p.resume_scored_at, d.resume_scored_at)
      END,
      is_applied           = COALESCE(p.is_applied, false) OR COALESCE(d.is_applied, false),
      application_id       = COALESCE(p.application_id, d.application_id),
      flagged_for_rescore  = COALESCE(p.flagged_for_rescore, false) OR COALESCE(d.flagged_for_rescore, false),
      is_hidden            = COALESCE(p.is_hidden, false) OR COALESCE(d.is_hidden, false),
      first_seen_at        = LEAST(p.first_seen_at, d.first_seen_at),
      updated_at           = now()
    FROM public.jobs d
    WHERE p.id = p_id AND d.id = d_id;

    updated_count := updated_count + 1;
  END LOOP;
  RETURN updated_count;
END;
$function$;

CREATE OR REPLACE FUNCTION public.eligible_judge_candidates(p_min_coverage double precision DEFAULT 0, p_location_terms text[] DEFAULT NULL::text[])
 RETURNS TABLE(job_id uuid, coverage double precision, model text)
 LANGUAGE sql
 STABLE
AS $function$
  WITH best_rm AS (
    SELECT DISTINCT ON (rm.job_id)
      rm.job_id,
      rm.model,
      CASE WHEN (COALESCE(rm.strong_match_count, 0)
               + COALESCE(rm.match_count, 0)
               + COALESCE(rm.partial_count, 0)
               + COALESCE(rm.gap_count, 0)) > 0
        THEN GREATEST(0, LEAST(100, ROUND(
          (COALESCE(rm.strong_match_count, 0) * 1.0
         + COALESCE(rm.match_count, 0) * 0.75
         + COALESCE(rm.partial_count, 0) * 0.4)
          / (COALESCE(rm.strong_match_count, 0)
           + COALESCE(rm.match_count, 0)
           + COALESCE(rm.partial_count, 0)
           + COALESCE(rm.gap_count, 0)) * 100
        )))
        ELSE NULL
      END AS adj_coverage
    FROM requirement_matches rm
    ORDER BY rm.job_id, (
      CASE WHEN (COALESCE(rm.strong_match_count, 0)
               + COALESCE(rm.match_count, 0)
               + COALESCE(rm.partial_count, 0)
               + COALESCE(rm.gap_count, 0)) > 0
        THEN GREATEST(0, LEAST(100, ROUND(
          (COALESCE(rm.strong_match_count, 0) * 1.0
         + COALESCE(rm.match_count, 0) * 0.75
         + COALESCE(rm.partial_count, 0) * 0.4)
          / (COALESCE(rm.strong_match_count, 0)
           + COALESCE(rm.match_count, 0)
           + COALESCE(rm.partial_count, 0)
           + COALESCE(rm.gap_count, 0)) * 100
        )))
        ELSE NULL
      END
    ) DESC NULLS LAST
  )
  SELECT
    j.id AS job_id,
    brm.adj_coverage AS coverage,
    brm.model
  FROM jobs j
  LEFT JOIN best_rm brm ON brm.job_id = j.id
  WHERE j.passes_title_filter = true
    AND j.is_hidden = false
    AND j.duplicate_of IS NULL
    AND j.description_full IS NOT NULL
    AND j.triage_verdict = 'PASS'
    AND j.id NOT IN (SELECT jr.job_id FROM judge_reviews jr)
    AND (p_min_coverage = 0 OR (brm.adj_coverage IS NOT NULL AND brm.adj_coverage >= p_min_coverage))
    AND (p_location_terms IS NULL OR EXISTS (
      SELECT 1 FROM unnest(p_location_terms) t
      WHERE lower(j.location) LIKE '%' || lower(t) || '%'
    ));
$function$;

CREATE OR REPLACE FUNCTION public.find_all_exact_title_duplicates()
 RETURNS TABLE(id uuid, title text, company_name text, resume_fit_score integer, location_bucket text, is_hidden boolean, is_applied boolean, application_id uuid, first_seen_at timestamp with time zone, duplicate_of uuid, description_full text, title_lower text, company_lower text)
 LANGUAGE sql
 STABLE
AS $function$
  WITH dup_groups AS (
    SELECT lower(btrim(j.title)) AS t,
           normalize_company_for_dedup(j.company_name) AS c
    FROM public.jobs j
    WHERE j.duplicate_of IS NULL
    GROUP BY 1, 2
    HAVING count(*) > 1
  )
  SELECT j.id, j.title, j.company_name, j.resume_fit_score, j.location_bucket,
         j.is_hidden, j.is_applied, j.application_id, j.first_seen_at,
         j.duplicate_of, j.description_full,
         lower(btrim(j.title)) AS title_lower,
         normalize_company_for_dedup(j.company_name) AS company_lower
  FROM public.jobs j
  INNER JOIN dup_groups dg
    ON lower(btrim(j.title)) = dg.t
   AND normalize_company_for_dedup(j.company_name) = dg.c
  WHERE j.duplicate_of IS NULL
  ORDER BY dg.c, dg.t, j.first_seen_at;
$function$;

CREATE OR REPLACE FUNCTION public.find_jobs_by_normalized_title_company(p_title text, p_company text)
 RETURNS TABLE(id uuid, title text, company_name text, resume_fit_score integer, location_bucket text, is_hidden boolean, is_applied boolean, application_id uuid, first_seen_at timestamp with time zone, duplicate_of uuid, description_full text)
 LANGUAGE sql
 STABLE
AS $function$
  SELECT
    j.id, j.title, j.company_name, j.resume_fit_score, j.location_bucket,
    j.is_hidden, j.is_applied, j.application_id, j.first_seen_at,
    j.duplicate_of, j.description_full
  FROM public.jobs j
  WHERE lower(btrim(j.title)) = lower(btrim(p_title))
    AND lower(btrim(j.company_name)) = lower(btrim(p_company));
$function$;

CREATE OR REPLACE FUNCTION public.get_coverage_map(p_job_ids uuid[])
 RETURNS TABLE(job_id uuid, coverage integer)
 LANGUAGE sql
 STABLE
AS $function$
  WITH ranked AS (
    SELECT rm.job_id, rm.strong_match_count, rm.match_count,
           rm.partial_count, rm.gap_count,
           ROW_NUMBER() OVER (
             PARTITION BY rm.job_id
             ORDER BY ARRAY_POSITION(
               ARRAY['opus','sonnet','kimi','sonnet-compact','haiku'],
               rm.model
             ) NULLS LAST
           ) AS rn
    FROM requirement_matches rm
    WHERE rm.job_id = ANY(p_job_ids)
  )
  SELECT r.job_id,
    GREATEST(0, LEAST(100, ROUND(
      (r.strong_match_count * 1.0 + r.match_count * 0.75 + r.partial_count * 0.4)
      / NULLIF(r.strong_match_count + r.match_count + r.partial_count + r.gap_count, 0) * 100
    )))::int AS coverage
  FROM ranked r
  WHERE r.rn = 1;
$function$;

CREATE OR REPLACE FUNCTION public.get_funnel_stats()
 RETURNS json
 LANGUAGE sql
 STABLE
AS $function$
  SELECT (
    jsonb_build_object(
      'total', count(*),
      'hidden', count(*) FILTER (WHERE is_hidden = true),
      'no_location', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NULL),
      'has_location', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL),
      'title_filtered', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL AND passes_title_filter = false),
      'title_passed', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL AND COALESCE(passes_title_filter, true)),
      'no_desc', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL AND COALESCE(passes_title_filter, true) AND description_full IS NULL AND description_snippet IS NULL),
      'pending_enrichment', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL AND COALESCE(passes_title_filter, true) AND description_full IS NULL AND description_snippet IS NOT NULL),
      'has_desc', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL AND COALESCE(passes_title_filter, true) AND description_full IS NOT NULL),
      'unscored', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL AND COALESCE(passes_title_filter, true) AND description_full IS NOT NULL AND resume_fit_score IS NULL),
      'scored_1_5', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 1 AND 5),
      'scored_6', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL AND COALESCE(passes_title_filter, true) AND resume_fit_score = 6),
      'scored_7_8', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 7 AND 8),
      'scored_9_10', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 9 AND 10),
      'au_filtered', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin' AND passes_title_filter = false),
      'au_no_desc', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin' AND COALESCE(passes_title_filter, true) AND description_full IS NULL AND description_snippet IS NULL),
      'au_pending', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin' AND COALESCE(passes_title_filter, true) AND description_full IS NULL AND description_snippet IS NOT NULL),
      'au_unscored', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin' AND COALESCE(passes_title_filter, true) AND description_full IS NOT NULL AND resume_fit_score IS NULL),
      'au_s15', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 1 AND 5),
      'au_s6', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin' AND COALESCE(passes_title_filter, true) AND resume_fit_score = 6),
      'au_s78', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 7 AND 8),
      'au_s910', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 9 AND 10)
    )
    || jsonb_build_object(
      'rm_filtered', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'remote' AND passes_title_filter = false),
      'rm_no_desc', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'remote' AND COALESCE(passes_title_filter, true) AND description_full IS NULL AND description_snippet IS NULL),
      'rm_pending', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'remote' AND COALESCE(passes_title_filter, true) AND description_full IS NULL AND description_snippet IS NOT NULL),
      'rm_unscored', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'remote' AND COALESCE(passes_title_filter, true) AND description_full IS NOT NULL AND resume_fit_score IS NULL),
      'rm_s15', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'remote' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 1 AND 5),
      'rm_s6', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'remote' AND COALESCE(passes_title_filter, true) AND resume_fit_score = 6),
      'rm_s78', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'remote' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 7 AND 8),
      'rm_s910', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'remote' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 9 AND 10),
      'sf_filtered', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND passes_title_filter = false),
      'sf_no_desc', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND COALESCE(passes_title_filter, true) AND description_full IS NULL AND description_snippet IS NULL),
      'sf_pending', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND COALESCE(passes_title_filter, true) AND description_full IS NULL AND description_snippet IS NOT NULL),
      'sf_unscored', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND COALESCE(passes_title_filter, true) AND description_full IS NOT NULL AND resume_fit_score IS NULL),
      'sf_s15', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 1 AND 5),
      'sf_s6', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND COALESCE(passes_title_filter, true) AND resume_fit_score = 6),
      'sf_s78', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 7 AND 8),
      'sf_s910', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 9 AND 10)
    )
    || jsonb_build_object(
      'se_filtered', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'seattle' AND passes_title_filter = false),
      'se_no_desc', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'seattle' AND COALESCE(passes_title_filter, true) AND description_full IS NULL AND description_snippet IS NULL),
      'se_pending', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'seattle' AND COALESCE(passes_title_filter, true) AND description_full IS NULL AND description_snippet IS NOT NULL),
      'se_unscored', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'seattle' AND COALESCE(passes_title_filter, true) AND description_full IS NOT NULL AND resume_fit_score IS NULL),
      'se_s15', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'seattle' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 1 AND 5),
      'se_s6', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'seattle' AND COALESCE(passes_title_filter, true) AND resume_fit_score = 6),
      'se_s78', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'seattle' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 7 AND 8),
      'se_s910', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'seattle' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 9 AND 10),
      'au_total', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin' AND COALESCE(passes_title_filter, true)),
      'rm_total', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'remote' AND COALESCE(passes_title_filter, true)),
      'sf_total', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND COALESCE(passes_title_filter, true)),
      'se_total', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'seattle' AND COALESCE(passes_title_filter, true))
    )
    || jsonb_build_object(
      'au_strong', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'austin' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'strong_fit'),
      'au_good', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'austin' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'good_fit'),
      'au_marginal', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'austin' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'marginal'),
      'au_poor', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'austin' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'poor_fit'),
      'au_unreviewed', (SELECT count(*) FROM jobs j WHERE j.is_hidden = false AND j.location_bucket = 'austin' AND COALESCE(j.passes_title_filter, true) AND NOT EXISTS (SELECT 1 FROM judge_reviews jr WHERE jr.job_id = j.id)),
      'rm_strong', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'remote' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'strong_fit'),
      'rm_good', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'remote' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'good_fit'),
      'rm_marginal', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'remote' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'marginal'),
      'rm_poor', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'remote' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'poor_fit'),
      'rm_unreviewed', (SELECT count(*) FROM jobs j WHERE j.is_hidden = false AND j.location_bucket = 'remote' AND COALESCE(j.passes_title_filter, true) AND NOT EXISTS (SELECT 1 FROM judge_reviews jr WHERE jr.job_id = j.id))
    )
    || jsonb_build_object(
      'sf_strong', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'sf_ny' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'strong_fit'),
      'sf_good', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'sf_ny' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'good_fit'),
      'sf_marginal', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'sf_ny' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'marginal'),
      'sf_poor', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'sf_ny' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'poor_fit'),
      'sf_unreviewed', (SELECT count(*) FROM jobs j WHERE j.is_hidden = false AND j.location_bucket = 'sf_ny' AND COALESCE(j.passes_title_filter, true) AND NOT EXISTS (SELECT 1 FROM judge_reviews jr WHERE jr.job_id = j.id)),
      'se_strong', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'seattle' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'strong_fit'),
      'se_good', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'seattle' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'good_fit'),
      'se_marginal', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'seattle' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'marginal'),
      'se_poor', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'seattle' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'poor_fit'),
      'se_unreviewed', (SELECT count(*) FROM jobs j WHERE j.is_hidden = false AND j.location_bucket = 'seattle' AND COALESCE(j.passes_title_filter, true) AND NOT EXISTS (SELECT 1 FROM judge_reviews jr WHERE jr.job_id = j.id))
    )
  )::json
  FROM jobs;
$function$;

CREATE OR REPLACE FUNCTION public.get_overview_counts()
 RETURNS json
 LANGUAGE sql
 STABLE
AS $function$
  SELECT json_build_object(
    'hidden',
      (SELECT count(*) FROM jobs WHERE is_hidden = true),
    'no_location',
      (SELECT count(*) FROM jobs WHERE is_hidden = false AND location_bucket IS NULL),
    'no_desc',
      (SELECT count(*) FROM jobs
       WHERE is_hidden = false AND location_bucket IS NOT NULL AND duplicate_of IS NULL
         AND resume_fit_score IS NULL AND description_full IS NULL AND description_snippet IS NULL),
    'pending_enrichment',
      (SELECT count(*) FROM jobs
       WHERE is_hidden = false AND location_bucket IS NOT NULL AND duplicate_of IS NULL
         AND resume_fit_score IS NULL AND description_full IS NULL AND description_snippet IS NOT NULL),
    'unscored',
      (SELECT count(*) FROM jobs
       WHERE is_hidden = false AND location_bucket IS NOT NULL AND duplicate_of IS NULL
         AND resume_fit_score IS NULL AND description_full IS NOT NULL),
    'triage_target',
      (SELECT count(*) FROM jobs
       WHERE is_hidden = false AND location_bucket IS NOT NULL AND duplicate_of IS NULL
         AND resume_fit_score IS NULL AND description_full IS NOT NULL
         AND passes_title_filter = true),
    'score_1_2',
      (SELECT count(*) FROM jobs
       WHERE is_hidden = false AND location_bucket IS NOT NULL AND duplicate_of IS NULL
         AND resume_fit_score >= 1 AND resume_fit_score <= 2),
    'score_3_4',
      (SELECT count(*) FROM jobs
       WHERE is_hidden = false AND location_bucket IS NOT NULL AND duplicate_of IS NULL
         AND resume_fit_score >= 3 AND resume_fit_score <= 4),
    'score_5_6',
      (SELECT count(*) FROM jobs
       WHERE is_hidden = false AND location_bucket IS NOT NULL AND duplicate_of IS NULL
         AND resume_fit_score >= 5 AND resume_fit_score <= 6),
    'score_7_8',
      (SELECT count(*) FROM jobs
       WHERE is_hidden = false AND location_bucket IS NOT NULL AND duplicate_of IS NULL
         AND resume_fit_score >= 7 AND resume_fit_score <= 8),
    'score_9_10',
      (SELECT count(*) FROM jobs
       WHERE is_hidden = false AND location_bucket IS NOT NULL AND duplicate_of IS NULL
         AND resume_fit_score >= 9 AND resume_fit_score <= 10)
  );
$function$;

CREATE OR REPLACE FUNCTION public.get_pipeline_sankey_data()
 RETURNS json
 LANGUAGE sql
 STABLE
AS $function$
  SELECT json_build_object(
    'total', count(*),
    'hidden', count(*) FILTER (WHERE is_hidden = true),
    'no_location', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NULL),
    'has_location', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL),
    'fails_title', count(*) FILTER (
      WHERE is_hidden = false AND location_bucket IS NOT NULL AND passes_title_filter = false
    ),
    'sources', (
      SELECT COALESCE(json_object_agg(src, cnt), '{}'::json)
      FROM (
        SELECT COALESCE(source, 'unknown') AS src, count(*) AS cnt
        FROM jobs
        WHERE is_hidden = false
        GROUP BY COALESCE(source, 'unknown')
      ) s
    ),
    'bucket_verdicts', (
      SELECT COALESCE(json_object_agg(bucket, verdict_obj), '{}'::json)
      FROM (
        SELECT
          j.location_bucket AS bucket,
          json_build_object(
            'total',       count(*),
            'strong_fit',  count(*) FILTER (WHERE v.verdict = 'strong_fit'),
            'good_fit',    count(*) FILTER (WHERE v.verdict = 'good_fit'),
            'marginal',    count(*) FILTER (WHERE v.verdict = 'marginal'),
            'poor_fit',    count(*) FILTER (WHERE v.verdict = 'poor_fit'),
            'unreviewed',  count(*) FILTER (WHERE v.verdict IS NULL)
          ) AS verdict_obj
        FROM jobs j
        LEFT JOIN LATERAL (
          SELECT jr.verdict
          FROM judge_reviews jr
          WHERE jr.job_id = j.id
          ORDER BY jr.created_at DESC
          LIMIT 1
        ) v ON true
        WHERE j.is_hidden = false
          AND j.location_bucket IS NOT NULL
          AND COALESCE(j.passes_title_filter, true)
        GROUP BY j.location_bucket
      ) bv
    )
  )
  FROM jobs;
$function$;

CREATE OR REPLACE FUNCTION public.match_feed_count(p_triage text DEFAULT 'PASS'::text, p_min_score integer DEFAULT NULL::integer, p_location text DEFAULT NULL::text, p_track text DEFAULT NULL::text, p_title_only boolean DEFAULT NULL::boolean, p_company text DEFAULT NULL::text)
 RETURNS bigint
 LANGUAGE plpgsql
 STABLE
AS $function$
DECLARE
  _sql text;
  _count bigint;
BEGIN
  _sql := 'SELECT count(*) FROM jobs_match_eligible_v1 WHERE true';

  IF p_triage IS NOT NULL THEN
    _sql := _sql || format(' AND triage_verdict = %L', p_triage);
  END IF;
  IF p_min_score IS NOT NULL THEN
    _sql := _sql || format(' AND resume_fit_score >= %s', p_min_score);
  END IF;
  IF p_location IS NOT NULL THEN
    _sql := _sql || format(' AND location_bucket = %L', p_location);
  END IF;
  IF p_track IS NOT NULL THEN
    _sql := _sql || format(' AND search_track = %L', p_track);
  END IF;
  IF p_title_only IS NOT NULL THEN
    _sql := _sql || format(' AND passes_title_filter = %L', p_title_only);
  END IF;
  IF p_company IS NOT NULL THEN
    _sql := _sql || format(' AND company_name ILIKE %L', '%' || p_company || '%');
  END IF;

  EXECUTE _sql INTO _count;
  RETURN _count;
END;
$function$;

CREATE OR REPLACE FUNCTION public.match_feed_page(p_triage text DEFAULT 'PASS'::text, p_min_score integer DEFAULT NULL::integer, p_location text DEFAULT NULL::text, p_track text DEFAULT NULL::text, p_title_only boolean DEFAULT NULL::boolean, p_company text DEFAULT NULL::text, p_cursor_score integer DEFAULT NULL::integer, p_cursor_ts timestamp with time zone DEFAULT NULL::timestamp with time zone, p_cursor_id uuid DEFAULT NULL::uuid, p_snapshot_ts timestamp with time zone DEFAULT NULL::timestamp with time zone, p_limit integer DEFAULT 200)
 RETURNS SETOF jobs_match_eligible_v1
 LANGUAGE plpgsql
 STABLE
AS $function$
DECLARE
  _sql text;
BEGIN
  _sql := 'SELECT * FROM jobs_match_eligible_v1 WHERE true';

  IF p_triage IS NOT NULL THEN
    _sql := _sql || format(' AND triage_verdict = %L', p_triage);
  END IF;
  IF p_min_score IS NOT NULL THEN
    _sql := _sql || format(' AND resume_fit_score >= %s', p_min_score);
  END IF;
  IF p_location IS NOT NULL THEN
    _sql := _sql || format(' AND location_bucket = %L', p_location);
  END IF;
  IF p_track IS NOT NULL THEN
    _sql := _sql || format(' AND search_track = %L', p_track);
  END IF;
  IF p_title_only IS NOT NULL THEN
    _sql := _sql || format(' AND passes_title_filter = %L', p_title_only);
  END IF;
  IF p_company IS NOT NULL THEN
    _sql := _sql || format(' AND company_name ILIKE %L', '%' || p_company || '%');
  END IF;
  IF p_snapshot_ts IS NOT NULL THEN
    _sql := _sql || format(' AND updated_at <= %L::timestamptz', p_snapshot_ts);
  END IF;
  IF p_cursor_score IS NOT NULL THEN
    _sql := _sql || format(
      ' AND ROW(resume_fit_score, updated_at, id) < ROW(%s, %L::timestamptz, %L::uuid)',
      p_cursor_score, p_cursor_ts, p_cursor_id
    );
  END IF;

  _sql := _sql || ' ORDER BY resume_fit_score DESC, updated_at DESC, id DESC';
  _sql := _sql || format(' LIMIT %s', p_limit + 1);

  RETURN QUERY EXECUTE _sql;
END;
$function$;

-- =============================================================================
-- Triggers
-- =============================================================================

CREATE TRIGGER trg_application_set_fields
  BEFORE INSERT OR UPDATE ON applications
  FOR EACH ROW EXECUTE FUNCTION set_application_fields();

CREATE TRIGGER trg_application_stage_history
  BEFORE INSERT OR UPDATE ON applications
  FOR EACH ROW EXECUTE FUNCTION log_application_stage_history();

CREATE TRIGGER update_companies_updated_at
  BEFORE UPDATE ON companies
  FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_job_variants_updated_at
  BEFORE UPDATE ON job_variants
  FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER trg_set_triage_verdict
  BEFORE INSERT OR UPDATE ON jobs
  FOR EACH ROW EXECUTE FUNCTION set_triage_verdict_from_score();

CREATE TRIGGER update_jobs_updated_at
  BEFORE UPDATE ON jobs
  FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();