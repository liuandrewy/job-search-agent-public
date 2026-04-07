#!/usr/bin/env python3
"""Clean up temporary/intermediate files left by pipeline scripts and Claude agents.

Usage:
    py scripts/cleanup_temp.py              # preview what would be deleted
    py scripts/cleanup_temp.py --execute    # actually delete
    py scripts/cleanup_temp.py --pattern '_kimi_*'  # only clean one pattern
"""

import argparse
import glob
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Every glob pattern that matches temp/intermediate files created by our processes.
# Grouped by the process that creates them.
TEMP_PATTERNS = [
    # --- resume_triage.md (Claude agents) ---
    '_tmp_triage_batch_*.json',
    '_tmp_opus_triage_batch_*_results.json',
    '_tmp_opus_triage_results.json',
    '_tmp_unscored_jobs.json',
    '_tmp_haiku_sanitation_updates.json',
    '_tmp_opus_batch_*.json',

    # --- jd_batch_grade.md / jd_grade_helper.py (Claude agents) ---
    '_tmp_grade_*.json',
    '_tmp_grade_batch_*.json',
    '_tmp_grade.py',
    '_tmp_jd_extract_*.json',
    'tmp_jd_batch_checkpoint.json',

    # --- kimi_sequential_grade.py / kimi_prepare_worker_splits.py ---
    '_kimi_sequential_results*.json',
    '_kimi_worker_*_ids.json',
    '_kimi_worker_*.log',
    '_kimi_worker_*.err.log',
    '_kimi_worker_*.out.log',
    '_kimi_unscored_ids.json',
    '_kimi_400_ids.json',
    '_kimi_batch_ids.json',
    '_kimi_batch_results.json',
    '_kimi_remaining_ids*.json',
    '_kimi_timing_experiment.json',

    # --- kimi_judge.py ---
    '_kimi_judge_results.json',
    '_kimi_judge_checkpoint.json',
    '_kimi_judge_output.log',

    # --- backfill_company_ats.py ---
    '_ats_backfill_checkpoint.json',
    '_ats_probe_results.json',

    # --- fuzzy_dedup_merge.py ---
    '_fuzzy_dedup_results.json',
    '_fuzzy_merge_log*.json',
    '_fuzzy_merge_plan*.json',

    # --- ad-hoc / hiring manager discovery ---
    '_hm_batch_input.json',
    '_sanitation_report.txt',

    # --- ad-hoc one-off Claude temp scripts ---
    '_tmp_*.py',
    '_tmp_*.txt',
    '_tmp_*.json',

    # --- ad-hoc triage temp scripts ---
    '_tmp_triage_*.py',
    '_tmp_triage_*.json',
    '_tmp_score*.json',
    '_tmp_fetch_*.txt',
    '_tmp_extract_*.py',
    '_tmp_extract_*.json',

    # --- Claude agent tmp_ files (no leading underscore) ---
    'tmp_job_*.txt',
    'tmp_agent*_*.py',
    'tmp_batch_*.txt',
    'tmp_batch_*.py',
    'tmp_score_*.py',
    'tmp_write_*.py',
    'tmp_bulk_score*.py',
    'tmp_final_bulk.py',
    'tmp_session_scores.py',
    'tmp_view_batch.py',
    'tmp_read_jobs.py',
    'tmp_*_desc*.txt',
    'tmp_priority_email.html',
    'tmp_batch_scorer.py',

    # --- catch-all tmp_ files (Claude agent leftovers) ---
    'tmp_*.py',
    'tmp_*.txt',
    'tmp_*.html',

    # --- Claude agent scoring scripts (no prefix) ---
    'write_scores_*.py',
    'score_*.py',
    'score_batch*.py',
    'score_chunk_*.py',
    'batch_*.json',
    'agent*_scores.py',
    'bulk_score*.py',
    'final_bulk_score.py',
    'grade_*.py',
    'extract_*.py',
    'verify_scores_*.py',
    'update_batch_*.py',
    'update_script_data.json',
    'fetch_jobs.py',
    'validate_all.py',
    'validate_step1.py',
    'summary_report.py',
    'test_endpoints.py',
    'test_write.py',
    'test_report.json',
    'dashboard_test.py',
    'discovery_austin_sprint.py',
    '*_jobs.json',
    'failed_enrichments.json',
    'matches_comparison.json',
    'output.txt',
    'salary_extraction_log.txt',
    'score.py',

    # --- discovery pipeline output ---
    '_discovery_results.json',
    '_indeed_cdp_results.json',

    # --- ad-hoc underscore-prefixed scripts/data ---
    '_ai_pm_email_top_picks.py',
    '_company_lookup.json',
    '_sprint_insert.py',
    '_wait_and_email.py',

    # --- email drafts ---
    'email_*.html',

    # --- debug screenshots, logs, and exports ---
    'enrichment.log',
    '*-debug.png',
    '*-fixed.png',
    '*_debug.png',
    'resume-match-*.png',
    'companies_export.csv',
    'nul',
]

# Subdirectory patterns (path relative to PROJECT_ROOT)
SUBDIR_PATTERNS = [
    # --- Playwright MCP console logs ---
    '.playwright-mcp/console-*.log',

    # --- experiment/grading artifacts ---
    'artifacts/**/*.log',
]


def find_temp_files(patterns=None, root=None):
    """Find all temp files matching patterns. Returns sorted list of absolute paths."""
    root = root or PROJECT_ROOT
    use_patterns = patterns or (TEMP_PATTERNS + SUBDIR_PATTERNS)
    found = set()
    for pattern in use_patterns:
        for path in glob.glob(str(root / pattern)):
            if os.path.isfile(path):
                found.add(path)
    return sorted(found)


def cleanup_temp_files(patterns=None, root=None, dry_run=True):
    """Delete temp files. Returns (deleted, skipped, errors) counts."""
    files = find_temp_files(patterns=patterns, root=root)
    deleted = 0
    errors = 0

    for fpath in files:
        rel = os.path.relpath(fpath, root or PROJECT_ROOT)
        if dry_run:
            print(f"  would delete: {rel}")
        else:
            try:
                os.remove(fpath)
                deleted += 1
            except OSError as e:
                print(f"  ERROR deleting {rel}: {e}", file=sys.stderr)
                errors += 1

    return len(files) if dry_run else deleted, errors


def main():
    parser = argparse.ArgumentParser(description='Clean up temporary pipeline files')
    parser.add_argument('--execute', action='store_true', help='Actually delete files (default: dry run)')
    parser.add_argument('--pattern', type=str, help='Only clean files matching this glob pattern')
    args = parser.parse_args()

    patterns = [args.pattern] if args.pattern else None
    dry_run = not args.execute

    if dry_run:
        print('=== DRY RUN (pass --execute to delete) ===\n')

    count, errors = cleanup_temp_files(patterns=patterns, dry_run=dry_run)

    if dry_run:
        print(f'\n{count} file(s) would be deleted')
    else:
        print(f'\nDeleted {count} file(s), {errors} error(s)')


if __name__ == '__main__':
    main()
