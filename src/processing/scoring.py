"""Job scoring/classification module.

DEPRECATED: This module is deprecated. Job scoring is now handled by the
Claude Code resume matching algorithm (see prompts/resume_match.md).
The fit_category field (high/medium/low/exclude) is superseded by
resume_fit_score (1-10 scale).

Legacy code kept for reference but no longer called by the pipeline.
"""

from typing import Dict, List
import traceback

from src.llm.client import score_jobs_batch, normalize_category
from src.storage.supabase_client import SupabaseClient
from src.utils.logging_config import get_logger
from src.utils.source_parameters import get_param

logger = get_logger(__name__)

# Maximum jobs per batch
BATCH_SIZE = int(get_param('scoring', 'batch_size', default=20))


def score_unscored_jobs_in_db(run_id: str) -> dict:
    """
    Fetch and score all jobs in DB without fit_category using batch scoring.

    Uses batch LLM calls for efficiency - scores up to BATCH_SIZE jobs per call.

    Args:
        run_id: Pipeline run ID for error logging

    Returns:
        Dict with scoring stats:
        {
            'total_scored': 24,
            'high': 3,
            'medium': 7,
            'low': 8,
            'exclude': 6,
            'errors': 0
        }
    """
    db = SupabaseClient()
    scoring_stats = {
        'total_scored': 0,
        'high': 0,
        'medium': 0,
        'low': 0,
        'exclude': 0,
        'errors': 0,
    }

    # Fetch all unscored jobs - Gemini Flash 2.0 is fast enough to handle them all
    unscored = db.get_unscored_jobs()

    if not unscored:
        logger.info("No unscored jobs found in database")
        return scoring_stats

    logger.info(f"Found {len(unscored)} unscored jobs to score")

    # Process in batches
    for batch_start in range(0, len(unscored), BATCH_SIZE):
        batch = unscored[batch_start:batch_start + BATCH_SIZE]
        batch_num = batch_start // BATCH_SIZE + 1
        total_batches = (len(unscored) + BATCH_SIZE - 1) // BATCH_SIZE

        logger.info(f"Scoring batch {batch_num}/{total_batches}: {len(batch)} jobs")

        try:
            # Call batch scoring
            results = score_jobs_batch(batch)

            # Map results back to jobs and update DB
            for result in results:
                idx = result.get('index', 0) - 1  # Convert 1-indexed to 0-indexed
                if 0 <= idx < len(batch):
                    job = batch[idx]
                    category = normalize_category(result.get('category', 'LOW_FIT'))
                    reasoning = result.get('reasoning', '')

                    try:
                        db.update_job_score(
                            job_id=job['id'],
                            fit_category=category,
                            fit_reasoning=reasoning[:1000]  # Truncate long reasoning
                        )
                        scoring_stats['total_scored'] += 1
                        if category in scoring_stats:
                            scoring_stats[category] += 1
                    except Exception as e:
                        logger.error(f"Failed to update score for job {job['id']}: {e}")
                        scoring_stats['errors'] += 1
                        db.log_pipeline_error(
                            run_id=run_id,
                            source='scoring',
                            identifier=job.get('id', 'unknown'),
                            error_type='db_update_error',
                            message=str(e),
                            stack_trace=traceback.format_exc()
                        )

            logger.info(f"Batch {batch_num} complete: scored {len(results)} jobs")

        except Exception as e:
            logger.error(f"Batch {batch_num} scoring failed: {e}")
            scoring_stats['errors'] += 1
            db.log_pipeline_error(
                run_id=run_id,
                source='scoring',
                identifier=f'batch_{batch_num}',
                error_type='batch_scoring_error',
                message=str(e),
                stack_trace=traceback.format_exc()
            )
            # Continue with next batch - don't let one failure block everything

    logger.info(f"Scoring complete: {scoring_stats['total_scored']}/{len(unscored)} jobs scored")
    return scoring_stats
