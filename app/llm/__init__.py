"""LLM client abstraction.

Exposes a single async ``complete_json`` coroutine that returns a
validated dict matching the AnalyzeResponse schema. Provider selection
(OpenAI vs Anthropic) is driven by ``Settings.llm_provider``.
"""

from app.llm.client import LLMClient, LLMError, build_client

__all__ = ["LLMClient", "LLMError", "build_client"]
