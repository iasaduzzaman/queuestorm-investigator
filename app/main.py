"""Application factory and entrypoint."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import router
from app.config import get_settings
from app.errors import register_exception_handlers
from app.llm.client import build_client, shutdown_client

# Package version (mirrors app/__init__.py). Defined here as a defensive
# fallback in case the package __init__.py is unavailable in some hosts.
__version__ = "0.1.0"


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    logging.basicConfig(
        level=settings.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s :: %(message)s",
    )
    logger = logging.getLogger("queuestorm")

    llm = None
    try:
        llm = build_client(settings)
        app.state.llm_client = llm
        from app.services.investigator import Investigator

        app.state.investigator = Investigator(llm)
        logger.info(
            "investigator ready provider=%s model=%s",
            settings.llm_provider,
            settings.model_name,
        )
    except Exception as exc:  # noqa: BLE001
        # Don't crash startup — the /analyze-ticket handler will surface a
        # safe fallback response. /health must still respond within 60s.
        logger.warning("LLM client init failed (%s) — service will use safe fallback", exc)

    try:
        yield
    finally:
        await shutdown_client(llm)


def create_app() -> FastAPI:
    settings = get_settings()
    logging.basicConfig(
        level=settings.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s :: %(message)s",
    )

    app = FastAPI(
        title="QueueStorm Investigator",
        version=__version__,
        description=(
            "AI/API SupportOps service for digital finance support triage. "
            "Exposes POST /analyze-ticket and GET /health per the SUST "
            "Hackathon preliminary problem statement."
        ),
        lifespan=lifespan,
    )
    app.include_router(router)
    register_exception_handlers(app)
    return app


app = create_app()