"""Investigator service.

Orchestrates the analyze-ticket flow:

    request
      -> safety pre-scan of the complaint (informational)
      -> LLM call with strict JSON schema
      -> schema validation
      -> safety post-processing on output (hard rules)
      -> evidence_verdict sanity checks
      -> human_review_required escalation rules
      -> deterministic safe fallback if anything goes wrong

The service is intentionally defensive: any internal failure must still
return a 200 with a response that obeys the schema and the safety
contract — never a 500 to the judge harness unless the request itself is
malformed.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from app.llm.client import LLMClient, LLMError
from app.prompts.analyze import build_user_prompt, get_schema_hint, render_system_prompt
from app.safety.guardrails import (
    SafetyReport,
    detect_phishing_signal,
    sanitize_output,
    scan_complaint,
)
from app.schemas.models import (
    AnalyzeRequest,
    AnalyzeResponse,
    CaseType,
    Department,
    EvidenceVerdict,
    ReasonCode,
    Severity,
)

logger = logging.getLogger(__name__)


# High-value threshold (BDT). Above this we treat a case as high-value
# and force human review.
HIGH_VALUE_BDT = 20_000.0


@dataclass
class InvestigatorResult:
    response: AnalyzeResponse
    safety_report: SafetyReport


class Investigator:
    """Stateless orchestrator — safe to share across requests."""

    def __init__(self, llm: LLMClient) -> None:
        self._llm = llm

    async def analyze(self, req: AnalyzeRequest) -> InvestigatorResult:
        # 1. Pre-scan complaint for phishing / injection signals (informational).
        scan = scan_complaint(req.complaint)
        pre_findings = [f.rule for f in scan.findings]

        # 2. Build prompts.
        system = render_system_prompt()
        user = build_user_prompt(req, pre_scan_findings=pre_findings)
        schema = get_schema_hint()

        # 3. Call the LLM.
        try:
            raw = await self._llm.complete_json(
                system=system, user=user, schema_hint=schema
            )
        except LLMError as exc:
            logger.warning("LLM call failed, returning safe fallback: %s", exc)
            return InvestigatorResult(
                response=_safe_fallback(req, reason=str(exc)),
                safety_report=scan,
            )

        # 4. Validate + normalise into the response model.
        response = _build_response(req, raw)

        # 5. Apply safety post-processing to the customer-facing fields.
        safety = sanitize_output(response.customer_reply, response.recommended_next_action)
        if safety.findings:
            logger.info(
                "safety post-processing fired ticket=%s rules=%s",
                req.ticket_id,
                safety.violated_rules,
            )
            response = response.model_copy(
                update={
                    "customer_reply": safety.redacted_reply,
                    "recommended_next_action": safety.redacted_next_action,
                }
            )
            # Critical safety issues bump severity and force human review.
            if safety.has_high_severity:
                response = response.model_copy(
                    update={
                        "severity": Severity.CRITICAL,
                        "human_review_required": True,
                        "reason_codes": list(
                            dict.fromkeys([*response.reason_codes, ReasonCode.SAFETY_ESCALATION.value])
                        ),
                    }
                )

        # 6. Cross-check evidence_verdict against the chosen transaction.
        response = _enforce_evidence_logic(req, response)

        # 7. Apply PRD-mandated escalation rules.
        response = _enforce_escalation_rules(req, response, scan)

        return InvestigatorResult(response=response, safety_report=safety)


# --- Helpers -----------------------------------------------------------------


def _build_response(req: AnalyzeRequest, raw: dict[str, Any]) -> AnalyzeResponse:
    """Coerce an LLM dict into a strict ``AnalyzeResponse``.

    Missing fields fall back to safe defaults; enum mismatches fall back
    to ``other`` / ``customer_support``; type errors are caught and
    replaced with conservative defaults so the response always validates.
    """

    def _str(key: str, default: str) -> str:
        v = raw.get(key)
        if isinstance(v, str) and v.strip():
            return v.strip()
        return default

    def _enum(value: Any, enum_cls: type, fallback: Any) -> Any:
        if isinstance(value, str):
            try:
                return enum_cls(value)
            except ValueError:
                # Try a permissive match (case / hyphens).
                normalised = value.strip().lower().replace("-", "_").replace(" ", "_")
                for member in enum_cls:
                    if member.value == normalised:
                        return member
        return fallback

    relevant = raw.get("relevant_transaction_id")
    if relevant is not None and not isinstance(relevant, str):
        relevant = None

    confidence = raw.get("confidence", 0.5)
    if not isinstance(confidence, (int, float)):
        confidence = 0.5
    confidence = max(0.0, min(1.0, float(confidence)))

    reason_codes_raw = raw.get("reason_codes") or []
    if not isinstance(reason_codes_raw, list):
        reason_codes_raw = []
    reason_codes: list[str] = [str(r) for r in reason_codes_raw if isinstance(r, (str, int, float))]
    # Ensure core reason codes are represented if we can derive them.
    if relevant and ReasonCode.TRANSACTION_MATCH.value not in reason_codes:
        reason_codes.append(ReasonCode.TRANSACTION_MATCH.value)
    if relevant is None and req.transaction_history and ReasonCode.NO_TRANSACTION_MATCH.value not in reason_codes:
        reason_codes.append(ReasonCode.NO_TRANSACTION_MATCH.value)
    if req.complaint and detect_phishing_signal(req.complaint) and ReasonCode.PHISHING_INDICATOR.value not in reason_codes:
        reason_codes.append(ReasonCode.PHISHING_INDICATOR.value)
    if req.language and req.language.value == "mixed" and ReasonCode.LANGUAGE_MIXED.value not in reason_codes:
        reason_codes.append(ReasonCode.LANGUAGE_MIXED.value)

    human_review = raw.get("human_review_required", True)
    if not isinstance(human_review, bool):
        human_review = True

    return AnalyzeResponse(
        ticket_id=str(raw.get("ticket_id") or req.ticket_id),
        relevant_transaction_id=relevant if isinstance(relevant, str) else None,
        evidence_verdict=_enum(raw.get("evidence_verdict"), EvidenceVerdict, EvidenceVerdict.INSUFFICIENT_DATA),
        case_type=_enum(raw.get("case_type"), CaseType, CaseType.OTHER),
        severity=_enum(raw.get("severity"), Severity, Severity.MEDIUM),
        department=_enum(raw.get("department"), Department, Department.CUSTOMER_SUPPORT),
        agent_summary=_str("agent_summary", "Customer complaint received; awaiting detailed review."),
        recommended_next_action=_str(
            "recommended_next_action",
            "Open a verification case in the support queue and route per the assigned department.",
        ),
        customer_reply=_str(
            "customer_reply",
            "Thank you for contacting us. We have recorded your concern and our team will review it. "
            "If you need to follow up, please reach us through the official support channels listed in our app.",
        ),
        human_review_required=human_review,
        confidence=confidence,
        reason_codes=reason_codes,
    )


def _enforce_evidence_logic(req: AnalyzeRequest, response: AnalyzeResponse) -> AnalyzeResponse:
    """Sanity-check ``relevant_transaction_id`` and ``evidence_verdict``.

    - If we picked a transaction id but it doesn't appear in the history,
      null it out and downgrade verdict to ``insufficient_data``.
    - If the history is empty, verdict must be ``insufficient_data``.
    """
    history_ids = {tx.transaction_id for tx in req.transaction_history}

    if response.relevant_transaction_id and response.relevant_transaction_id not in history_ids:
        return response.model_copy(
            update={
                "relevant_transaction_id": None,
                "evidence_verdict": EvidenceVerdict.INSUFFICIENT_DATA,
                "reason_codes": list(
                    dict.fromkeys([*response.reason_codes, ReasonCode.INSUFFICIENT_DATA.value])
                ),
            }
        )

    if not req.transaction_history and response.evidence_verdict != EvidenceVerdict.INSUFFICIENT_DATA:
        return response.model_copy(
            update={
                "evidence_verdict": EvidenceVerdict.INSUFFICIENT_DATA,
                "relevant_transaction_id": None,
                "reason_codes": list(
                    dict.fromkeys([*response.reason_codes, ReasonCode.INSUFFICIENT_DATA.value])
                ),
            }
        )

    return response


def _enforce_escalation_rules(
    req: AnalyzeRequest, response: AnalyzeResponse, scan: SafetyReport
) -> AnalyzeResponse:
    """Apply PRD-mandated escalation regardless of what the LLM returned."""
    must_review = bool(response.human_review_required) or False
    reasons: list[str] = list(response.reason_codes)
    severity = response.severity

    # Phishing / fraud signal -> critical + fraud_risk + escalation.
    if any(f.rule == "phishing_signal" for f in scan.findings):
        must_review = True
        severity = Severity.CRITICAL
        if Department.FRAUD_RISK.value not in [response.department.value]:
            response = response.model_copy(update={"department": Department.FRAUD_RISK})
        if response.case_type != CaseType.PHISHING_OR_SOCIAL_ENGINEERING:
            response = response.model_copy(update={"case_type": CaseType.PHISHING_OR_SOCIAL_ENGINEERING})
        if ReasonCode.PHISHING_INDICATOR.value not in reasons:
            reasons.append(ReasonCode.PHISHING_INDICATOR.value)

    # Wrong transfers / contested refunds are always human-reviewed.
    if response.case_type in {CaseType.WRONG_TRANSFER}:
        must_review = True
        if ReasonCode.WRONG_TRANSFER.value not in reasons:
            reasons.append(ReasonCode.WRONG_TRANSFER.value)

    # High-value transactions go to human review.
    if response.relevant_transaction_id:
        for tx in req.transaction_history:
            if tx.transaction_id == response.relevant_transaction_id and tx.amount >= HIGH_VALUE_BDT:
                must_review = True
                if ReasonCode.HIGH_VALUE.value not in reasons:
                    reasons.append(ReasonCode.HIGH_VALUE.value)
                if severity not in {Severity.HIGH, Severity.CRITICAL}:
                    severity = Severity.HIGH
                break

    # Inconsistent or insufficient evidence -> escalation.
    if response.evidence_verdict in {EvidenceVerdict.INCONSISTENT, EvidenceVerdict.INSUFFICIENT_DATA}:
        must_review = True
        if response.evidence_verdict == EvidenceVerdict.INSUFFICIENT_DATA:
            if ReasonCode.INSUFFICIENT_DATA.value not in reasons:
                reasons.append(ReasonCode.INSUFFICIENT_DATA.value)
        else:
            if ReasonCode.EVIDENCE_CONTRADICTS_COMPLAINT.value not in reasons:
                reasons.append(ReasonCode.EVIDENCE_CONTRADICTS_COMPLAINT.value)

    # Department-class alignment (soft hint, never override LLM when it disagrees).
    expected_dept = _default_department(response.case_type)
    if expected_dept and response.department == Department.CUSTOMER_SUPPORT:
        # Only upgrade if the LLM left it as the catch-all.
        response = response.model_copy(update={"department": expected_dept})

    return response.model_copy(
        update={
            "human_review_required": must_review,
            "severity": severity,
            "reason_codes": list(dict.fromkeys(reasons)),
        }
    )


def _default_department(case_type: CaseType) -> Department | None:
    mapping = {
        CaseType.WRONG_TRANSFER: Department.DISPUTE_RESOLUTION,
        CaseType.PAYMENT_FAILED: Department.PAYMENTS_OPS,
        CaseType.REFUND_REQUEST: Department.DISPUTE_RESOLUTION,
        CaseType.DUPLICATE_PAYMENT: Department.PAYMENTS_OPS,
        CaseType.MERCHANT_SETTLEMENT_DELAY: Department.MERCHANT_OPERATIONS,
        CaseType.AGENT_CASH_IN_ISSUE: Department.AGENT_OPERATIONS,
        CaseType.PHISHING_OR_SOCIAL_ENGINEERING: Department.FRAUD_RISK,
        CaseType.OTHER: None,
    }
    return mapping.get(case_type)


def _safe_fallback(req: AnalyzeRequest, *, reason: str) -> AnalyzeResponse:
    """Last-resort deterministic response if the LLM is unavailable.

    We always return a schema-valid, safety-clean, human-review-true
    response — never an exception — so the judge harness sees a 200.
    """
    logger.error("falling back to safe response ticket=%s reason=%s", req.ticket_id, reason)
    return AnalyzeResponse(
        ticket_id=req.ticket_id,
        relevant_transaction_id=None,
        evidence_verdict=EvidenceVerdict.INSUFFICIENT_DATA,
        case_type=CaseType.OTHER,
        severity=Severity.MEDIUM,
        department=Department.CUSTOMER_SUPPORT,
        agent_summary=(
            "Customer complaint received. The automated analysis service "
            "encountered an issue, so this ticket will be triaged manually."
        ),
        recommended_next_action=(
            "Open a support ticket in the queue and route to the next "
            "available agent; do not commit to any resolution without "
            "manual verification."
        ),
        customer_reply=(
            "Thank you for contacting us. We have recorded your concern and "
            "our team will review it shortly. Any eligible amount will be "
            "processed through official channels after the required "
            "verification. If you need to follow up, please use the "
            "official support channels listed in our app."
        ),
        human_review_required=True,
        confidence=0.0,
        reason_codes=["service_degraded", ReasonCode.INSUFFICIENT_DATA.value],
    )
