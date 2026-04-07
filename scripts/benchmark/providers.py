"""
Multi-model LLM client abstraction for benchmarking.

Supports Claude (Anthropic), Gemini (Google AI Studio via OpenAI-compat),
and OpenAI models through a unified interface.
"""

import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

# Load .env from project root
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
load_dotenv(_PROJECT_ROOT / ".env")


@dataclass
class LLMResult:
    content: str
    usage: dict  # {prompt_tokens, completion_tokens, total_tokens}
    latency_ms: int
    model: str


class EmptyResponseError(Exception):
    """Raised when an LLM returns an empty response with 0 completion tokens."""
    pass


class LLMProvider:
    """Base class for LLM providers."""

    def __init__(self, name: str, model_id: str):
        self.name = name
        self.model_id = model_id

    def complete(
        self,
        system: str,
        user: str,
        json_mode: bool = False,
        temperature: float = 0.3,
        max_tokens: int = 2048,
    ) -> LLMResult:
        raise NotImplementedError

    def _retry_with_backoff(self, fn, max_retries: int = 3):
        """Execute fn with exponential backoff on rate-limit errors.

        Retries on HTTP 429 (rate limit) and 529/503 (overloaded) errors.
        Backoff schedule: 2s, 4s, 8s.
        """
        last_exc = None
        for attempt in range(max_retries + 1):
            try:
                return fn()
            except Exception as exc:
                last_exc = exc
                # Check if it's a rate-limit or overloaded error worth retrying
                status = getattr(exc, "status_code", None) or getattr(
                    exc, "status", None
                )
                is_retryable = status in (429, 503, 529)
                # Also check by exception type name for broader compatibility
                exc_name = type(exc).__name__.lower()
                if not is_retryable:
                    is_retryable = (
                        "ratelimit" in exc_name
                        or "overloaded" in exc_name
                        or isinstance(exc, EmptyResponseError)
                    )

                if not is_retryable or attempt == max_retries:
                    raise last_exc
                sleep_seconds = 2 ** (attempt + 1)  # 2, 4, 8
                time.sleep(sleep_seconds)
        raise last_exc  # should not reach here


class ClaudeProvider(LLMProvider):
    """Anthropic Claude provider using the anthropic SDK."""

    def __init__(self, name: str, model_id: str):
        super().__init__(name, model_id)
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if not api_key:
            raise ValueError(
                "ANTHROPIC_API_KEY is not set. "
                "Add it to your .env file or export it as an environment variable."
            )
        import anthropic

        self._client = anthropic.Anthropic(api_key=api_key)

    def complete(
        self,
        system: str,
        user: str,
        json_mode: bool = False,
        temperature: float = 0.3,
        max_tokens: int = 2048,
    ) -> LLMResult:
        effective_system = system
        if json_mode:
            effective_system = system.rstrip() + "\n\nReturn ONLY valid JSON."

        def _call():
            return self._client.messages.create(
                model=self.model_id,
                max_tokens=max_tokens,
                temperature=temperature,
                system=effective_system,
                messages=[{"role": "user", "content": user}],
            )

        t0 = time.perf_counter()
        response = self._retry_with_backoff(_call)
        latency_ms = int((time.perf_counter() - t0) * 1000)

        content = ""
        for block in response.content:
            if block.type == "text":
                content += block.text

        usage = {
            "prompt_tokens": response.usage.input_tokens,
            "completion_tokens": response.usage.output_tokens,
            "total_tokens": response.usage.input_tokens
            + response.usage.output_tokens,
        }

        return LLMResult(
            content=content,
            usage=usage,
            latency_ms=latency_ms,
            model=response.model,
        )


class GeminiProvider(LLMProvider):
    """Google Gemini provider via the OpenAI-compatible endpoint."""

    def __init__(self, name: str, model_id: str):
        super().__init__(name, model_id)
        api_key = os.environ.get("LLM_API_KEY")
        if not api_key:
            raise ValueError(
                "LLM_API_KEY is not set. "
                "Add your Google AI Studio key to .env or export it."
            )
        from openai import OpenAI

        self._client = OpenAI(
            api_key=api_key,
            base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        )

    def complete(
        self,
        system: str,
        user: str,
        json_mode: bool = False,
        temperature: float = 0.3,
        max_tokens: int = 2048,
    ) -> LLMResult:
        kwargs = {
            "model": self.model_id,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}

        def _call():
            response = self._client.chat.completions.create(**kwargs)
            content = response.choices[0].message.content or ""
            u = response.usage
            completion_tokens = u.completion_tokens if u else 0
            # Guard against empty responses (Gemini 2.5 Pro sometimes returns
            # 0 completion tokens with empty content)
            if not content.strip() and completion_tokens == 0:
                prompt_tokens = u.prompt_tokens if u else 0
                raise EmptyResponseError(
                    f"{self.name} returned empty response "
                    f"(0 completion tokens, {prompt_tokens} prompt tokens). "
                    f"Model: {response.model or self.model_id}"
                )
            return response

        t0 = time.perf_counter()
        response = self._retry_with_backoff(_call)
        latency_ms = int((time.perf_counter() - t0) * 1000)

        content = response.choices[0].message.content or ""
        u = response.usage
        usage = {
            "prompt_tokens": u.prompt_tokens if u else 0,
            "completion_tokens": u.completion_tokens if u else 0,
            "total_tokens": u.total_tokens if u else 0,
        }

        return LLMResult(
            content=content,
            usage=usage,
            latency_ms=latency_ms,
            model=response.model or self.model_id,
        )


class OpenAIProvider(LLMProvider):
    """OpenAI provider using the openai SDK."""

    def __init__(self, name: str, model_id: str):
        super().__init__(name, model_id)
        api_key = os.environ.get("OPENAI_API_KEY")
        if not api_key:
            raise ValueError(
                "OPENAI_API_KEY is not set. "
                "Add it to your .env file or export it as an environment variable."
            )
        from openai import OpenAI

        self._client = OpenAI(api_key=api_key)

    def complete(
        self,
        system: str,
        user: str,
        json_mode: bool = False,
        temperature: float = 0.3,
        max_tokens: int = 2048,
    ) -> LLMResult:
        is_gpt5 = self.model_id.startswith("gpt-5")
        # GPT-5 family requires max_completion_tokens and only supports temperature=1
        token_key = "max_completion_tokens" if is_gpt5 else "max_tokens"
        kwargs = {
            "model": self.model_id,
            token_key: max_tokens,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        if not is_gpt5:
            kwargs["temperature"] = temperature
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}

        def _call():
            return self._client.chat.completions.create(**kwargs)

        t0 = time.perf_counter()
        response = self._retry_with_backoff(_call)
        latency_ms = int((time.perf_counter() - t0) * 1000)

        content = response.choices[0].message.content or ""
        u = response.usage
        usage = {
            "prompt_tokens": u.prompt_tokens if u else 0,
            "completion_tokens": u.completion_tokens if u else 0,
            "total_tokens": u.total_tokens if u else 0,
        }

        return LLMResult(
            content=content,
            usage=usage,
            latency_ms=latency_ms,
            model=response.model or self.model_id,
        )


# ---------------------------------------------------------------------------
# Provider registry and factory
# ---------------------------------------------------------------------------

PROVIDER_REGISTRY = {
    "claude-opus": ("ClaudeProvider", "claude-opus-4-6"),
    "claude-sonnet": ("ClaudeProvider", "claude-sonnet-4-5-20250929"),
    "gemini-flash": ("GeminiProvider", "gemini-2.0-flash"),
    "gemini-pro": ("GeminiProvider", "gemini-2.5-pro"),
    "gpt-5-nano": ("OpenAIProvider", "gpt-5-nano"),
    "gpt-5-mini": ("OpenAIProvider", "gpt-5-mini"),
}

_PROVIDER_CLASSES = {
    "ClaudeProvider": ClaudeProvider,
    "GeminiProvider": GeminiProvider,
    "OpenAIProvider": OpenAIProvider,
}

# Maps provider class name -> env var needed
_PROVIDER_ENV_KEYS = {
    "ClaudeProvider": "ANTHROPIC_API_KEY",
    "GeminiProvider": "LLM_API_KEY",
    "OpenAIProvider": "OPENAI_API_KEY",
}


def get_provider(name: str) -> LLMProvider:
    """Get a provider by short name. Raises ValueError if unknown."""
    if name not in PROVIDER_REGISTRY:
        available = ", ".join(sorted(PROVIDER_REGISTRY.keys()))
        raise ValueError(
            f"Unknown provider '{name}'. Available: {available}"
        )
    class_name, model_id = PROVIDER_REGISTRY[name]
    cls = _PROVIDER_CLASSES[class_name]
    return cls(name=name, model_id=model_id)


def list_available() -> list[str]:
    """Return provider short names where the required API key is configured."""
    available = []
    for short_name, (class_name, _model_id) in PROVIDER_REGISTRY.items():
        env_key = _PROVIDER_ENV_KEYS[class_name]
        if os.environ.get(env_key):
            available.append(short_name)
    return available
