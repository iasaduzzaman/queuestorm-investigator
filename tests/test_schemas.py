"""Sanity tests on schema enum alignment (PRD Section 7)."""

from __future__ import annotations

from app.schemas.models import (
    CaseType,
    Department,
    EvidenceVerdict,
    Severity,
)


def test_case_type_enum_values_match_prd() -> None:
    expected = {
        "wrong_transfer",
        "payment_failed",
        "refund_request",
        "duplicate_payment",
        "merchant_settlement_delay",
        "agent_cash_in_issue",
        "phishing_or_social_engineering",
        "other",
    }
    assert {v.value for v in CaseType} == expected


def test_department_enum_values_match_prd() -> None:
    expected = {
        "customer_support",
        "dispute_resolution",
        "payments_ops",
        "merchant_operations",
        "agent_operations",
        "fraud_risk",
    }
    assert {v.value for v in Department} == expected


def test_severity_enum_values_match_prd() -> None:
    assert {v.value for v in Severity} == {"low", "medium", "high", "critical"}


def test_evidence_verdict_enum_values_match_prd() -> None:
    assert {v.value for v in EvidenceVerdict} == {
        "consistent",
        "inconsistent",
        "insufficient_data",
    }