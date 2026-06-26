"""HTTP routes for the QueueStorm Investigator service."""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends

from app.deps import get_investigator
from app.schemas.models import (
    AnalyzeRequest,
    AnalyzeResponse,
    ErrorBody,
    HealthResponse,
)
from app.services.investigator import Investigator

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get(
    "/health",
    response_model=HealthResponse,
    tags=["health"],
    summary="Readiness probe (PRD 4: must respond within 60s of service start).",
)
async def health() -> HealthResponse:
    return HealthResponse(status="ok")


@router.post(
    "/analyze-ticket",
    response_model=AnalyzeResponse,
    tags=["tickets"],
    responses={
        400: {"model": ErrorBody, "description": "Malformed input"},
        422: {"model": ErrorBody, "description": "Semantically invalid input"},
        500: {"model": ErrorBody, "description": "Internal error"},
    },
    summary="Analyse a single support ticket and return a structured triage response.",
)
async def analyze_ticket(
    payload: AnalyzeRequest,
    investigator: Investigator = Depends(get_investigator),
) -> AnalyzeResponse:
    result = await investigator.analyze(payload)
    logger.info(
        "analyzed ticket_id=%s case_type=%s verdict=%s human_review=%s",
        result.response.ticket_id,
        result.response.case_type.value,
        result.response.evidence_verdict.value,
        result.response.human_review_required,
    )
    return result.response


@router.get("/", include_in_schema=False)
async def root() -> dict[str, Any]:
    return {
        "service": "queuestorm-investigator",
        "endpoints": ["GET /health", "POST /analyze-ticket"],
    }