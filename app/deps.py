"""Shared FastAPI dependencies."""

from __future__ import annotations

from fastapi import Request

from app.llm.client import LLMClient
from app.services.investigator import Investigator


def get_investigator(request: Request) -> Investigator:
    inv = getattr(request.app.state, "investigator", None)
    if inv is None:
        # Raised as a 500 by the global handler; never exposed to clients.
        raise RuntimeError("investigator is not initialised")
    return inv


def get_llm_client(request: Request) -> LLMClient:
    client = getattr(request.app.state, "llm_client", None)
    if client is None:
        raise RuntimeError("LLM client is not initialised")
    return client