"""PII masking and exact round-trip unmasking (AC-24, AC-26)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class MaskResult:
    text: str
    mapping: dict[str, str] = field(default_factory=dict)

    def unmask(self, s: str) -> str:
        out = s
        # Replace longest tokens first to avoid partial collisions.
        for token in sorted(self.mapping.keys(), key=len, reverse=True):
            out = out.replace(token, self.mapping[token])
        return out


# Emails
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

# Phone numbers: +91/0091/91/0 prefix optional, 10 digits with optional spaces/hyphens.
_PHONE_RE = re.compile(
    r"(?<!\d)(?:(?:\+91|0091|91|0)[\s\-]?)?[6-9]\d{4}[\s\-]?\d{5}(?!\d)"
    r"|(?<!\d)(?:(?:\+91|0)[\s\-]?)?\d{5}[\s\-]\d{5}(?!\d)"
    r"|(?<!\d)\d{3}[\s\-]\d{3}[\s\-]\d{4}(?!\d)"
)

# Pincodes: 5 or 6 digit standalone sequences.
_PIN_RE = re.compile(r"(?<!\d)\d{5,6}(?!\d)")


def mask(text: str, known_name: str | None = None) -> MaskResult:
    """Replace emails, phone numbers, 5/6-digit pincodes, known names, and parsed address lines."""
    if not text:
        return MaskResult(text=text or "", mapping={})

    mapping: dict[str, str] = {}
    counters: dict[str, int] = {}

    def _tok(kind: str, value: str) -> str:
        # Reuse existing token if identical value already masked.
        for k, v in mapping.items():
            if v == value and k.startswith(f"<{kind}_"):
                return k
        n = counters.get(kind, 0) + 1
        counters[kind] = n
        token = f"<{kind}_{n}>"
        mapping[token] = value
        return token

    out = text

    # 1. Emails
    out = _EMAIL_RE.sub(lambda m: _tok("EMAIL", m.group(0)), out)

    # 2. Phone numbers (including +91 and spaced forms)
    out = _PHONE_RE.sub(lambda m: _tok("PHONE", m.group(0)), out)

    # 3. Recognised address line1 span (before pincodes so line1 stays intact in mapping)
    try:
        from app.convo.parse import parse_address

        addr = parse_address(out)
        if addr.line1 and len(addr.line1.strip()) >= 4 and "<" not in addr.line1:
            line1_raw = addr.line1.strip()
            if line1_raw in out:
                out = out.replace(line1_raw, _tok("ADDR", line1_raw))
    except Exception:
        pass

    # 4. Pincodes (5 and 6 digits)
    out = _PIN_RE.sub(lambda m: _tok("PIN", m.group(0)), out)

    # 5. Customer name (full name first, then individual parts >= 2 chars)
    if known_name:
        cleaned = known_name.strip()
        parts: list[str] = []
        if cleaned:
            parts.append(cleaned)
            for p in re.split(r"\s+", cleaned):
                if len(p) >= 2 and p not in parts:
                    parts.append(p)
        # Longest first so full name gets one token before individual words.
        for part in sorted(parts, key=len, reverse=True):
            pat = re.compile(r"(?<!\w)" + re.escape(part) + r"(?!\w)", re.IGNORECASE)
            out = pat.sub(lambda m: _tok("NAME", m.group(0)), out)

    return MaskResult(text=out, mapping=mapping)
