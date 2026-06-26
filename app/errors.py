"""Centralised HTTP error handlers.

We never leak stack traces, tokens, or secrets in error responses
(PRD Section 4.1, Section 9.2).
"""

from __future__ import annotations

import logging
import uuid

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)


def _safe_detail(exc: Exception) -> str:
    # Avoid echoing arbitrary exception messages to clients.
    return exc.__class__.__name__


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def _validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        # PRD 400: malformed input. Strip the verbose error list down to a
        # generic, non-sensitive message. The full detail is logged server-side.
        logger.warning(
            "request validation failed path=%s errors=%s",
            request.url.path,
            exc.errors(),
        )
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "error": "invalid_request",
                "detail": "request body failed schema validation",
            },
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": "http_error", "detail": str(exc.detail)[:200]},
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        # PRD 500: internal error. Never expose stack traces or secrets.
        trace_id = uuid.uuid4().hex
        logger.exception("unhandled error trace_id=%s path=%s", trace_id, request.url.path)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error": "internal_error",
                "detail": "an unexpected error occurred",
                "trace_id": trace_id,
            },
        )
