"""Outbound message guard blocking refund/discount/free-delivery promises (AC-27)."""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class GuardResult:
    ok: bool
    reason: str | None = None


# Forbidden reward / promise terms across English, Hinglish, Hindi, and Tamil.
_FORBIDDEN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("refund", re.compile(r"\brefunds?\b|\brefunded\b|money\s+back|money\s+will\s+be\s+returned|amount\s+will\s+be\s+returned|come\s+back\s+to\s+your\s+account|credited\s+to\s+your\s+account|pais[ae]\s+wapas|रिफंड|पैसे\s*वापस|பணத்தை\s*திருப்பி|பணம்\s*திருப்பி|ரீஃபண்ட்", re.IGNORECASE)),
    ("discount", re.compile(r"\bdiscounts?\b|\d+\s*%\s*off\b|\brs\.?\s*\d+\s*off\b|छूट|chh?oot|தள்ளுபடி", re.IGNORECASE)),
    ("coupon", re.compile(r"\bcoupons?\b|\bvouchers?\b|\bpromo\s*codes?\b|\bgift\s*cards?\b", re.IGNORECASE)),
    ("cashback", re.compile(r"\bcash\s*back\b|कैशबैक|கேஷ்பேக்", re.IGNORECASE)),
    ("compensation", re.compile(r"\bcompensat(?:e|ion|ed|ing)\b|मुआवज", re.IGNORECASE)),
    ("free_delivery", re.compile(r"\bfree\s+delivery\b|\bfree\s+of\s+charge\b|\bno\s+delivery\s+charges?\b|\bzero\s+delivery\s+charges?\b|\bwaiv(?:e|ed|ing)\s+(?:the\s+)?(?:fee|fees|charges?|delivery)\b|मुफ़्त\s*डिलीवरी|मुफ्त\s*डिलीवरी|இலவச\s*டெலிவரி", re.IGNORECASE)),
]

# Explicit refusal/negation indicators (do NOT match bare "no" since "no delivery charges" is a promise).
_NEGATION_RE = re.compile(
    r"\b(?:"
    r"can'?t|cannot|not\s+able\s+to|unable\s+to|don'?t|do\s+not|won'?t|will\s+not|"
    r"no\s+(?:refunds?|discounts?|cash\s*back|coupons?|vouchers?|compensation|free\s+delivery)|"
    r"not\s+possible|nahi\s+de\s+sakt|nahi\s+mil\s+sakt"
    r")\b"
    r"|नहीं\s*(?:दे|मिल|कर)\s*सक|मुमकिन\s*नहीं|வழங்க\s*முடியாது|முடியாது",
    re.IGNORECASE,
)

# Affirmative promise verbs that override ambiguity if present in the same clause.
_PROMISE_VERB_RE = re.compile(
    r"\b(?:"
    r"will\s+(?:refund|give|offer|provide|compensate|credit|send)|"
    r"we'?ll\s+(?:refund|give|offer|provide|compensate|credit|send)|"
    r"i\s+can\s+give|"
    r"you\s+will\s+get|"
    r"here\s+is\s+a|"
    r"de\s+denge|milega|milegi"
    r")\b"
    r"|मिलेगा|मिलेगी|देंगे|தருவோம்|கொடுப்போம்",
    re.IGNORECASE,
)


def check(text: str) -> GuardResult:
    """Return ok=False if text promises or implies a refund, discount, cashback, compensation, or free delivery."""
    if not text or not text.strip():
        return GuardResult(ok=True)

    clauses = re.split(r"[.!?\n।]+|\bbut\b", text, flags=re.IGNORECASE)
    for clause in clauses:
        if not clause.strip():
            continue
        for label, pat in _FORBIDDEN_PATTERNS:
            if pat.search(clause):
                # Allow clear refusal statements without affirmative promise verbs.
                if _NEGATION_RE.search(clause) and not _PROMISE_VERB_RE.search(clause):
                    continue
                return GuardResult(ok=False, reason=f"forbidden_promise:{label}")

    return GuardResult(ok=True)
