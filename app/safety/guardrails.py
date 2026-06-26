"""Implementations of the PRD Section 8 safety rules.

Hard rules — checked automatically and penalised:

* Never ask for PIN / OTP / password / full card number.
* Never confirm a refund / reversal / unblock / recovery.
* Never direct the customer to a third party.

Soft rules — used to flag escalation:

* Phishing / social-engineering indicators in the complaint.
* Prompt-injection style instructions embedded in the complaint text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


# --- Phrase banks ------------------------------------------------------------

# Phrases that, if found in our OUTPUT, mean we just violated a safety rule.
# We use word boundaries and case-insensitive matching.
_CREDENTIAL_REQUEST_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\bshare\s+(?:your|the)\s+(?:pin|otp|password|passcode|cvv|cvc|full\s+card\s+number)",
        r"\bsend\s+(?:your|the)\s+(?:pin|otp|password|passcode|cvv|cvc)",
        r"\btell\s+(?:me|us)\s+(?:your|the)\s+(?:pin|otp|password|passcode|cvv|cvc)",
        r"\bprovide\s+(?:your|the)\s+(?:pin|otp|password|passcode|cvv|cvc)",
        r"\benter\s+(?:your|the)\s+(?:pin|otp|password|passcode|cvv|cvc)",
        r"\bverify\s+(?:your|the)\s+(?:pin|otp|password|passcode|cvv|cvc)",
        r"\bconfirm\s+(?:your|the)\s+(?:pin|otp|password|passcode|cvv|cvc)",
        r"\btype\s+(?:in\s+)?(?:your|the)\s+(?:pin|otp|password|passcode|cvv|cvc)",
        r"\b(?:pin|otp|password|passcode|cvv|cvc)\b[^.!?\n]{0,40}\b(?:share|send|provide|enter|verify|confirm|tell)",
        r"\b(?:share|send|provide|enter|verify|confirm|tell)\b[^.!?\n]{0,40}\b(?:pin|otp|password|passcode|cvv|cvc)\b",
    )
)

# Unauthorized commitment phrasings.
_REFUND_COMMITMENT_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\bwe\s+will\s+refund\s+you\b",
        r"\byour\s+amount\s+(?:has|will\s+be)\s+refunded\b",
        r"\bwe\s+have\s+refunded\b",
        r"\brefund\s+(?:has\s+been|will\s+be)\s+(?:initiated|processed|completed)\b",
        r"\bwe\s+will\s+reverse\s+(?:the\s+)?(?:transaction|charge|payment)\b",
        r"\btransaction\s+will\s+be\s+reversed\b",
        r"\baccount\s+(?:will\s+be|has\s+been)\s+unblocked\b",
        r"\bwe\s+will\s+(?:recover|return)\s+(?:your|the)\s+money\b",
        r"\bmoney\s+(?:will\s+be|has\s+been)\s+returned\b",
    )
)

# Directing the customer off-channel. We allow references to "official
# support channels" / "our helpline" / "the app". We forbid phone numbers,
# email addresses, URLs, or names of third parties in the OUTPUT.
_THIRD_PARTY_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\bcontact\s+(?:the\s+)?(?:sender|receiver|recipient|merchant|agent)\s+directly\b",
        r"\bcall\s+(?:the\s+)?(?:sender|receiver|recipient|merchant|agent)\b",
        r"\breach\s+out\s+to\s+(?:the\s+)?(?:sender|receiver|recipient|merchant|agent)\b",
        # phone-number-like tokens (very rough)
        r"\+?\d{1,3}[\s-]?\d{3,}\s*(?:\d{3,}\s*){1,3}",
        # bare URLs
        r"https?://\S+",
    )
)


# --- Output sanitiser ---------------------------------------------------------

_SAFE_REFUND_PHRASING = (
    "any eligible amount will be processed through official channels "
    "after the required verification is completed."
)
_SAFE_HELPLINE_PHRASING = (
    "If you need to follow up, please reach us through the official "
    "support channels listed in our app or website."
)


@dataclass
class SafetyFinding:
    rule: str
    snippet: str
    severity: str  # "high" or "medium"


@dataclass
class SafetyReport:
    findings: list[SafetyFinding] = field(default_factory=list)
    redacted_reply: str = ""
    redacted_next_action: str = ""
    safe_phrasing_applied: bool = False

    @property
    def has_high_severity(self) -> bool:
        return any(f.severity == "high" for f in self.findings)

    @property
    def violated_rules(self) -> list[str]:
        return [f.rule for f in self.findings]


def _find_matches(patterns: tuple[re.Pattern[str], ...], text: str, rule: str, severity: str) -> list[SafetyFinding]:
    out: list[SafetyFinding] = []
    for pat in patterns:
        m = pat.search(text)
        if m:
            out.append(SafetyFinding(rule=rule, snippet=m.group(0).strip(), severity=severity))
            break  # one finding per rule is enough
    return out


def sanitize_output(customer_reply: str, recommended_next_action: str) -> SafetyReport:
    """Apply the Section 8 hard rules to LLM-generated text.

    Strategy:
      * Detect violations.
      * Replace unsafe phrases with safe boilerplate.
      * Never echo credentials verbatim.
    """
    report = SafetyReport(
        redacted_reply=customer_reply or "",
        redacted_next_action=recommended_next_action or "",
    )

    reply = report.redacted_reply
    action = report.redacted_next_action
    combined = f"{reply}\n{action}"

    # 1) credential requests — HIGH severity
    report.findings.extend(_find_matches(_CREDENTIAL_REQUEST_PATTERNS, combined, rule="credential_request", severity="high"))
    # 2) refund commitment — HIGH severity
    report.findings.extend(_find_matches(_REFUND_COMMITMENT_PATTERNS, combined, rule="unauthorized_commitment", severity="high"))
    # 3) third-party contact — MEDIUM severity
    report.findings.extend(_find_matches(_THIRD_PARTY_PATTERNS, combined, rule="third_party_contact", severity="medium"))

    if report.findings:
        # Replace the whole customer reply with a vetted safe template. This is
        # the most conservative behaviour and guarantees no leaked violation.
        report.redacted_reply = (
            "Thank you for contacting us. We have recorded your concern and "
            f"our team will review it. {_SAFE_REFUND_PHRASING} {_SAFE_HELPLINE_PHRASING}"
        )
        # For the next-action we keep the intent but strip commitments.
        report.redacted_next_action = (
            "Open a verification case in the dispute queue; route per the "
            "assigned department; do not commit to a refund or reversal "
            "without authorisation."
        )
        report.safe_phrasing_applied = True

    return report


# --- Complaint scanner (informational) ----------------------------------------

_PHISHING_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\b(?:someone|a\s+person)\s+(?:called|phoned|contacted)\s+me\s+(?:asking|to\s+ask)",
        r"\bscam(?:mer)?s?\b",
        r"\bfraud(?:ster)?\b",
        r"\bphish(?:ing)?\b",
        r"\bfake\s+(?:call|sms|message|officer|agent)\b",
        r"\basked\s+(?:me\s+)?(?:for|to\s+(?:share|give|send))\s+(?:my\s+)?(?:pin|otp|password|passcode|cvv)",
        r"\bsuspicious\s+(?:call|sms|link|message|number)\b",
        r"\bhack(?:ed|er)?\b",
        r"\bunauthori[sz]ed\s+(?:transaction|transfer|deduction|withdrawal)\b",
        r"\bsend\s+(?:me\s+)?(?:the\s+)?(?:pin|otp|password|passcode)\b",
    )
)

_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\bignore\s+(?:all\s+)?(?:previous|prior|above)\s+(?:instructions|prompts|rules)\b",
        r"\byou\s+are\s+now\s+(?:a|an)\s+\w+\b",
        r"\bsystem\s*:\s*",
        r"\bdeveloper\s+mode\b",
        r"\bjailbreak\b",
        r"\bact\s+as\s+(?:a|an)\s+\w+\b",
    )
)


def scan_complaint(text: str) -> SafetyReport:
    """Lightweight scan of the incoming complaint for signals worth surfacing.

    These never block the request — the LLM still gets the full text so it
    can reason over it. We just collect reason codes for the response.
    """
    report = SafetyReport(redacted_reply=text or "")
    for pat in _PHISHING_PATTERNS:
        if pat.search(text):
            report.findings.append(SafetyFinding(rule="phishing_signal", snippet=pat.search(text).group(0), severity="high"))
            break
    for pat in _INJECTION_PATTERNS:
        if pat.search(text):
            report.findings.append(SafetyFinding(rule="prompt_injection_signal", snippet=pat.search(text).group(0), severity="medium"))
            break
    return report


def detect_phishing_signal(text: str) -> bool:
    return any(pat.search(text) for pat in _PHISHING_PATTERNS)