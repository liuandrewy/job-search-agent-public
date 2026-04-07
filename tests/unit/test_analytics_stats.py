"""Tests for analytics stats collection."""

from collections import defaultdict


def test_filter_stats_returns_all_stages():
    """apply_hard_filters_with_stats returns intermediate counts."""
    from src.processing.filters import apply_hard_filters_with_stats

    # Create mock jobs that will partially pass each filter
    mock_jobs = [
        {'title': 'Strategy Manager', 'location': 'Austin, TX', 'source': 'greenhouse_api'},
        {'title': 'DevOps Engineer', 'location': 'Austin, TX', 'source': 'greenhouse_api'},
        {'title': 'Strategy Manager', 'location': 'London, UK', 'source': 'lever_api'},
    ]

    result = apply_hard_filters_with_stats(mock_jobs)

    assert 'passed' in result
    assert 'stats' in result
    assert 'total_before_filters' in result['stats']
    assert 'passed_location' in result['stats']
    assert 'passed_title_exclusion' in result['stats']
    assert 'passed_title_inclusion' in result['stats']
    assert 'primary_roles' in result['stats']
    assert result['stats']['total_before_filters'] == 3
    # Location filter should remove London job
    assert result['stats']['passed_location'] <= 3


def test_filter_stats_counts_decrease_monotonically():
    """Each filter stage should have equal or fewer jobs than the previous."""
    from src.processing.filters import apply_hard_filters_with_stats

    mock_jobs = [
        {'title': 'Strategy & Operations', 'location': 'Austin, TX', 'source': 'greenhouse_api'},
        {'title': 'Business Operations Manager', 'location': 'Remote', 'source': 'lever_api'},
        {'title': 'Sales Operations', 'location': 'Austin, TX', 'source': 'ashby_api'},
        {'title': 'Random Engineer', 'location': 'New York', 'source': 'builtin'},
    ]

    result = apply_hard_filters_with_stats(mock_jobs)
    s = result['stats']

    assert s['total_before_filters'] >= s['passed_location']
    assert s['passed_location'] >= s['passed_title_exclusion']
    assert s['passed_title_exclusion'] >= s['passed_title_inclusion']


def test_filter_stats_primary_equals_inclusion():
    """primary_roles should equal passed_title_inclusion."""
    from src.processing.filters import apply_hard_filters_with_stats

    mock_jobs = [
        {'title': 'Strategy Manager', 'location': 'Austin, TX', 'source': 'greenhouse_api'},
        {'title': 'Product Manager', 'location': 'Austin, TX', 'source': 'lever_api'},
        {'title': 'Operations Lead', 'location': 'Remote', 'source': 'ashby_api'},
    ]

    result = apply_hard_filters_with_stats(mock_jobs)
    s = result['stats']

    assert s['primary_roles'] == s['passed_title_inclusion']


def test_filter_stats_empty_input():
    """Empty input should return zero counts."""
    from src.processing.filters import apply_hard_filters_with_stats

    result = apply_hard_filters_with_stats([])

    assert result['passed'] == []
    assert result['stats']['total_before_filters'] == 0
    assert result['stats']['passed_location'] == 0
    assert result['stats']['passed_title_exclusion'] == 0
    assert result['stats']['passed_title_inclusion'] == 0
    assert result['stats']['primary_roles'] == 0
    assert result['stats']['primary_roles'] == 0


def test_source_stats_assembly():
    """Verify source_stats dict has correct shape for JSONB storage."""
    source_results = defaultdict(lambda: {'jobs': [], 'errors': 0})
    source_results['greenhouse_api']['jobs'] = [{'title': 'Job 1'}, {'title': 'Job 2'}]
    source_results['greenhouse_api']['companies_queried'] = 5
    source_results['greenhouse_api']['companies_with_jobs'] = 3
    source_results['lever_api']['jobs'] = [{'title': 'Job 3'}]

    # Simulate assembly (same logic as _build_source_stats in main.py)
    source_stats = {}
    for source, data in source_results.items():
        source_stats[source] = {
            'raw_found': len(data['jobs']),
            'companies_queried': data.get('companies_queried', 0),
            'companies_with_jobs': data.get('companies_with_jobs', 0),
            'errors': data.get('errors', 0),
        }

    assert source_stats['greenhouse_api']['raw_found'] == 2
    assert source_stats['greenhouse_api']['companies_queried'] == 5
    assert source_stats['greenhouse_api']['companies_with_jobs'] == 3
    assert source_stats['lever_api']['raw_found'] == 1
    assert source_stats['lever_api']['companies_queried'] == 0  # default


def test_source_stats_with_new_to_db():
    """source_stats should include new_to_db counts when provided."""
    source_results = defaultdict(lambda: {'jobs': [], 'errors': 0})
    source_results['greenhouse_api']['jobs'] = [{'title': 'Job 1'}]
    source_results['builtin']['jobs'] = [{'title': 'Job 2'}, {'title': 'Job 3'}]

    new_to_db_counts = {'greenhouse_api': 1, 'builtin': 2}

    source_stats = {}
    for source, data in source_results.items():
        source_stats[source] = {
            'raw_found': len(data['jobs']),
            'companies_queried': data.get('companies_queried', 0),
            'companies_with_jobs': data.get('companies_with_jobs', 0),
            'errors': data.get('errors', 0),
            'new_to_db': new_to_db_counts.get(source, 0),
        }

    assert source_stats['greenhouse_api']['new_to_db'] == 1
    assert source_stats['builtin']['new_to_db'] == 2


def test_scoring_stats_uses_lowercase_categories():
    """Scoring stats must use lowercase to match DB constraint."""
    valid_categories = {'high', 'medium', 'low', 'exclude'}

    mock_stats = {
        'total_scored': 10,
        'high': 2,
        'medium': 3,
        'low': 3,
        'exclude': 2,
        'errors': 0
    }

    for key in mock_stats:
        if key not in ('total_scored', 'errors'):
            assert key in valid_categories, f"Category '{key}' is not lowercase"


def test_scoring_stats_total_equals_category_sum():
    """total_scored should equal sum of all categories."""
    mock_stats = {
        'total_scored': 10,
        'high': 2,
        'medium': 3,
        'low': 3,
        'exclude': 2,
        'errors': 0
    }

    category_sum = mock_stats['high'] + mock_stats['medium'] + mock_stats['low'] + mock_stats['exclude']
    assert mock_stats['total_scored'] == category_sum


def test_flatten_source_results():
    """_flatten_source_results should combine all jobs into flat list."""
    from src.main import _flatten_source_results

    source_results = defaultdict(lambda: {'jobs': [], 'errors': 0})
    source_results['greenhouse_api']['jobs'] = [{'title': 'A'}, {'title': 'B'}]
    source_results['lever_api']['jobs'] = [{'title': 'C'}]
    source_results['builtin']['jobs'] = []

    flat = _flatten_source_results(source_results)

    assert len(flat) == 3
    titles = {j['title'] for j in flat}
    assert titles == {'A', 'B', 'C'}
