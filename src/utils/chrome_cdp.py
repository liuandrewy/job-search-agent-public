"""Shared Chrome CDP (Chrome DevTools Protocol) launcher.

Launches a dedicated Chrome instance with a separate "JobSearchBot"
user-data-dir that reliably binds the remote debugging port.  Chrome
is launched fully detached (survives Python exit).

Used by both Wellfound and Indeed scrapers.
"""

import os
import subprocess
import time
import urllib.request
from typing import Optional

from .logging_config import get_logger

logger = get_logger(__name__)

CDP_PORT = 9222

# Dedicated user-data-dir — separate from Chrome's real "User Data" dir.
# Chrome refuses to bind the debug port when launched with the real profile
# dir because the existing broker process intercepts the launch.
BOT_DIR = os.path.join(
    os.environ.get('LOCALAPPDATA', ''), 'Google', 'Chrome', 'JobSearchBot'
)

CHROME_PATHS = [
    os.path.expandvars(r'%ProgramFiles%\Google\Chrome\Application\chrome.exe'),
    os.path.expandvars(r'%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe'),
    os.path.expandvars(r'%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe'),
]


def find_chrome() -> Optional[str]:
    """Find Chrome executable on the system."""
    for path in CHROME_PATHS:
        if os.path.exists(path):
            return path
    return None


def is_cdp_ready(port: int = CDP_PORT) -> bool:
    """Check if Chrome is reachable on the debug port."""
    try:
        urllib.request.urlopen(
            f'http://127.0.0.1:{port}/json/version', timeout=2
        )
        return True
    except Exception:
        return False


def ensure_chrome_cdp(port: int = CDP_PORT) -> str:
    """Ensure Chrome is running with CDP enabled.  Returns the CDP endpoint URL.

    If Chrome is already debuggable on the port, returns immediately.
    Otherwise launches a new Chrome instance with a dedicated JobSearchBot
    user-data-dir so the debug port binds reliably.  The process is fully
    detached and survives Python exit.
    """
    if is_cdp_ready(port):
        logger.info("Chrome already running with CDP on port %d", port)
        return f'http://127.0.0.1:{port}'

    chrome_path = find_chrome()
    if not chrome_path:
        raise RuntimeError("Chrome not found. Install Google Chrome.")

    logger.info("Launching Chrome with CDP (port %d, profile JobSearchBot)...", port)

    args = [
        chrome_path,
        f'--remote-debugging-port={port}',
        '--remote-allow-origins=*',
        f'--user-data-dir={BOT_DIR}',
        '--no-first-run',
        '--no-default-browser-check',
        # Prevent Chrome from throttling background tabs
        '--disable-background-timer-throttling',
        '--disable-backgrounding-occluded-windows',
        '--disable-renderer-backgrounding',
        # Anti-bot: hide automation signals
        '--disable-blink-features=AutomationControlled',
        # Reduce noise: no crash reports, no phishing checks, no domain pings
        '--disable-hang-monitor',
        '--disable-client-side-phishing-detection',
        '--disable-domain-reliability',
        '--disable-component-update',
        'about:blank',
    ]

    # Launch as fully independent process (survives Python exit)
    CREATE_NEW_PROCESS_GROUP = 0x00000200
    DETACHED_PROCESS = 0x00000008
    subprocess.Popen(
        args,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS,
    )

    # Wait for CDP to become available
    for i in range(20):
        time.sleep(1)
        if is_cdp_ready(port):
            logger.info("Chrome CDP ready on port %d (took %ds)", port, i + 1)
            return f'http://127.0.0.1:{port}'

    raise RuntimeError(
        f"Chrome failed to start with CDP on port {port}. "
        f"Try manually: \"{chrome_path}\" --remote-debugging-port={port} "
        f"--remote-allow-origins=* --user-data-dir=\"{BOT_DIR}\""
    )
