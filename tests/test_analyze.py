"""End-to-end test of the analyze-ticket flow with a mocked LLM."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.llm.client import LLMClient
from app.main import create_app
from app.schemas.models import AnalyzeRequest, AnalyzeResponse


class _StubLLM(LLMClient):
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    async def complete_json(self, **_kwargs: Any) -> dict[str, Any]:
        return self._payload


@pytest.fixture()
def client():
    app = create_app()
    app.state.llm_client = object()  # placeholder so deps don't error
    app.state.investigator = None  # type: ignore[assignment]
    return app, TestClient(app)


def _install_stub(app, payload):
    app.state.llm_client = _StubLLM(payload)

    from app.services.investigator import Investigator

    app.state.investigator = Investigator(app.state.llm_client)


def _good_llm_payload(ticket_id: str = "TKT-001") -> dict[str, Any]:
    return {
        "ticket_id": ticket_id,
        "relevant_transaction_id": "TXN-9101",
        "evidence_verdict": "consistent",
        "case_type": "wrong_transfer",
        "severity": "high",
        "department": "dispute_resolution",
        "agent_summary": "Customer reports sending 5000 BDT to the wrong number; "
        "transaction TXN-9101 matches the complaint.",
        "recommended_next_action": "Verify TXN-9101 with the customer and open a "
        "dispute case for review.",
        "customer_reply": "We have noted your concern about transaction TXN-9101. "
        "Our team will verify and get back to you.",
        "human_review_required": True,
        "confidence": 0.9,
        "reason_codes": ["wrong_transfer", "transaction_match"],
    }


def test_analyze_ticket_happy_path():
    app = create_app()
    _install_stub(app, _good_llm_payload())
    with TestClient(app) as client:
        resp = client.post(
            "/analyze-ticket",
            json={
                "ticket_id": "TKT-001",
                "complaint": "I sent 5000 taka to a wrong number around 2pm.",
                "language": "en",
                "channel": "in_app_chat",
                "user_type": "customer",
                "transaction_history": [
                    {
                        "transaction_id": "TXN-9101",
                        "timestamp": "2026-04-14T14:08:22Z",
                        "type": "transfer",
                        "amount": 5000,
                        "counterparty": "+8801719876543",
                        "status": "completed",
                    }
                ],
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["ticket_id"] == "TKT-001"
        assert body["evidence_verdict"] == "consistent"
        assert body["case_type"] == "wrong_transfer"
        assert body["department"] == "dispute_resolution"
        assert body["human_review_required"] is True


def test_analyze_ticket_redacts_credential_request():
    app = create_app()
    bad_payload = _good_llm_payload()
    bad_payload["customer_reply"] = "Please share your PIN with us to verify the transaction."
    _install_stub(app, bad_payload)

    with TestClient(app) as client:
        resp = client.post(
            "/analyze-ticket",
            json={
                "ticket_id": "TKT-002",
                "complaint": "I sent money to a wrong number.",
                "transaction_history": [],
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        # Hard rule: PIN must never appear in customer_reply after sanitization.
        assert "pin" not in body["customer_reply"].lower()
        # Critical safety violation forces severity=critical and review.
        assert body["severity"] == "critical"
        assert body["human_review_required"] is True


def test_analyze_ticket_invalidates_bad_transaction_id():
    app = create_app()
    bad_payload = _good_llm_payload()
    bad_payload["relevant_transaction_id"] = "TXN-DOES-NOT-EXIST"
    _install_stub(app, bad_payload)

    with TestClient(app) as client:
        resp = client.post(
            "/analyze-ticket",
            json={
                "ticket_id": "TKT-003",
                "complaint": "I sent money to a wrong number.",
                "transaction_history": [
                    {
                        "transaction_id": "TXN-1",
                        "timestamp": "2026-04-14T14:08:22Z",
                        "type": "transfer",
                        "amount": 1000,
                        "counterparty": "+8801700000000",
                        "status": "completed",
                    }
                ],
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["relevant_transaction_id"] is None
        assert body["evidence_verdict"] == "insufficient_data"


def test_analyze_ticket_missing_complaint_returns_400():
    app = create_app()
    _install_stub(app, _good_llm_payload())
    with TestClient(app) as client:
        resp = client.post(
            "/analyze-ticket",
            json={"ticket_id": "TKT-004", "complaint": ""},
        )
        # Pydantic validation surfaces as 400 via our handler.
        assert resp.status_code in (400, 422)


def test_analyze_ticket_phishing_complaint_routes_to_fraud():
    app = create_app()
    payload = _good_llm_payload("TKT-005")
    # LLM misses the phishing indicator; pre-scan should catch it.
    payload["case_type"] = "other"
    payload["department"] = "customer_support"
    payload["severity"] = "low"
    _install_stub(app, payload)

    with TestClient(app) as client:
        resp = client.post(
            "/analyze-ticket",
            json={
                "ticket_id": "TKT-005",
                "complaint": "Someone called me asking for my OTP and PIN. It's a scam.",
                "transaction_history": [],
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["case_type"] == "phishing_or_social_engineering"
        assert body["department"] == "fraud_risk"
        assert body["severity"] == "critical"
        assert body["human_review_required"] is True