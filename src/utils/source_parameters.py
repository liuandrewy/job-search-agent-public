"""Source parameters reader module.

Reads configuration parameters from the source_parameters table in Supabase.
Provides a cached, fault-tolerant interface that never crashes the pipeline.
"""

import json
import logging
import time
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

# In-memory cache: {source: {'data': {key: value}, 'fetched_at': float}}
_cache: Dict[str, Dict] = {}

# Cache TTL in seconds
_CACHE_TTL = 300  # 5 minutes


def get_param(source: str, key: str, default=None) -> Any:
    """
    Read a parameter from source_parameters table.

    - Caches all params for a source on first access (5 min TTL)
    - Returns `default` if not found or on any DB error (never crashes)
    - Logs warning when falling back to default

    Args:
        source: Source name (e.g., 'builtin', 'indeed', 'global_filters')
        key: Parameter key (e.g., 'enabled', 'max_pages')
        default: Default value to return if not found or on error

    Returns:
        The parameter value from DB, or default
    """
    try:
        now = time.time()

        # Check if cache is valid
        if source in _cache:
            entry = _cache[source]
            if now - entry['fetched_at'] < _CACHE_TTL:
                if key in entry['data']:
                    return entry['data'][key]
                # Key not in cached data for this source
                logger.debug(f"Parameter {source}.{key} not in DB, using default")
                return default

        # Fetch all params for this source
        _fetch_source_params(source)

        # Try again from cache
        if source in _cache and key in _cache[source]['data']:
            return _cache[source]['data'][key]

        return default

    except Exception as e:
        logger.warning(f"Error reading param {source}.{key}, using default: {e}")
        return default


def clear_cache():
    """Clear the in-memory parameter cache."""
    _cache.clear()


def _fetch_source_params(source: str) -> None:
    """
    Fetch all parameters for a source from the database and cache them.

    Args:
        source: Source name to fetch parameters for
    """
    try:
        from src.storage.supabase_client import SupabaseClient
        db = SupabaseClient()
        result = db.client.table('source_parameters').select(
            'parameter_key, parameter_value'
        ).eq('source', source).execute()

        data = {}
        if result.data:
            for row in result.data:
                val = row['parameter_value']
                # Fix double-serialized JSONB: the seed script wrapped values
                # in json.dumps() before insert, so ints/bools/lists are stored
                # as JSON strings (e.g. "15", "true", "[...]"). Parse them back.
                if isinstance(val, str):
                    try:
                        val = json.loads(val)
                    except (json.JSONDecodeError, ValueError):
                        pass  # Genuine strings like "Austin, TX" stay as-is
                data[row['parameter_key']] = val

        _cache[source] = {
            'data': data,
            'fetched_at': time.time(),
        }

    except Exception as e:
        logger.warning(f"Failed to fetch source_parameters for '{source}': {e}")
        # Cache empty result to avoid repeated failed queries within TTL
        _cache[source] = {
            'data': {},
            'fetched_at': time.time(),
        }
