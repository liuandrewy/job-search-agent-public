"""Processing modules for deduplication and filtering jobs.

Note: scoring module is deprecated. See prompts/resume_match.md for the
current resume matching approach.
"""

from .deduplication import (
    deduplicate_jobs,
    get_source_authority,
    merge_job_records,
)
from .scoring import (
    score_unscored_jobs_in_db,
)
from .filters import (
    apply_hard_filters_with_stats,
    filter_by_location,
    filter_by_title_exclusion,
    filter_by_title_inclusion,
    is_valid_location,
    has_excluded_substring,
    has_included_substring,
    get_role_tier,
)

__all__ = [
    # Deduplication
    'deduplicate_jobs',
    'get_source_authority',
    'merge_job_records',
    # Scoring
    'score_unscored_jobs_in_db',
    # Filters
    'apply_hard_filters_with_stats',
    'filter_by_location',
    'filter_by_title_exclusion',
    'filter_by_title_inclusion',
    'is_valid_location',
    'has_excluded_substring',
    'has_included_substring',
    'get_role_tier',
]
