"""LLM client for auto-apply using Claude Code CLI.

Uses `claude -p` (print mode) which runs on the user's Claude Code
subscription — no API credits needed. Each call spawns a subprocess,
gets a text response, and parses JSON from it.
"""

import json
import logging
import os
import re
import subprocess
import time

logger = logging.getLogger(__name__)

# Model name mapping for claude CLI --model flag
MODEL_MAP = {
    'sonnet': 'sonnet',
    'haiku': 'haiku',
    'opus': 'opus',
    # Also accept full model IDs and map them
    'claude-sonnet-4-20250514': 'sonnet',
    'claude-haiku-4-5-20251001': 'haiku',
    'claude-opus-4-20250115': 'opus',
}


def _extract_json(text: str) -> dict:
    """Extract JSON from raw LLM text, handling markdown code blocks."""
    # Strip markdown code fences if present
    m = re.search(r"```(?:json)?\s*\n?(.*?)\n?\s*```", text, re.DOTALL)
    if m:
        text = m.group(1)
    return json.loads(text.strip())


def call_llm(
    system: str,
    user_message: str,
    model: str = "sonnet",
    max_tokens: int = 500,
    temperature: float = 0.0,
) -> dict:
    """Call Claude CLI in print mode, parse JSON response, retry once on failure.

    Uses `claude -p` which runs on the user's subscription (no API credits).

    Returns parsed JSON dict.
    Raises ValueError on persistent failure (two consecutive errors).
    """
    cli_model = MODEL_MAP.get(model, model)
    last_error: Exception | None = None

    # Build the full prompt: system instructions + user message
    # Piped via stdin to avoid Windows command-line length limits (~8191 chars)
    full_prompt = f"{system}\n\n---\n\n{user_message}"

    # Strip ANTHROPIC_API_KEY from subprocess env so `claude` CLI uses the
    # user's subscription auth instead of the (possibly empty) API key.
    env = os.environ.copy()
    env.pop('ANTHROPIC_API_KEY', None)

    for attempt in range(2):
        t0 = time.time()
        try:
            result = subprocess.run(
                ['claude', '-p', '-', '--model', cli_model],
                input=full_prompt,
                capture_output=True,
                text=True,
                timeout=120,
                env=env,
                encoding='utf-8',
                errors='replace',
            )
            latency = time.time() - t0

            if result.returncode != 0:
                stderr = result.stderr.strip()[:500]
                stdout = result.stdout.strip()[:500]
                logger.warning("claude CLI stderr: %s", stderr)
                logger.warning("claude CLI stdout: %s", stdout)
                raise RuntimeError(
                    f"claude CLI exited {result.returncode}: "
                    f"stderr={stderr!r} stdout={stdout!r}"
                )

            response_text = result.stdout.strip()
            if not response_text:
                raise RuntimeError("claude CLI returned empty response")

            logger.info(
                "LLM call: model=%s latency=%.2fs chars=%d",
                cli_model, latency, len(response_text),
            )

            return _extract_json(response_text)

        except subprocess.TimeoutExpired:
            latency = time.time() - t0
            logger.warning(
                "LLM CLI timeout (attempt %d): %.2fs", attempt + 1, latency
            )
            last_error = TimeoutError(f"claude CLI timed out after {latency:.0f}s")
        except (json.JSONDecodeError, IndexError, KeyError) as exc:
            latency = time.time() - t0
            logger.warning(
                "LLM JSON parse error (attempt %d): %s (%.2fs)",
                attempt + 1, exc, latency,
            )
            last_error = exc
        except (RuntimeError, OSError) as exc:
            latency = time.time() - t0
            logger.warning(
                "LLM CLI error (attempt %d): %s (%.2fs)",
                attempt + 1, exc, latency,
            )
            last_error = exc

    raise ValueError(f"LLM call failed after 2 attempts: {last_error}")


def call_llm_text(
    system: str,
    user_message: str,
    model: str = "sonnet",
    max_tokens: int = 1000,
    temperature: float = 0.0,
) -> str:
    """Call Claude CLI in print mode, return raw text response (no JSON parsing).

    Useful for essay drafts where the response IS the text, not JSON-wrapped.
    Retries once on CLI failure.

    Returns raw text string.
    Raises ValueError on persistent failure (two consecutive errors).
    """
    cli_model = MODEL_MAP.get(model, model)
    last_error: Exception | None = None

    full_prompt = f"{system}\n\n---\n\n{user_message}" if system else user_message

    env = os.environ.copy()
    env.pop('ANTHROPIC_API_KEY', None)

    for attempt in range(2):
        t0 = time.time()
        try:
            result = subprocess.run(
                ['claude', '-p', '-', '--model', cli_model],
                input=full_prompt,
                capture_output=True,
                text=True,
                timeout=120,
                env=env,
                encoding='utf-8',
                errors='replace',
            )
            latency = time.time() - t0

            if result.returncode != 0:
                stderr = result.stderr.strip()[:500]
                stdout = result.stdout.strip()[:500]
                logger.warning("claude CLI stderr: %s", stderr)
                logger.warning("claude CLI stdout: %s", stdout)
                raise RuntimeError(
                    f"claude CLI exited {result.returncode}: "
                    f"stderr={stderr!r} stdout={stdout!r}"
                )

            response_text = result.stdout.strip()
            if not response_text:
                raise RuntimeError("claude CLI returned empty response")

            logger.info(
                "LLM text call: model=%s latency=%.2fs chars=%d",
                cli_model, latency, len(response_text),
            )

            return response_text

        except subprocess.TimeoutExpired:
            latency = time.time() - t0
            logger.warning(
                "LLM CLI timeout (attempt %d): %.2fs", attempt + 1, latency
            )
            last_error = TimeoutError(f"claude CLI timed out after {latency:.0f}s")
        except (RuntimeError, OSError) as exc:
            latency = time.time() - t0
            logger.warning(
                "LLM CLI error (attempt %d): %s (%.2fs)",
                attempt + 1, exc, latency,
            )
            last_error = exc

    raise ValueError(f"LLM text call failed after 2 attempts: {last_error}")
