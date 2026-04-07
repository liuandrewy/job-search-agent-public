"""Unit tests for scripts/supabase_query.py."""

import pytest

import scripts.supabase_query as helper


class _Response:
    def __init__(self, *, ok=True, status_code=200, payload=None, text=""):
        self.ok = ok
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


def test_extract_project_ref_valid_url():
    assert (
        helper.extract_project_ref("https://your-project-ref.supabase.co")
        == "your-project-ref"
    )


def test_extract_project_ref_invalid_url():
    with pytest.raises(ValueError):
        helper.extract_project_ref("https://example.com")


def test_resolve_project_ref_from_supabase_url(monkeypatch):
    monkeypatch.delenv("SUPABASE_PROJECT_REF", raising=False)
    monkeypatch.setenv("SUPABASE_URL", "https://abcxyz.supabase.co")
    assert helper.resolve_project_ref(None) == "abcxyz"


def test_execute_query_posts_expected_payload(monkeypatch):
    captured = {}

    def fake_post(url, headers, json, timeout):
        captured["url"] = url
        captured["headers"] = headers
        captured["json"] = json
        captured["timeout"] = timeout
        return _Response(payload=[{"ok": True}])

    monkeypatch.setattr(helper.requests, "post", fake_post)

    result = helper.execute_query(
        "select 1 as ok",
        project_ref="proj123",
        access_token="token123",
        timeout_seconds=12,
    )

    assert result == [{"ok": True}]
    assert captured["url"] == "https://api.supabase.com/v1/projects/proj123/database/query"
    assert captured["json"] == {"query": "select 1 as ok"}
    assert captured["headers"]["Authorization"] == "Bearer token123"
    assert captured["timeout"] == 12


def test_execute_query_raises_on_http_error(monkeypatch):
    def fake_post(url, headers, json, timeout):
        return _Response(ok=False, status_code=401, payload={"error": "bad token"})

    monkeypatch.setattr(helper.requests, "post", fake_post)

    with pytest.raises(helper.SupabaseQueryError):
        helper.execute_query(
            "select 1",
            project_ref="proj123",
            access_token="bad",
        )
