"""Unit tests for the canonical company dedup system.

Tests:
- normalize_company_name() from merge script
- pick_canonical() winner selection
- batch_resolve_company_ids() canonical chain resolution
- resolve_company_id() canonical chain following
- upsert_company() auto-linking to canonical
- AMBIGUOUS_NAMES skip list
"""

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch, call

import pytest

# Make scripts importable
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.company_dedup_merge import (
    normalize_company_name,
    pick_canonical,
    AMBIGUOUS_NAMES,
)


# ── Fixtures ──────────────────────────────────────────────────────────────────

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
    r.count = len(data)
    return r


# ═══════════════════════════════════════════════════════════════════════════════
# normalize_company_name
# ═══════════════════════════════════════════════════════════════════════════════

class TestNormalizeCompanyName:
    def test_case_folding(self):
        assert normalize_company_name("AeroVect") == "aerovect"

    def test_hyphen_to_space(self):
        assert normalize_company_name("canvas-medical") == "canvas medical"

    def test_underscore_to_space(self):
        assert normalize_company_name("my_company") == "my company"

    def test_strip_inc(self):
        assert normalize_company_name("Acme Inc") == "acme"

    def test_strip_llc(self):
        assert normalize_company_name("Foo LLC") == "foo"

    def test_strip_technologies(self):
        assert normalize_company_name("Saronic Technologies") == "saronic"

    def test_strip_technology(self):
        assert normalize_company_name("Moment Technology") == "moment"

    def test_special_chars_removed(self):
        assert normalize_company_name("Jerry.ai") == "jerryai"

    def test_trailing_spaces(self):
        assert normalize_company_name("Runway ") == "runway"

    def test_multiple_spaces_collapsed(self):
        assert normalize_company_name("Flock  Safety") == "flock safety"

    def test_empty_string(self):
        assert normalize_company_name("") == ""

    def test_url_encoded_chars(self):
        # "Flock%20Safety" -> special chars removed -> "flock20safety"
        # This won't match "flock safety" which is correct — they need different tokens
        result = normalize_company_name("Flock%20Safety")
        assert "flock" in result

    def test_combined_normalization(self):
        assert normalize_company_name("Canvas-Medical Inc") == "canvas medical"


# ═══════════════════════════════════════════════════════════════════════════════
# pick_canonical
# ═══════════════════════════════════════════════════════════════════════════════

class TestPickCanonical:
    def test_most_jobs_wins(self):
        companies = [
            {"id": "a", "name": "Foo", "is_active": True},
            {"id": "b", "name": "Foo", "is_active": True},
        ]
        job_counts = {"a": 5, "b": 20}
        canonical, donors = pick_canonical(companies, job_counts)
        assert canonical["id"] == "b"
        assert len(donors) == 1
        assert donors[0]["id"] == "a"

    def test_active_preferred_on_tie(self):
        companies = [
            {"id": "a", "name": "Foo", "is_active": False},
            {"id": "b", "name": "Foo", "is_active": True},
        ]
        job_counts = {"a": 0, "b": 0}
        canonical, donors = pick_canonical(companies, job_counts)
        assert canonical["id"] == "b"

    def test_clean_name_preferred_on_tie(self):
        companies = [
            {"id": "a", "name": "Runway ", "is_active": True},  # trailing space
            {"id": "b", "name": "Runway", "is_active": True},
        ]
        job_counts = {"a": 0, "b": 0}
        canonical, donors = pick_canonical(companies, job_counts)
        assert canonical["id"] == "b"

    def test_jobs_override_active(self):
        companies = [
            {"id": "a", "name": "Foo", "is_active": False},
            {"id": "b", "name": "Foo", "is_active": True},
        ]
        job_counts = {"a": 100, "b": 1}
        canonical, donors = pick_canonical(companies, job_counts)
        assert canonical["id"] == "a"

    def test_three_way_group(self):
        companies = [
            {"id": "a", "name": "SailPoint", "is_active": True},
            {"id": "b", "name": "Sailpoint", "is_active": True},
            {"id": "c", "name": "SailPoint", "is_active": False},
        ]
        job_counts = {"a": 18, "b": 11, "c": 1}
        canonical, donors = pick_canonical(companies, job_counts)
        assert canonical["id"] == "a"
        assert len(donors) == 2


# ═══════════════════════════════════════════════════════════════════════════════
# AMBIGUOUS_NAMES
# ═══════════════════════════════════════════════════════════════════════════════

class TestAmbiguousNames:
    def test_known_ambiguous_entries(self):
        for name in ["atlas", "relay", "remote", "super", "titan", "augment"]:
            assert name in AMBIGUOUS_NAMES, f"{name} should be in AMBIGUOUS_NAMES"

    def test_known_non_ambiguous(self):
        for name in ["attentive", "disney", "saronic", "motive", "kalshi"]:
            assert name not in AMBIGUOUS_NAMES, f"{name} should NOT be in AMBIGUOUS_NAMES"


# ═══════════════════════════════════════════════════════════════════════════════
# batch_resolve_company_ids — canonical chain resolution
# ═══════════════════════════════════════════════════════════════════════════════

class TestBatchResolveCanonicalChain:
    def test_alias_resolves_to_canonical(self, sut):
        instance, mock_client = sut
        canonical_id = "canon-111"
        alias_id = "alias-222"

        pages = [
            [
                {"id": canonical_id, "name": "Attentive", "ats_token": "attentive-lever",
                 "canonical_company_id": None},
                {"id": alias_id, "name": "Attentive", "ats_token": "attentive-gh",
                 "canonical_company_id": canonical_id},
            ]
        ]

        call_count = {"i": 0}

        def table(name):
            t = MagicMock()
            def select(*a):
                s = MagicMock()
                def range_fn(start, end):
                    r = MagicMock()
                    idx = call_count["i"]
                    call_count["i"] += 1
                    if idx == 0:
                        r.execute.return_value = _resp(pages[0])
                    else:
                        r.execute.return_value = _resp([])
                    return r
                s.range = range_fn
                return s
            t.select = select
            return t

        mock_client.table = table

        lookup = instance.batch_resolve_company_ids()

        # Alias token should resolve to canonical ID
        assert lookup["by_token"]["attentive-gh"] == canonical_id
        assert lookup["by_token"]["attentive-lever"] == canonical_id

        # Canonical name should be from the canonical company
        assert lookup["canonical_name_by_token"]["attentive-gh"] == "Attentive"
        assert lookup["canonical_name_by_id"][canonical_id] == "Attentive"

    def test_non_alias_resolves_to_self(self, sut):
        instance, mock_client = sut
        company_id = "standalone-123"

        pages = [
            [{"id": company_id, "name": "Acme Corp", "ats_token": "acme",
              "canonical_company_id": None}]
        ]

        call_count = {"i": 0}

        def table(name):
            t = MagicMock()
            def select(*a):
                s = MagicMock()
                def range_fn(start, end):
                    r = MagicMock()
                    idx = call_count["i"]
                    call_count["i"] += 1
                    if idx == 0:
                        r.execute.return_value = _resp(pages[0])
                    else:
                        r.execute.return_value = _resp([])
                    return r
                s.range = range_fn
                return s
            t.select = select
            return t

        mock_client.table = table

        lookup = instance.batch_resolve_company_ids()
        assert lookup["by_token"]["acme"] == company_id
        assert lookup["canonical_name_by_id"][company_id] == "Acme Corp"


# ═══════════════════════════════════════════════════════════════════════════════
# resolve_company_id — follows canonical chain
# ═══════════════════════════════════════════════════════════════════════════════

class TestResolveCompanyIdCanonical:
    def test_follows_canonical_via_token(self, sut):
        instance, mock_client = sut
        canonical_id = "canon-aaa"
        alias_id = "alias-bbb"

        def table(name):
            t = MagicMock()
            def select(*a):
                s = MagicMock()
                def eq(field, val):
                    q = MagicMock()
                    def limit(n):
                        lq = MagicMock()
                        if field == "ats_token" and val == "attentive-gh":
                            lq.execute.return_value = _resp([{
                                "id": alias_id,
                                "name": "Attentive",
                                "canonical_company_id": canonical_id,
                            }])
                        elif field == "id" and val == canonical_id:
                            lq.execute.return_value = _resp([{
                                "name": "Attentive (Canonical)",
                            }])
                        else:
                            lq.execute.return_value = _resp([])
                        return lq
                    q.limit = limit
                    return q
                s.eq = eq
                return s
            t.select = select
            return t

        mock_client.table = table

        cid, cname = instance.resolve_company_id({"company_token": "attentive-gh"})
        assert cid == canonical_id
        assert cname == "Attentive (Canonical)"

    def test_no_canonical_returns_self(self, sut):
        instance, mock_client = sut
        company_id = "standalone-123"

        def table(name):
            t = MagicMock()
            def select(*a):
                s = MagicMock()
                def eq(field, val):
                    q = MagicMock()
                    def limit(n):
                        lq = MagicMock()
                        if field == "ats_token" and val == "acme":
                            lq.execute.return_value = _resp([{
                                "id": company_id,
                                "name": "Acme",
                                "canonical_company_id": None,
                            }])
                        else:
                            lq.execute.return_value = _resp([])
                        return lq
                    q.limit = limit
                    return q
                s.eq = eq
                return s
            t.select = select
            return t

        mock_client.table = table

        cid, cname = instance.resolve_company_id({"company_token": "acme"})
        assert cid == company_id
        assert cname == "Acme"

    def test_follows_canonical_via_name(self, sut):
        instance, mock_client = sut
        canonical_id = "canon-xyz"
        alias_id = "alias-xyz"

        def table(name):
            t = MagicMock()
            def select(*a):
                s = MagicMock()
                def eq(field, val):
                    q = MagicMock()
                    def limit(n):
                        lq = MagicMock()
                        if field == "id" and val == canonical_id:
                            lq.execute.return_value = _resp([{"name": "Canon Name"}])
                        else:
                            lq.execute.return_value = _resp([])
                        return lq
                    q.limit = limit
                    return q
                s.eq = eq

                def ilike(field, val):
                    q = MagicMock()
                    def limit(n):
                        lq = MagicMock()
                        lq.execute.return_value = _resp([{
                            "id": alias_id,
                            "name": "Alias Name",
                            "canonical_company_id": canonical_id,
                        }])
                        return lq
                    q.limit = limit
                    return q
                s.ilike = ilike
                return s
            t.select = select
            return t

        mock_client.table = table

        # No company_token, only company_name -> falls through to name match
        cid, cname = instance.resolve_company_id({"company_name": "Alias Name"})
        assert cid == canonical_id
        assert cname == "Canon Name"

    def test_explicit_company_id_passthrough(self, sut):
        instance, mock_client = sut
        cid, cname = instance.resolve_company_id({"company_id": "explicit-id"})
        assert cid == "explicit-id"
        assert cname is None

    def test_no_match_returns_none(self, sut):
        instance, mock_client = sut

        def table(name):
            t = MagicMock()
            def select(*a):
                s = MagicMock()
                def eq(field, val):
                    q = MagicMock()
                    def limit(n):
                        lq = MagicMock()
                        lq.execute.return_value = _resp([])
                        return lq
                    q.limit = limit
                    return q
                s.eq = eq
                def ilike(field, val):
                    q = MagicMock()
                    def limit(n):
                        lq = MagicMock()
                        lq.execute.return_value = _resp([])
                        return lq
                    q.limit = limit
                    return q
                s.ilike = ilike
                return s
            t.select = select
            return t

        mock_client.table = table

        cid, cname = instance.resolve_company_id(
            {"company_token": "nope", "company_name": "Nonexistent"}
        )
        assert cid is None
        assert cname is None


# ═══════════════════════════════════════════════════════════════════════════════
# upsert_company — auto-linking to canonical
# ═══════════════════════════════════════════════════════════════════════════════

class TestUpsertCompanyAutoLink:
    def test_new_company_auto_links_to_canonical(self, sut):
        instance, mock_client = sut
        canonical_id = "existing-canon"

        calls = {}

        def table(name):
            t = MagicMock()
            def select(*a):
                s = MagicMock()
                def eq(field, val):
                    q = MagicMock()
                    def eq2(field2, val2):
                        q2 = MagicMock()
                        def limit(n):
                            lq = MagicMock()
                            # First call: check existing (provider, token) -> not found
                            lq.execute.return_value = _resp([])
                            return lq
                        q2.limit = limit
                        return q2
                    q.eq = eq2
                    return q

                def ilike(field, val):
                    q = MagicMock()
                    def is_(field2, val2):
                        q2 = MagicMock()
                        def limit(n):
                            lq = MagicMock()
                            # Name match found -> return canonical
                            lq.execute.return_value = _resp([{"id": canonical_id}])
                            return lq
                        q2.limit = limit
                        return q2
                    q.is_ = is_
                    return q
                s.eq = eq
                s.ilike = ilike
                return s

            def upsert(data, on_conflict=None):
                calls['upsert_data'] = data
                return MagicMock(execute=MagicMock(return_value=_resp([data])))

            t.select = select
            t.upsert = upsert
            return t

        mock_client.table = table

        result = instance.upsert_company({
            "name": "Attentive",
            "ats_provider": "ashby",
            "ats_token": "attentive-new",
        })

        # Should have set canonical_company_id
        assert calls['upsert_data']['canonical_company_id'] == canonical_id

    def test_existing_company_no_auto_link(self, sut):
        instance, mock_client = sut

        calls = {}

        def table(name):
            t = MagicMock()
            def select(*a):
                s = MagicMock()
                def eq(field, val):
                    q = MagicMock()
                    def eq2(field2, val2):
                        q2 = MagicMock()
                        def limit(n):
                            lq = MagicMock()
                            # Existing (provider, token) found
                            lq.execute.return_value = _resp([{"id": "existing-id"}])
                            return lq
                        q2.limit = limit
                        return q2
                    q.eq = eq2
                    return q
                s.eq = eq
                return s

            def upsert(data, on_conflict=None):
                calls['upsert_data'] = data
                return MagicMock(execute=MagicMock(return_value=_resp([data])))

            t.select = select
            t.upsert = upsert
            return t

        mock_client.table = table

        result = instance.upsert_company({
            "name": "Attentive",
            "ats_provider": "lever",
            "ats_token": "attentive",
        })

        # Should NOT have canonical_company_id (existing company, just update)
        assert 'canonical_company_id' not in calls['upsert_data']
