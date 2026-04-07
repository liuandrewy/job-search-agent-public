"""File-based IPC for Path B hybrid architecture.

The Python orchestrator writes requests and polls for responses.
The parent Claude Code session reads requests and writes responses.
Atomic writes via tempfile + rename prevent partial reads.
"""

import json
import logging
import os
import tempfile
import time
from pathlib import Path

logger = logging.getLogger(__name__)

# IPC files live in _auto_apply/ subdirectory of project root
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
_AUTO_APPLY_DIR = _PROJECT_ROOT / '_auto_apply'
REQUEST_PATH = _AUTO_APPLY_DIR / 'v3_request.json'
RESPONSE_PATH = _AUTO_APPLY_DIR / 'v3_response.json'


def _atomic_write(path: Path, data: dict) -> None:
    """Write JSON atomically: write to temp file, then rename."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # Create temp file in same directory so rename is atomic (same filesystem)
    fd, tmp_path = tempfile.mkstemp(
        dir=str(path.parent), suffix='.tmp', prefix='.ipc_'
    )
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        # On Windows, os.rename fails if target exists — remove first
        if path.exists():
            path.unlink()
        os.rename(tmp_path, str(path))
    except Exception:
        # Clean up temp file on failure
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def write_request(request: dict) -> None:
    """Write IPC request and clear any stale response.

    The request dict should include an 'id' field for matching.
    Clears any leftover response file from a previous request cycle.
    """
    # Clear stale response first
    if RESPONSE_PATH.exists():
        try:
            RESPONSE_PATH.unlink()
            logger.debug('Cleared stale response file')
        except OSError:
            pass

    _atomic_write(REQUEST_PATH, request)
    logger.info('IPC request written: type=%s id=%s', request.get('type'), request.get('id'))


def poll_response(timeout_seconds: int = 300, interval: float = 2.0,
                   expected_id: str | None = None) -> dict:
    """Block until _v3_response.json appears. Returns parsed response.

    If expected_id is provided, discards stale responses with mismatched IDs.
    Raises TimeoutError after timeout_seconds.
    """
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if RESPONSE_PATH.exists():
            try:
                data = json.loads(RESPONSE_PATH.read_text(encoding='utf-8'))
                # Clean up: delete response file after reading
                RESPONSE_PATH.unlink(missing_ok=True)
                # Validate ID matches to prevent stale response pickup
                if expected_id and data.get('id') != expected_id:
                    print(f'  [IPC DEBUG] Discarding stale response: expected={expected_id} got={data.get("id")}', flush=True)
                    logger.warning(
                        'Discarding stale IPC response: expected=%s got=%s',
                        expected_id, data.get('id'),
                    )
                    continue
                print(f'  [IPC DEBUG] Response matched: id={data.get("id")} status={data.get("status", data.get("action", "?"))}', flush=True)
                logger.info('IPC response received: id=%s', data.get('id'))
                return data
            except (json.JSONDecodeError, OSError) as e:
                # File might be partially written — wait and retry
                logger.debug('Response file not ready: %s', e)
        time.sleep(interval)

    raise TimeoutError(
        f'No IPC response within {timeout_seconds}s (polled every {interval}s)'
    )


def read_request() -> dict | None:
    """Non-blocking read of _v3_request.json. Returns None if not present."""
    if not REQUEST_PATH.exists():
        return None
    try:
        return json.loads(REQUEST_PATH.read_text(encoding='utf-8'))
    except (json.JSONDecodeError, OSError) as e:
        logger.debug('Could not read request file: %s', e)
        return None


def write_response(response: dict) -> None:
    """Write IPC response and delete request file."""
    _atomic_write(RESPONSE_PATH, response)
    # Delete request file to signal completion
    if REQUEST_PATH.exists():
        try:
            REQUEST_PATH.unlink()
        except OSError:
            pass
    logger.info('IPC response written: id=%s', response.get('id'))


def cleanup() -> None:
    """Delete both IPC files. Safe to call even if files don't exist."""
    for path in (REQUEST_PATH, RESPONSE_PATH):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    logger.debug('IPC files cleaned up')
