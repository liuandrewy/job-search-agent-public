# Migration Status

Track which migrations have been applied to the Supabase production database.

| # | File | Description | Status | Date Run |
|---|------|-------------|--------|----------|
| 001 | `001_add_enriched_fields.sql` | Add department, posted_at, employment_type, is_remote to raw_jobs & jobs | **RUN** | 2026-02-05 |
| 002a | `002_add_salary_team.sql` | Add salary_min/max/currency/text, team to jobs & raw_jobs | **RUN** | pre-2026-02-05 |
| 002b | `002_normalize_source_values.sql` | Rename source values (greenhouse -> greenhouse_api, etc.) | **RUN** | pre-2026-02-05 |
| 003 | `003_add_enrichment.sql` | Add description_full, enriched_at to jobs | **RUN** | pre-2026-02-05 |
| 004 | `004_job_profile.sql` | Create job_profile table | **RUN** | pre-2026-02-05 |
| 005 | `005_job_profile_v2.sql` | Add background, target_criteria, exclusion_criteria to job_profile | **RUN** | pre-2026-02-05 |
| A | `migration_analytics.sql` | Add source_stats to pipeline_runs, is_seen to jobs | **RUN** | pre-2026-02-05 |
| CRM | `../dashboard/scripts/crm_migration.sql` | Create applications, activity_log, gmail tables; add application_id to jobs | **RUN** | pre-2026-02-05 |
| 006 | `006_varchar_to_text.sql` | Convert VARCHAR(255) columns to TEXT (companies, raw_jobs, jobs, pipeline_errors) | **RUN** | 2026-02-05 |
| 007 | `007_drop_redundant_indexes.sql` | Drop idx_jobs_canonical_url (redundant with UNIQUE constraint) | PENDING | - |
| 008 | `008_fix_varchar_and_schema_cache.sql` | Convert jobs.team & raw_jobs.team to TEXT; refresh PostgREST schema cache | **RUN** | 2026-02-06 |
| 030 | `030_match_feed_unification.sql` | Canonical match-feed view + keyset indexes for Resume/JD pages | **RUN** | 2026-03-05 |
| 031 | `031_dedupe_identity_phase_a.sql` | Add company_aliases/job_variants/dedupe_decisions + jobs identity columns for Phase A instrumentation | **RUN** | 2026-03-05 |
| 032 | `032_fix_stringified_jd_requirements.sql` | Normalize legacy stringified `jobs.jd_requirements` values back to JSONB arrays | PENDING | - |
| 033 | `033_www_canonical_merge_and_trimmed_title_dedupe.sql` | Reconcile historical www/non-www canonical URLs and add trimmed title/company dedupe SQL lookup | **RUN** | 2026-03-06 |
| 034 | `034_greenhouse_host_alias_merge.sql` | Reconcile Greenhouse host aliases (job-boards(.eu) -> boards), merge duplicate rows, and add alias guardrail unique index | **RUN** | 2026-03-06 |
| 035 | `035_lever_ashby_casefold_merge.sql` | Reconcile Lever/Ashby case/www URL variants, merge duplicates, and add casefold guardrail unique index | **RUN** | 2026-03-06 |

## How to verify

Run this query in the Supabase SQL Editor to check which columns/tables exist:

```sql
-- Check columns on jobs table
SELECT column_name, data_type
FROM information_schema.columns
WHERE table_schema = 'public' AND table_name = 'jobs'
ORDER BY ordinal_position;

-- Check columns on raw_jobs table
SELECT column_name, data_type
FROM information_schema.columns
WHERE table_schema = 'public' AND table_name = 'raw_jobs'
ORDER BY ordinal_position;

-- Check columns on pipeline_runs table
SELECT column_name, data_type
FROM information_schema.columns
WHERE table_schema = 'public' AND table_name = 'pipeline_runs'
ORDER BY ordinal_position;

-- Check if CRM/analytics tables exist
SELECT table_name
FROM information_schema.tables
WHERE table_schema = 'public'
ORDER BY table_name;
```

## Cheat sheet: what to look for per migration

- **002a ran?** -> jobs has `salary_min`, `salary_text`, `team`
- **002b ran?** -> `SELECT DISTINCT source FROM jobs;` shows `_api` suffixes
- **003 ran?** -> jobs has `description_full`, `enriched_at`
- **004 ran?** -> `job_profile` table exists
- **005 ran?** -> job_profile has `background`, `target_criteria`
- **A ran?** -> pipeline_runs has `source_stats`; jobs has `is_seen`
- **CRM ran?** -> `applications` table exists; jobs has `application_id`
