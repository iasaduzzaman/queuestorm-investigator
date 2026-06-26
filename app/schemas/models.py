"""Schema definitions matching the PRD Sections 5-7.

These are the single source of truth for request/response shapes and
the allowed enum values used across the service, the LLM prompt, and
the safety guardrails.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


# --- Enums (PRD Section 7) ----------------------------------------------------


class Language(str, Enum):
    EN = "en"
    BN = "bn"
    MIXED = "mixed"


class Channel(str, Enum):
    IN_APP_CHAT = "in_app_chat"
    CALL_CENTER = "call_center"
    EMAIL = "email"
    MERCHANT_PORTAL = "merchant_portal"
    FIELD_AGENT = "field_agent"


class UserType(str, Enum):
    CUSTOMER = "customer"
    MERCHANT = "merchant"
    AGENT = "agent"
    UNKNOWN = "unknown"


class TransactionType(str, Enum):
    TRANSFER = "transfer"
    PAYMENT = "payment"
    CASH_IN = "cash_in"
    CASH_OUT = "cash_out"
    SETTLEMENT = "settlement"
    REFUND = "refund"


class TransactionStatus(str, Enum):
    COMPLETED = "completed"
    FAILED = "failed"
    PENDING = "pending"
    REVERSED = "reversed"


class CaseType(str, Enum):
    WRONG_TRANSFER = "wrong_transfer"
    PAYMENT_FAILED = "payment_failed"
    REFUND_REQUEST = "refund_request"
    DUPLICATE_PAYMENT = "duplicate_payment"
    MERCHANT_SETTLEMENT_DELAY = "merchant_settlement_delay"
    AGENT_CASH_IN_ISSUE = "agent_cash_in_issue"
    PHISHING_OR_SOCIAL_ENGINEERING = "phishing_or_social_engineering"
    OTHER = "other"


class Severity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class Department(str, Enum):
    CUSTOMER_SUPPORT = "customer_support"
    DISPUTE_RESOLUTION = "dispute_resolution"
    PAYMENTS_OPS = "payments_ops"
    MERCHANT_OPERATIONS = "merchant_operations"
    AGENT_OPERATIONS = "agent_operations"
    FRAUD_RISK = "fraud_risk"


class EvidenceVerdict(str, Enum):
    CONSISTENT = "consistent"
    INCONSISTENT = "inconsistent"
    INSUFFICIENT_DATA = "insufficient_data"


# --- Reason codes (short labels for explainability) ---------------------------


class ReasonCode(str, Enum):
    WRONG_TRANSFER = "wrong_transfer"
    TRANSACTION_MATCH = "transaction_match"
    NO_TRANSACTION_MATCH = "no_transaction_match"
    EVIDENCE_CONTRADICTS_COMPLAINT = "evidence_contradicts_complaint"
    EVIDENCE_SUPPORTS_COMPLAINT = "evidence_supports_complaint"
    INSUFFICIENT_DATA = "insufficient_data"
    PHISHING_INDICATOR = "phishing_indicator"
    SAFETY_ESCALATION = "safety_escalation"
    HIGH_VALUE = "high_value"
    AMBIGUOUS = "ambiguous"
    LANGUAGE_MIXED = "language_mixed"


# --- Models -------------------------------------------------------------------


class Transaction(BaseModel):
    """One entry in the customer's recent transaction history."""

    model_config = ConfigDict(extra="allow")

    transaction_id: str = Field(..., min_length=1, max_length=128)
    timestamp: str = Field(..., description="ISO-8601 timestamp")
    type: TransactionType | str = Field(...)
    amount: float = Field(..., ge=0)
    counterparty: str = Field(..., min_length=1, max_length=256)
    status: TransactionStatus | str = Field(...)

    @field_validator("type", "status", mode="before")
    @classmethod
    def _coerce_unknown(cls, value: Any) -> Any:
        # Permit unknown values to pass through (we still validate via enums
        # when the field is restricted). Pydantic will raise if not a valid
        # enum member and not coercible.
        return value


class AnalyzeRequest(BaseModel):
    """PRD Section 5."""

    model_config = ConfigDict(extra="allow")

    ticket_id: str = Field(..., min_length=1, max_length=128)
    complaint: str = Field(..., min_length=1, max_length=8000)
    language: Language | None = None
    channel: Channel | None = None
    user_type: UserType | None = None
    campaign_context: str | None = Field(default=None, max_length=128)
    transaction_history: list[Transaction] = Field(default_factory=list)
    metadata: dict[str, Any] | None = None

    @field_validator("complaint")
    @classmethod
    def _complaint_not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("complaint must not be blank")
        return v


class HealthResponse(BaseModel):
    status: str = "ok"


class ErrorBody(BaseModel):
    error: str
    detail: Optional[str] = None


class AnalyzeResponse(BaseModel):
    """PRD Section 6."""

    model_config = ConfigDict(extra="forbid")

    ticket_id: str
    relevant_transaction_id: Optional[str] = None
    evidence_verdict: EvidenceVerdict
    case_type: CaseType
    severity: Severity
    department: Department
    agent_summary: str
    recommended_next_action: str
    customer_reply: str
    human_review_required: bool
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    reason_codes: list[str] = Field(default_factory=list)