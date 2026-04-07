"""Canonical 'gradeable job' filter — single source of truth.

A job is gradeable/judgeable if ALL of:
  1. triage_verdict = 'PASS'
  2. passes_title_filter = true
  3. description_full IS NOT NULL  (has a JD)
  4. duplicate_of IS NULL           (not a dupe)
  5. is_hidden = false              (not hidden)
"""


def apply_gradeable_filters(query):
    """Apply the canonical gradeable predicates to a PostgREST query builder.

    Usage:
        query = db.table('jobs').select('id, title, ...')
        query = apply_gradeable_filters(query)
        result = query.execute()
    """
    return (
        query
        .eq('triage_verdict', 'PASS')
        .eq('passes_title_filter', True)
        .eq('is_hidden', False)
        .is_('duplicate_of', 'null')
        .not_.is_('description_full', 'null')
    )
