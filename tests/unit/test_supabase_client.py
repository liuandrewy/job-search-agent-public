"""Unit tests for SupabaseClient.link_run_raw_to_canonical.

Tests the function that fetches a run's raw_jobs, resolves canonical URLs
via batched .in_() queries, and batch-inserts links to job_sources.
"""

from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Lightweight stand-in for SupabaseClient
# ---------------------------------------------------------------------------

@pytest.fixture
def sut():
    """Return (SupabaseClient instance, mock_supabase_client)."""
    mock_client = MagicMock()

    with patch('src.storage.supabase_client.get_client', return_value=mock_client):
        from src.storage.supabase_client import SupabaseClient
        instance = SupabaseClient()

    yield instance, mock_client


def _resp(data):
    """Create a fake Supabase API response."""
    r = MagicMock()
    r.data = data
    return r


def _wire(mock_client, *, all_jobs, raw_pages):
    """
    Wire up mock_client.table() so that chained queries on
    'jobs', 'raw_jobs', and 'job_sources' behave like the real API.

    all_jobs:   list[dict] - flat list of ALL canonical job rows (queried via .in_())
    raw_pages:  list[list[dict]] - each inner list is one page of raw_jobs rows
    """
    raw_idx = {"i": 0}

    def table(name):
        t = MagicMock()

        if name == "jobs":
            # New pattern: .select('id, canonical_url').in_('canonical_url', batch).execute()
            def _select(*a):
                sel = MagicMock()

                def _in_(field, url_batch):
                    in_q = MagicMock()
                    # Filter all_jobs to those whose canonical_url is in the batch
                    matched = [j for j in all_jobs if j.get('canonical_url') in url_batch]
                    in_q.execute.return_value = _resp(matched)
                    return in_q

                sel.in_ = _in_
                return sel

            t.select = _select

        elif name == "raw_jobs":
            # .select(...).eq('run_id', ...).order('id').range(offset, end).execute()
            def _select(*a):
                sel = MagicMock()

                def _eq(field, value):
                    eq = MagicMock()

                    def _range(start, end):
                        rng = MagicMock()
                        i = raw_idx["i"]
                        if i < len(raw_pages):
                            rng.execute.return_value = _resp(raw_pages[i])
                            raw_idx["i"] += 1
                        else:
                            rng.execute.return_value = _resp([])
                        return rng

                    def _order(*args, **kwargs):
                        ord_q = MagicMock()
                        ord_q.range = _range
                        return ord_q

                    eq.order = _order
                    eq.range = _range
                    return eq

                sel.eq = _eq
                return sel

            t.select = _select

        elif name == "job_sources":
            t.upsert.return_value.execute.return_value = _resp([])

        return t

    mock_client.table = MagicMock(side_effect=table)


# ---- Tests ----------------------------------------------------------------

class TestLinkRunRawToCanonical:

    def test_basic_linking(self, sut):
        """Matches raw jobs to canonical jobs via normalized URL."""
        client, mc = sut
        _wire(mc,
              all_jobs=[
                  {"id": "j1", "canonical_url": "https://boards.greenhouse.io/acme/jobs/123"},
                  {"id": "j2", "canonical_url": "https://jobs.lever.co/stripe/abc"},
              ],
              raw_pages=[[
                  {"id": "r1", "apply_url": "https://boards.greenhouse.io/acme/jobs/123?utm_source=google"},
                  {"id": "r2", "apply_url": "https://jobs.lever.co/stripe/abc?lever-source=linkedin"},
                  {"id": "r3", "apply_url": "https://example.com/no-match"},
              ]])

        assert client.link_run_raw_to_canonical("run-1") == 2
        mc.table.assert_any_call("job_sources")

    def test_no_raw_jobs_returns_zero(self, sut):
        client, mc = sut
        _wire(mc,
              all_jobs=[{"id": "j1", "canonical_url": "https://example.com/a"}],
              raw_pages=[[]])

        assert client.link_run_raw_to_canonical("run-1") == 0

    def test_skips_missing_apply_url(self, sut):
        client, mc = sut
        _wire(mc,
              all_jobs=[{"id": "j1", "canonical_url": "https://example.com/ok"}],
              raw_pages=[[
                  {"id": "r1", "apply_url": None},
                  {"id": "r2", "apply_url": ""},
                  {"id": "r3", "apply_url": "https://example.com/ok"},
              ]])

        # None and empty string skipped, only r3 matches
        assert client.link_run_raw_to_canonical("run-1") == 1

    def test_many_unique_urls_batched(self, sut):
        """URLs are looked up in batches of 200 via .in_()."""
        client, mc = sut
        # 350 unique URLs -> should result in 2 .in_() batches (200 + 150)
        all_jobs = [{"id": f"j{i}", "canonical_url": f"https://x.com/{i}"} for i in range(350)]
        raws = [{"id": f"r{i}", "apply_url": f"https://x.com/{i}"} for i in range(350)]

        _wire(mc, all_jobs=all_jobs, raw_pages=[raws])

        assert client.link_run_raw_to_canonical("run-1") == 350

    def test_pagination_of_raw_jobs(self, sut):
        """Handles >1000 raw jobs via multiple pages."""
        client, mc = sut
        raw_page1 = [{"id": f"r{i}", "apply_url": "https://x.com/nope"} for i in range(1000)]
        raw_page2 = [{"id": "r-match", "apply_url": "https://x.com/yes"}]

        _wire(mc,
              all_jobs=[{"id": "j1", "canonical_url": "https://x.com/yes"}],
              raw_pages=[raw_page1, raw_page2])

        assert client.link_run_raw_to_canonical("run-1") == 1

    def test_batch_insert_splitting(self, sut):
        """Links are inserted in batches of 500."""
        client, mc = sut
        jobs = [{"id": f"j{i}", "canonical_url": f"https://x.com/{i}"} for i in range(700)]
        raws = [{"id": f"r{i}", "apply_url": f"https://x.com/{i}"} for i in range(700)]

        _wire(mc, all_jobs=jobs, raw_pages=[raws])

        assert client.link_run_raw_to_canonical("run-1") == 700

        source_calls = [c for c in mc.table.call_args_list if c[0][0] == "job_sources"]
        assert len(source_calls) == 2  # ceil(700/500) = 2

    def test_dedupes_duplicate_link_pairs(self, sut):
        """Duplicate (raw_job_id, job_id) pairs should be collapsed before upsert."""
        client, mc = sut
        _wire(mc,
              all_jobs=[{"id": "j1", "canonical_url": "https://x.com/1"}],
              raw_pages=[[
                  {"id": "r1", "apply_url": "https://x.com/1"},
              ], [
                  {"id": "r1", "apply_url": "https://x.com/1"},
              ]])

        assert client.link_run_raw_to_canonical("run-1") == 1

    def test_url_normalization(self, sut):
        """Tracking params and http->https are handled."""
        client, mc = sut
        _wire(mc,
              all_jobs=[{"id": "j1", "canonical_url": "https://boards.greenhouse.io/acme/jobs/1"}],
              raw_pages=[[
                  {"id": "r1", "apply_url": "http://boards.greenhouse.io/acme/jobs/1?gh_jid=9&utm_source=indeed"},
              ]])

        assert client.link_run_raw_to_canonical("run-1") == 1

    def test_no_matches(self, sut):
        """Returns 0 when URLs don't match."""
        client, mc = sut
        _wire(mc,
              all_jobs=[{"id": "j1", "canonical_url": "https://a.com/1"}],
              raw_pages=[[
                  {"id": "r1", "apply_url": "https://b.com/2"},
                  {"id": "r2", "apply_url": "https://c.com/3"},
              ]])

        assert client.link_run_raw_to_canonical("run-1") == 0
