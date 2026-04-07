"""Unit tests for src.apply.ipc (file-based IPC for Path B hybrid)."""

import json
import threading
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from src.apply.ipc import (
    REQUEST_PATH,
    RESPONSE_PATH,
    _atomic_write,
    cleanup,
    poll_response,
    read_request,
    write_request,
    write_response,
)


@pytest.fixture(autouse=True)
def _clean_ipc_files():
    """Ensure IPC files are cleaned up before and after each test."""
    cleanup()
    yield
    cleanup()


# ---------------------------------------------------------------------------
# _atomic_write
# ---------------------------------------------------------------------------


class TestAtomicWrite:
    """Test atomic write using project root (tmp_path has permission issues on Windows)."""

    _TEST_FILE = REQUEST_PATH.parent / "_test_atomic_write.json"

    @pytest.fixture(autouse=True)
    def _cleanup_test_file(self):
        yield
        self._TEST_FILE.unlink(missing_ok=True)

    def test_writes_valid_json(self):
        _atomic_write(self._TEST_FILE, {"key": "value"})
        data = json.loads(self._TEST_FILE.read_text(encoding="utf-8"))
        assert data == {"key": "value"}

    def test_overwrites_existing_file(self):
        _atomic_write(self._TEST_FILE, {"first": True})
        _atomic_write(self._TEST_FILE, {"second": True})
        data = json.loads(self._TEST_FILE.read_text(encoding="utf-8"))
        assert data == {"second": True}

    def test_unicode_content(self):
        _atomic_write(self._TEST_FILE, {"name": "André"})
        data = json.loads(self._TEST_FILE.read_text(encoding="utf-8"))
        assert data["name"] == "André"


# ---------------------------------------------------------------------------
# write_request / read_request round-trip
# ---------------------------------------------------------------------------


class TestWriteReadRequest:
    def test_round_trip(self):
        req = {"id": "req_001", "type": "review", "job": {"company": "Acme"}}
        write_request(req)
        result = read_request()
        assert result == req

    def test_read_request_when_no_file(self):
        assert read_request() is None

    def test_clears_stale_response_on_new_request(self):
        """write_request should delete any leftover response file."""
        RESPONSE_PATH.write_text('{"stale": true}', encoding="utf-8")
        write_request({"id": "req_002", "type": "confirm"})
        assert not RESPONSE_PATH.exists()

    def test_request_has_correct_content(self):
        req = {
            "id": "review_3",
            "type": "review",
            "fields": [{"idx": 1, "label": "Name", "value": "Andrew"}],
        }
        write_request(req)
        raw = json.loads(REQUEST_PATH.read_text(encoding="utf-8"))
        assert raw["id"] == "review_3"
        assert raw["fields"][0]["label"] == "Name"


# ---------------------------------------------------------------------------
# write_response
# ---------------------------------------------------------------------------


class TestWriteResponse:
    def test_write_response_and_delete_request(self):
        # Simulate orchestrator wrote a request
        REQUEST_PATH.write_text('{"id": "req_001"}', encoding="utf-8")
        write_response({"id": "req_001", "approved": True})
        # Response file should exist
        data = json.loads(RESPONSE_PATH.read_text(encoding="utf-8"))
        assert data["approved"] is True
        # Request file should be deleted
        assert not REQUEST_PATH.exists()

    def test_write_response_without_request_file(self):
        """Should not fail even if request file doesn't exist."""
        write_response({"id": "req_002", "approved": False})
        data = json.loads(RESPONSE_PATH.read_text(encoding="utf-8"))
        assert data["approved"] is False


# ---------------------------------------------------------------------------
# poll_response
# ---------------------------------------------------------------------------


class TestPollResponse:
    def test_immediate_response(self):
        """Response file already exists when polling starts."""
        RESPONSE_PATH.write_text(
            json.dumps({"id": "req_001", "approved": True}), encoding="utf-8"
        )
        result = poll_response(timeout_seconds=5, interval=0.1)
        assert result["approved"] is True
        # Response file should be cleaned up after reading
        assert not RESPONSE_PATH.exists()

    def test_delayed_response(self):
        """Response file appears after a short delay."""
        def _write_after_delay():
            time.sleep(0.3)
            _atomic_write(RESPONSE_PATH, {"id": "req_002", "approved": True})

        t = threading.Thread(target=_write_after_delay, daemon=True)
        t.start()
        result = poll_response(timeout_seconds=5, interval=0.1)
        assert result["approved"] is True
        t.join(timeout=2)

    def test_timeout_raises(self):
        """No response file → TimeoutError."""
        with pytest.raises(TimeoutError, match="No IPC response within"):
            poll_response(timeout_seconds=0.3, interval=0.1)

    def test_returns_correct_data(self):
        resp = {
            "id": "req_003",
            "approved": False,
            "field_edits": {"8": "No"},
            "action": "skip",
        }
        _atomic_write(RESPONSE_PATH, resp)
        result = poll_response(timeout_seconds=5, interval=0.1)
        assert result["field_edits"] == {"8": "No"}
        assert result["action"] == "skip"


# ---------------------------------------------------------------------------
# cleanup
# ---------------------------------------------------------------------------


class TestCleanup:
    def test_cleanup_removes_both_files(self):
        REQUEST_PATH.write_text("{}", encoding="utf-8")
        RESPONSE_PATH.write_text("{}", encoding="utf-8")
        cleanup()
        assert not REQUEST_PATH.exists()
        assert not RESPONSE_PATH.exists()

    def test_cleanup_when_no_files(self):
        """Should not raise even if neither file exists."""
        cleanup()  # no error

    def test_cleanup_partial(self):
        """Only one file exists."""
        REQUEST_PATH.write_text("{}", encoding="utf-8")
        cleanup()
        assert not REQUEST_PATH.exists()
        assert not RESPONSE_PATH.exists()


# ---------------------------------------------------------------------------
# Full round-trip (orchestrator → parent → orchestrator)
# ---------------------------------------------------------------------------


class TestFullRoundTrip:
    def test_orchestrator_to_parent_to_orchestrator(self):
        """Simulate the full IPC cycle."""
        # 1. Orchestrator writes request
        write_request({
            "id": "review_1",
            "type": "review",
            "job": {"company": "TestCo", "title": "Ops Lead"},
        })

        # 2. Parent reads request
        req = read_request()
        assert req is not None
        assert req["type"] == "review"

        # 3. Parent writes response (which also deletes request)
        write_response({
            "id": "review_1",
            "approved": True,
            "field_edits": {},
            "action": "proceed",
        })

        # 4. Orchestrator polls and gets response
        # Response was already written, so poll returns immediately
        result = poll_response(timeout_seconds=5, interval=0.1)
        assert result["approved"] is True
        assert result["action"] == "proceed"

        # 5. Both files should be cleaned up
        assert not REQUEST_PATH.exists()
        assert not RESPONSE_PATH.exists()

    def test_sequential_requests(self):
        """Two consecutive request-response cycles."""
        for i in range(2):
            write_request({"id": f"req_{i}", "type": "confirm"})
            req = read_request()
            assert req["id"] == f"req_{i}"
            write_response({"id": f"req_{i}", "approved": True})
            result = poll_response(timeout_seconds=5, interval=0.1)
            assert result["id"] == f"req_{i}"
