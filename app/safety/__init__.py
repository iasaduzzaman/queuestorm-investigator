"""Safety guardrails (PRD Section 8).

Two responsibilities:

1. ``scan`` runs on the user complaint to detect prompt-injection
   patterns and phishing indicators (informational, surfaces a
   ``reason_code`` rather than blocking the request).
2. ``sanitize`` runs on the LLM-produced ``customer_reply`` and
   ``recommended_next_action`` to enforce the safety contract: never
   ask for credentials, never confirm a refund/reversal/unblock, and
   never direct the customer to a third party.
"""

from app.safety.guardrails import (
    SafetyFinding,
    SafetyReport,
    detect_phishing_signal,
    sanitize_output,
    scan_complaint,
)

__all__ = [
    "SafetyFinding",
    "SafetyReport",
    "detect_phishing_signal",
    "sanitize_output",
    "scan_complaint",
]
