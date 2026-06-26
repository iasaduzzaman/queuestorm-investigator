"""Provider-switching LLM client.

Design goals:
  * Single async entrypoint ``complete_json(system, user)``.
  * Forces structured JSON output so we can validate against the
    ``AnalyzeResponse`` schema before returning.
  * Bounded retries with ``tenacity``; total time well under the 30s
    per-request budget (PRD 9).
  * No streaming — judges measure end-to-end latency.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from abc import ABC, abstractmethod
from typing import Any

from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.config import Settings

logger = logging.getLogger(__name__)


class LLMError(RuntimeError):
    """Raised when the LLM provider cannot produce a usable response."""


# --- Interface ---------------------------------------------------------------


class LLMClient(ABC):
    settings: Settings

    @abstractmethod
    async def complete_json(
        self,
        *,
        system: str,
        user: str,
        schema_hint: dict[str, Any],
        max_tokens: int = 900,
    ) -> dict[str, Any]:
        """Return a dict that matches ``schema_hint`` as closely as possible."""


# --- OpenAI implementation ---------------------------------------------------


class _OpenAIClient(LLMClient):
    def __init__(self, settings: Settings) -> None:
        if not settings.has_openai:
            raise LLMError("OPENAI_API_KEY is not configured")
        # Imported lazily so the Anthropic path doesn't require openai installed.
        from openai import AsyncOpenAI

        self._client = AsyncOpenAI(
            api_key=settings.openai_api_key.get_secret_value(),  # type: ignore[union-attr]
            timeout=settings.llm_timeout_seconds,
            max_retries=0,
        )
        self.settings = settings

    async def complete_json(
        self,
        *,
        system: str,
        user: str,
        schema_hint: dict[str, Any],
        max_tokens: int = 900,
    ) -> dict[str, Any]:
        model = self.settings.model_name

        async def _call() -> dict[str, Any]:
            try:
                resp = await self._client.chat.completions.create(
                    model=model,
                    messages=[
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                    response_format={
                        "type": "json_schema",
                        "json_schema": {
                            "name": "analyze_response",
                            "schema": schema_hint,
                            "strict": True,
                        },
                    },
                    temperature=0.0,
                    max_tokens=max_tokens,
                )
            except Exception as exc:  # noqa: BLE001
                raise LLMError(f"openai call failed: {exc}") from exc

            content = (resp.choices[0].message.content or "").strip()
            return _safe_json_loads(content)

        return await _run_with_retries(_call, self.settings.llm_max_retries)


# --- Anthropic implementation ------------------------------------------------


class _AnthropicClient(LLMClient):
    def __init__(self, settings: Settings) -> None:
        if not settings.has_anthropic:
            raise LLMError("ANTHROPIC_API_KEY is not configured")
        from anthropic import AsyncAnthropic

        self._client = AsyncAnthropic(
            api_key=settings.anthropic_api_key.get_secret_value(),  # type: ignore[union-attr]
            timeout=settings.llm_timeout_seconds,
            max_retries=0,
        )
        self.settings = settings

    async def complete_json(
        self,
        *,
        system: str,
        user: str,
        schema_hint: dict[str, Any],
        max_tokens: int = 900,
    ) -> dict[str, Any]:
        model = self.settings.model_name

        # Anthropic doesn't have a first-class json_schema mode the way OpenAI
        # does, but tool-use with `input_schema` is the equivalent. We ask the
        # model to populate one tool call.
        tool_name = "submit_analysis"

        async def _call() -> dict[str, Any]:
            try:
                resp = await self._client.messages.create(
                    model=model,
                    max_tokens=max_tokens,
                    system=system,
                    tools=[
                        {
                            "name": tool_name,
                            "description": "Submit the structured ticket analysis.",
                            "input_schema": schema_hint,
                        }
                    ],
                    tool_choice={"type": "tool", "name": tool_name},
                    messages=[{"role": "user", "content": user}],
                )
            except Exception as exc:  # noqa: BLE001
                raise LLMError(f"anthropic call failed: {exc}") from exc

            for block in resp.content:
                if getattr(block, "type", None) == "tool_use" and block.name == tool_name:
                    return block.input  # already a dict
            # Fallback: try to parse any text content as JSON.
            for block in resp.content:
                if getattr(block, "type", None) == "text" and block.text:
                    return _safe_json_loads(block.text)
            raise LLMError("anthropic response contained no tool_use block")

        return await _run_with_retries(_call, self.settings.llm_max_retries)


# --- Helpers -----------------------------------------------------------------


_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


def _safe_json_loads(content: str) -> dict[str, Any]:
    """Best-effort JSON parsing, tolerating ```json fences and trailing prose."""
    if not content:
        raise LLMError("LLM returned empty content")

    candidate = content.strip()
    m = _JSON_FENCE_RE.search(candidate)
    if m:
        candidate = m.group(1).strip()

    # Fast path
    try:
        loaded = json.loads(candidate)
        if isinstance(loaded, dict):
            return loaded
    except json.JSONDecodeError:
        pass

    # Find the first {...} block in the response.
    start = candidate.find("{")
    end = candidate.rfind("}")
    if start != -1 and end > start:
        snippet = candidate[start : end + 1]
        try:
            loaded = json.loads(snippet)
            if isinstance(loaded, dict):
                return loaded
        except json.JSONDecodeError as exc:
            raise LLMError(f"LLM returned unparseable JSON: {exc}") from exc

    raise LLMError("LLM returned no JSON object")


async def _run_with_retries(coro_factory, max_retries: int) -> dict[str, Any]:
    attempts = max(1, max_retries + 1)
    try:
        async for attempt in AsyncRetrying(
            stop=stop_after_attempt(attempts),
            wait=wait_exponential(multiplier=0.4, min=0.4, max=1.5),
            retry=retry_if_exception_type(LLMError),
            reraise=True,
        ):
            with attempt:
                return await coro_factory()
    except LLMError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise LLMError(str(exc)) from exc


def build_client(settings: Settings) -> LLMClient:
    if settings.llm_provider == "openai":
        return _OpenAIClient(settings)
    if settings.llm_provider == "anthropic":
        return _AnthropicClient(settings)
    raise LLMError(f"unknown LLM_PROVIDER: {settings.llm_provider}")


async def shutdown_client(client: LLMClient | None) -> None:
    if client is None:
        return
    closer = getattr(client, "_client", None)
    if closer is None:
        return
    aclose = getattr(closer, "aclose", None) or getattr(closer, "close", None)
    if aclose is None:
        return
    res = aclose()
    if asyncio.iscoroutine(res):
        await res