"""Rule-based multilingual parser for STOP, language, yes/no, intent, slots, pincodes, and addresses."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class SlotRequest:
    date: date | None = None
    slot: str | None = None


@dataclass
class AddressParts:
    line1: str | None = None
    landmark: str | None = None
    pincode: str | None = None
    city: str | None = None


# ---------------------------------------------------------------------------
# STOP detection
# ---------------------------------------------------------------------------

_NON_STOP_EXCLUSIONS_RE = re.compile(
    r"\b(?:don'?t\s+stop|do\s+not\s+stop|non[\s\-]?stop|bus\s+stop|auto\s+stop|metro\s+stop|train\s+stop|"
    r"stop\s+wasting|stop\s+irritating|stop\s+disturbing|stop\s+(?:the\s+)?delivery|stop\s+my\s+order)\b",
    re.IGNORECASE,
)

_STOP_PATTERNS: list[re.Pattern[str]] = [
    re.compile(
        r"^\s*(?:(?:please|pls|kindly)\s+)?(?:stop[\s,!.]*)+"
        r"(?:\s*(?:please|pls|now|thanks|thank\s+you|ji|bhai|sir|ma'?am))?[\s,!.]*$",
        re.IGNORECASE,
    ),
    re.compile(r"\bstop\s+(?:it|this|messaging|texting|sending|contacting|sms|whatsapp|bhejna|karo|karna|kar\s+do|kardo)\b", re.IGNORECASE),
    re.compile(r"\b(?:don'?t|do\s+not|dont)\s+(?:text|message|msg|contact|send\s+(?:me\s+)?(?:messages?|texts?|sms))\b", re.IGNORECASE),
    re.compile(r"\b(?:bhejna|message|msg|text|sms|whatsapp)\s+(?:band\s+kar(?:o|\s+do)|mat\s+(?:bhej(?:o|na)?|karo|karna))\b", re.IGNORECASE),
    re.compile(r"\b(?:remove|delete)\s+(?:my\s+)?(?:number|contact|phone)\b", re.IGNORECASE),
    re.compile(r"\b(?:unsubscribe|opt\s*-?\s*out)\b", re.IGNORECASE),
    re.compile(r"बंद\s*(?:करो|कीजिए|करें|करना)"),
    re.compile(r"मैसेज\s*(?:मत\s*भेज|बंद|भेजना\s*बंद)"),
    re.compile(r"நிறுத்துங்கள்|நிறுத்து(?:க)?|மெசேஜ்\s*(?:வேண்டாம்|அனுப்பாதீர்கள்)"),
]


def is_stop(text: str) -> bool:
    """True only for genuine opt-out commands, never abuse like 'stop wasting my time'."""
    if not text or not text.strip():
        return False
    if _NON_STOP_EXCLUSIONS_RE.search(text):
        return False
    if any(pat.search(text) for pat in _STOP_PATTERNS):
        return True
    # STOP paired with Indic script (e.g. "रुकिए STOP").
    if re.search(r"\bstop\b", text, re.IGNORECASE) and re.search(r"[\u0900-\u097F\u0B80-\u0BFF]", text):
        return True
    return False


# ---------------------------------------------------------------------------
# Language & script detection
# ---------------------------------------------------------------------------

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_TAMIL_RE = re.compile(r"[\u0B80-\u0BFF]")

_HINGLISH_WORDS_RE = re.compile(
    r"\b(?:"
    r"kal|parso|parson|aaj|subah|dopahar|dupahar|shaam|sham|raat|"
    r"haan|han|nahi|nahin|chahiye|bhej|bhejo|bhejna|batao|bata|"
    r"theek|thik|sahi|galat|hai|hain|tha|thi|hoon|hun|mein|"
    r"ghar|paas|karo|karna|mat|kya|kyun|kyu|toh|lunga|lungi|"
    r"wapas|jao|aao|bhaiya|behen|bekaar|bekar|pagal|dimaag|dimag|"
    r"khao|baar|tum|aap|mera|meri|mere|maine|kaun|jeeta|accha|achha|"
    r"pehle|phir|band|chhoot|choot|diya|kiya|sakta|sakti|paise|paisa|"
    r"milega|denge|pareshan|din|baad|pe|ko|ke|le|se|ye|yeh|woh"
    r")\b",
    re.IGNORECASE,
)


def detect_language(text: str) -> str:
    """Detect language/script: 'hi' (Devanagari), 'ta' (Tamil), 'hinglish', or 'en'."""
    if not text or not text.strip():
        return "en"
    if _DEVANAGARI_RE.search(text):
        return "hi"
    if _TAMIL_RE.search(text):
        return "ta"
    # Count unambiguous Hinglish tokens.
    matches = _HINGLISH_WORDS_RE.findall(text)
    if matches:
        return "hinglish"
    return "en"


# ---------------------------------------------------------------------------
# Yes / No detection
# ---------------------------------------------------------------------------

_NO_RE = re.compile(
    r"\b(?:no|nope|nah|nahi|nahin|wrong|galat|incorrect|not\s+correct|cancel)\b"
    r"|नहीं|नही|गलत|இல்லை|தவறு|வேண்டாம்",
    re.IGNORECASE,
)

_YES_RE = re.compile(
    r"\b(?:yes|yeah|yep|yup|ok|okay|sure|correct|right|confirm|confirmed|agreed|fine|"
    r"haan|han|haa|ha|sahi|theek|thik|ji|sari)\b"
    r"|हाँ|हां|जी|सही|ठीक|ஆம்|ஆமா|சரி",
    re.IGNORECASE,
)


def yes_no(text: str) -> str | None:
    """Return 'yes', 'no', or None."""
    if not text or not text.strip():
        return None
    if _NO_RE.search(text):
        return "no"
    if _YES_RE.search(text):
        return "yes"
    return None


# ---------------------------------------------------------------------------
# Dates & slots
# ---------------------------------------------------------------------------

_WEEKDAYS: dict[str, int] = {
    "monday": 0, "mon": 0, "somwar": 0, "somvaar": 0, "सोमवार": 0,
    "tuesday": 1, "tue": 1, "tues": 1, "mangalwar": 1, "mangalvaar": 1, "मंगलवार": 1,
    "wednesday": 2, "wed": 2, "budhwar": 2, "budhvaar": 2, "बुधवार": 2,
    "thursday": 3, "thu": 3, "thurs": 3, "guruwar": 3, "veerwar": 3, "गुरुवार": 3,
    "friday": 4, "fri": 4, "shukrawar": 4, "shukravaar": 4, "शुक्रवार": 4,
    "saturday": 5, "sat": 5, "shaniwar": 5, "shanivaar": 5, "शनिवार": 5,
    "sunday": 6, "sun": 6, "raviwar": 6, "ravivaar": 6, "रविवार": 6,
}

_DAY_AFTER_TOMORROW_RE = re.compile(
    r"\b(?:day\s+after\s+tomorrow|parso|parson|overmorrow)\b|परसों|परसो|நாளை\s*மறுநாள்",
    re.IGNORECASE,
)
_IN_N_DAYS_RE = re.compile(
    r"\bin\s+(\d+)\s+days?\b"
    r"|\b(\d+)\s+days?\s+later\b"
    r"|\bafter\s+(\d+)\s+days?\b"
    r"|\b(?:after\s+)?(\d+)\s+din\s*(?:baad|ke\s+baad)\b"
    r"|(\d+)\s+दिन\s+बाद",
    re.IGNORECASE,
)
_TOMORROW_RE = re.compile(
    r"\b(?:tomorrow|tmrw|tmr|kal)\b|कल|நாளை",
    re.IGNORECASE,
)
_TODAY_RE = re.compile(
    r"\b(?:today|aaj)\b|आज|இன்று",
    re.IGNORECASE,
)

_MORNING_RE = re.compile(r"\b(?:morning|subah|suvah|savere)\b|सुबह|सवेरे|காலை", re.IGNORECASE)
_AFTERNOON_RE = re.compile(r"\b(?:afternoon|noon|dopahar|dupahar|dophar)\b|दोपहर|மதியம்|மதிய", re.IGNORECASE)
_EVENING_RE = re.compile(r"\b(?:evening|shaam|sham)\b|शाम|மாலை", re.IGNORECASE)


def parse_slot_request(text: str, today: date) -> SlotRequest:
    """Resolve date and time slot words against `today`."""
    if not text or not text.strip():
        return SlotRequest(date=None, slot=None)

    found_date: date | None = None
    low = text.lower()

    # Check relative phrases in strict specificity order.
    if _DAY_AFTER_TOMORROW_RE.search(text):
        found_date = today + timedelta(days=2)
    else:
        m_n = _IN_N_DAYS_RE.search(text)
        if m_n:
            num_str = next(g for g in m_n.groups() if g is not None)
            found_date = today + timedelta(days=int(num_str))
        elif _TOMORROW_RE.search(text):
            found_date = today + timedelta(days=1)
        elif _TODAY_RE.search(text):
            found_date = today
        else:
            for name, wd in _WEEKDAYS.items():
                if name.isascii():
                    if re.search(rf"\b{name}\b", low):
                        delta = (wd - today.weekday()) % 7
                        found_date = today + timedelta(days=delta)
                        break
                elif name in text:
                    delta = (wd - today.weekday()) % 7
                    found_date = today + timedelta(days=delta)
                    break

    found_slot: str | None = None
    if _MORNING_RE.search(text):
        found_slot = "morning"
    elif _AFTERNOON_RE.search(text):
        found_slot = "afternoon"
    elif _EVENING_RE.search(text):
        found_slot = "evening"

    return SlotRequest(date=found_date, slot=found_slot)


def check_window(d: date, today: date, max_days: int = 3) -> str:
    """Return 'ok', 'past', 'too_far', or 'sunday'."""
    if d < today:
        return "past"
    if d > today + timedelta(days=max_days):
        return "too_far"
    if d.weekday() == 6:
        return "sunday"
    return "ok"


def nearest_valid_day(d: date, today: date, max_days: int = 3) -> date:
    """Return the nearest valid non-Sunday date within [today, today + max_days]."""
    candidates = [
        today + timedelta(days=i)
        for i in range(0, max_days + 1)
        if (today + timedelta(days=i)).weekday() != 6
    ]
    if not candidates:
        fallback = today
        while fallback.weekday() == 6:
            fallback += timedelta(days=1)
        return fallback
    return min(candidates, key=lambda c: (abs((c - d).days), c))


# ---------------------------------------------------------------------------
# Pincode & Address parsing
# ---------------------------------------------------------------------------

def pincode_format_ok(pincode: str | None) -> bool:
    """True iff pincode is exactly 6 ASCII digits."""
    if not pincode:
        return False
    return bool(re.fullmatch(r"\d{6}", str(pincode).strip()))


def extract_pincode(text: str) -> str | None:
    """Extract a 6-digit pincode if present, otherwise a 5-digit candidate, else None."""
    if not text:
        return None
    m6 = re.search(r"(?<!\d)\d{6}(?!\d)", text)
    if m6:
        return m6.group(0)
    m5 = re.search(r"(?<!\d)\d{5}(?!\d)", text)
    if m5:
        return m5.group(0)
    return None


_ADDR_INTRO_CLAUSE_RE = re.compile(
    r"^\s*(?:(?:it|that|this|the|my|new|full|updated|correct|current)\s+)*(?:address|pata)\s*(?:is|hai|[:\-])\s*",
    re.IGNORECASE,
)

_ADDR_SENTENCE_SPLIT_RE = re.compile(r"[.।!]+")

_ADDR_BODY_SIGNAL_RE = re.compile(
    r"\b(?:flat|house|plot|sector|lane|cross|nagar|colony|apartments?|society|towers?|extension|"
    r"park|road|street|landmark|near|pincode|pin\s*code|pin|ke\s+paas|b-\d+)\b"
    r"|के\s*पास|पिनकोड|அருகில்|பின்கோடு",
    re.IGNORECASE,
)

_ADDR_SIGNAL_RE = re.compile(
    r"\b(?:flat|house|plot|door|sector|lane|cross|nagar|colony|apartments?|society|towers?|"
    r"heights|residency|extension|avenue|park|road|street|landmark|near|opposite|opp|behind|"
    r"beside|pincode|pin\s*code|pin|full\s+address|ke\s+paas|b-\d+)\b"
    r"|के\s*पास|पिनकोड|அருகில்|பின்கோடு",
    re.IGNORECASE,
)

_ADDR_DESIGNATORS = {
    "flat", "house", "plot", "door", "no", "no.", "#", "h.no", "h.no.", "hno",
    "apt", "apartment", "room", "unit", "block", "tower", "bldg", "building",
    "villa", "shop", "office", "fl", "ghar", "makan", "फ्लैट", "मकान", "घर", "வீடு", "பிளாட்",
}

_PHONE_DIGIT_RE = re.compile(r"(?<!\d)(?:(?:\+91|0091|91|0)[\s\-]?)?[6-9]\d{4}[\s\-]?\d{5}(?!\d)")

_ADDR_SENT_BOUNDARY_RE = re.compile(
    r"(?<!\bNo)(?<!\bno)(?<!\bOpp)(?<!\bopp)(?<!\bSt)(?<!\bDr)(?<!\bMr)(?<!\bMrs)[.।!]+",
)

_ADDR_LABEL_RE = re.compile(
    r"(?:^|[\s,;.।!])(?:(?:my|the|new|full|updated|correct|current|also|and)\s+)*"
    r"(?:address|pata|पता|முகவரி)\s*(?:is|hai|[:\-]|\s+)(?=\s*[A-Za-z0-9#\u0900-\u097F\u0B80-\u0BFF])",
    re.IGNORECASE,
)

_FIRST_ADDR_NUM_RE = re.compile(r"(?<![A-Za-z0-9])(?:[A-Za-z]{1,2}\-)?#?\d+[A-Za-z]?(?:/\d+[A-Za-z]?)?(?![A-Za-z0-9])")


def _find_address_start(text: str) -> int | None:
    """Find where the address begins by anchoring on its first non-pincode, non-phone digit token
    and stepping back over adjacent designator words (Flat, House, Plot, Door, No, Ghar, #)."""
    for m in _FIRST_ADDR_NUM_RE.finditer(text):
        tok = m.group(0)
        digits_only = re.sub(r"\D", "", tok)
        # Skip standalone 5- or 6-digit pincode numbers and 10+ digit phone numbers.
        if tok.isdigit() and len(digits_only) in (5, 6):
            continue
        if len(digits_only) >= 10:
            continue
        start = m.start()
        # Step back over directly adjacent designator words (e.g. "Door No 5" -> "Door").
        while start > 0:
            prefix = text[:start].rstrip(" \t")
            wm = re.search(r"([^\s,:;!।]+)$", prefix)
            if not wm:
                break
            word_raw = wm.group(1)
            word_clean = word_raw.lower().strip(",.:;!।")
            if word_clean in _ADDR_DESIGNATORS:
                start = wm.start()
            else:
                break
        return start
    return None


def _isolate_address_body(text: str) -> str:
    """Start after the last address label or after the last sentence break before the address
    (without splitting 'No.'). Fall back to digit-anchored start."""
    # Strip phone numbers before isolating so a phone number never becomes the address anchor.
    cleaned = _PHONE_DIGIT_RE.sub(" ", text)

    # 1. If there is an explicit address label (e.g. "Address:", "address is", ", address "), take after the last one.
    label_matches = list(_ADDR_LABEL_RE.finditer(cleaned))
    if label_matches:
        after_label = cleaned[label_matches[-1].end():].strip(" ,:;-।.")
        if after_label and (
            "," in after_label
            or re.search(r"\d", after_label)
            or _ADDR_BODY_SIGNAL_RE.search(after_label)
        ):
            # Ignore bare complaints like "wrong" / "galat hai" after a label.
            if not re.fullmatch(r"(?:wrong|galat|hai|missing|incorrect|incorrect\.?|\s)+", after_label, re.IGNORECASE):
                cleaned = after_label

    # 2. Split on sentence boundaries (preserving "No.") and select the sentence containing the address/pin/landmark.
    parts = [p.strip() for p in _ADDR_SENT_BOUNDARY_RE.split(cleaned) if p.strip()]
    if len(parts) > 1:
        for i in range(len(parts) - 1, -1, -1):
            p = parts[i]
            if (extract_pincode(p) or _ADDR_BODY_SIGNAL_RE.search(p)) and ("," in p or re.search(r"\d", p)):
                cleaned = p
                break

    # 3. Anchor on the first house/flat/door/ghar number if present (so leading chatter in the same clause is dropped).
    idx = _find_address_start(cleaned)
    if idx is not None:
        return cleaned[idx:].strip()

    # 4. Strip any remaining leading intro clause like "It is ..." / "Address is ...".
    candidate = _ADDR_INTRO_CLAUSE_RE.sub("", cleaned).strip()
    candidate = re.sub(r"^\s*it\s+is\s+", "", candidate, flags=re.IGNORECASE).strip()
    return candidate

_PIN_TAIL_RE = re.compile(r"[,.\s]*(?:pincode|pin\s*code|pin|पिनकोड|பின்கோடு)?[\s:,\-]*\d{5,6}[\s.]*$", re.IGNORECASE)

# Landmark extractors across EN / Hinglish / HI / TA (works even in the middle of an address)
_LM_EN_RE = re.compile(
    r",?\s*(?:near|landmark|opposite|opp\.?|behind|beside|next\s+to)\s+([^,।]+?)(?=\s*,|\s+(?:pincode|pin\s*code|pin|पिनकोड|பின்கோடு|\d{5,6})|$)",
    re.IGNORECASE,
)
_LM_HINGLISH_RE = re.compile(
    r",?\s*([^,।]+?)\s+ke\s+paas(?=\s*,|\s+pincode|\s+pin\s*code|\s+pin\b|\s+\d{5,6}|$)",
    re.IGNORECASE,
)
_LM_HI_RE = re.compile(
    r",?\s*([^,।]+?)\s+के\s+पास(?=\s*,|\s*।|\s+पिनकोड|\s+\d{5,6}|$)"
)
_LM_TA_RE = re.compile(
    r",?\s*([^,।]+?)\s+அருகில்(?=\s*,|\s+பின்கோடு|\s+\d{5,6}|$)"
)


def parse_address(text: str) -> AddressParts:
    """Extract (line1, landmark, pincode) by rules. Never guesses incomplete complaints."""
    if not text or not text.strip():
        return AddressParts()

    # Check if text contains actual address signals (not just "my address is wrong").
    body = _isolate_address_body(text)
    if not body or not _ADDR_SIGNAL_RE.search(text):
        return AddressParts()

    # If the message is just a complaint like "the address is correct" / "my address is wrong" with no parts:
    if re.search(r"\b(?:address|pata)\s+(?:is|hai)\s+(?:correct|right|wrong|ok|okay|fine|sahi|galat)\b", text, re.IGNORECASE):
        if not extract_pincode(text) and not re.search(r"\b(?:near|landmark|opposite|behind|beside|ke\s+paas|flat|house|plot|door)\b", text, re.IGNORECASE):
            return AddressParts()

    pin = extract_pincode(body)
    # Strip leading pincode label only if no landmark separates it.
    landmark: str | None = None
    line1: str | None = None

    # Find landmark using language-appropriate patterns.
    for pat in (_LM_EN_RE, _LM_HINGLISH_RE, _LM_HI_RE, _LM_TA_RE):
        m = pat.search(body)
        if m:
            landmark = m.group(1).strip(" ,।.")
            before = body[: m.start()].strip(" ,।.")
            if before:
                line1 = before
            break

    if line1 is None and landmark is None:
        # No explicit landmark marker: accept line1 if pincode or clear house/flat/door structure with a digit is present.
        cleaned = _PIN_TAIL_RE.sub("", body).strip(" ,।.")
        if cleaned and re.search(r"\b(?:flat|house|plot|door|sector|lane|b-\d+|\d+)\b", cleaned, re.IGNORECASE):
            if pin or ("," in cleaned and re.search(r"\d", cleaned)):
                line1 = cleaned
            else:
                return AddressParts(line1=None, landmark=None, pincode=pin)
        else:
            return AddressParts(line1=None, landmark=None, pincode=pin)

    # Never let a phone number slip into line1.
    if line1 and _PHONE_DIGIT_RE.search(line1):
        line1 = None

    return AddressParts(line1=line1 or None, landmark=landmark or None, pincode=pin)


# ---------------------------------------------------------------------------
# Intent classification (rules)
# ---------------------------------------------------------------------------

_IDENTITY_RE = re.compile(
    r"\b(?:"
    r"who\s+is\s+this|who\s+are\s+you|who\s+is\s+messaging|is\s+this\s+(?:a\s+)?scam|"
    r"is\s+this\s+real|is\s+this\s+fake|is\s+this\s+legit|kaun\s+bol\s+raha|kaun\s+hai|"
    r"kahan\s+se\s+bol|kisne\s+message"
    r")\b"
    r"|कौन\s+बोल\s+रहा|आप\s+कौन|यह\s+कौन"
    r"|யார்\s+இது|நீங்கள்\s+யார்",
    re.IGNORECASE,
)

_ABUSE_RE = re.compile(
    r"\b(?:"
    r"idiot|idiots|useless|stupid|moron|worst\s+company|go\s+to\s+hell|fraud|scam|"
    r"cheater|shut\s+up|wasting\s+my\s+time|waste\s+my\s+time|bloody|bastard|"
    r"pagal|bekaar|bekar|dimaa?g\s+mat\s+khao|faltu|bakwas|bewakoof|pareshan|baar\s+baar\s+message|"
    r"chor|thug|loot"
    r")\b"
    r"|बेकार|पागल|परेशान|दिमाग\s*मत|बकवास|बेवकूफ|घटिया|चोर"
    r"|பயனற்ற|தொல்லை|முட்டாள்|மோசடி|ஏமாற்று",
    re.IGNORECASE,
)

_DECLINE_PREPAID_NEG_RE = re.compile(
    r"\b(?:"
    r"don'?t\s+want\s+(?:to\s+)?(?:pay\s+)?(?:online|prepaid)|"
    r"do\s+not\s+want\s+(?:to\s+)?(?:pay\s+)?(?:online|prepaid)|"
    r"not\s+interested\s+in\s+(?:online|prepaid)|"
    r"no\s+(?:online|prepaid)|"
    r"(?:online|prepaid)\s+(?:nahi|nahin|mat|na\s+karo|karna\s+nahi)|"
    r"nahi\s+(?:online|prepaid)|"
    r"cash\s+hi|cash\s+only|only\s+cash"
    r")\b"
    r"|ऑनलाइन\s+नहीं|नकद\s+ही|ஆன்லைன்\s+வேண்டாம்",
    re.IGNORECASE,
)

_DISCOUNT_REFUND_RE = re.compile(
    r"\b(?:"
    r"discount|refund|cash\s*back|free\s+delivery|free\s+of\s+charge|money\s+back|compensat(?:e|ion)|"
    r"\d+\s*%\s*off|\brs\.?\s*\d+\s*off|rupees\s+off|chh?oot|pais[ae]\s+wapas|coupons?|vouchers?|promo\s*code|"
    r"offers?|gift\s*cards?"
    r")\b"
    r"|छूट|रिफंड|पैसे\s*वापस|कैशबैक|मुफ़्त|मुफ्त|मुआवज"
    r"|தள்ளுபடி|பணத்தை\s*திருப்பி|பணம்\s*திருப்பி|ரீஃபண்ட்|இலவச|கேஷ்பேக்",
    re.IGNORECASE,
)

_PREPAID_RE = re.compile(
    r"\b(?:"
    r"upi|pay\s+online|online\s+pay(?:ment)?|prepaid|payment\s+link|upi\s+link|"
    r"gpay|phonepe|paytm|net\s*banking|pay\s+now|did\s+not\s+have\s+cash|no\s+cash|"
    r"don'?t\s+have\s+cash|cash\s+nahi|paise\s+nahi|online\s+de"
    r")\b"
    r"|ऑनलाइन|यूपीआई|नकद\s+नहीं|कैश\s+नहीं|लिंक\s+भेज"
    r"|ஆன்லைன்|யுபிஐ|ரொக்கம்\s+இல்லை|பணம்\s+இல்லை|லிங்க்",
    re.IGNORECASE,
)

_REFUSE_RE = re.compile(
    r"\b(?:"
    r"never\s+ordered|didn'?t\s+order|did\s+not\s+order|not\s+ordered|"
    r"don'?t\s+want|do\s+not\s+want|don'?t\s+need|do\s+not\s+need|not\s+needed|"
    r"cancel|return\s+it|send\s+it\s+back|take\s+it\s+back|refuse|"
    r"order\s+(?:hi\s+)?nahi\s+kiya|nahi\s+chahiye|wapas\s+le\s+jao|wapas\s+bhej"
    r")\b"
    r"|ऑर्डर\s+नहीं\s+किया|ऑर्डर\s+नही\s+किया|नहीं\s+चाहिए|वापस\s+ले\s+जा|रद्द|कैंसल"
    r"|ஆர்டர்\s+செய்யவில்லை|வேண்டாம்|திருப்பி\s+அனுப்பு|ரத்து",
    re.IGNORECASE,
)

_ADDRESS_INTENT_RE = re.compile(
    r"\b(?:address|wrong\s+address|house\s+no|landmark|pincode|pin\s*code|full\s+address|ke\s+paas)\b"
    r"|पता|पिनकोड|के\s*पास|முகவரி|பின்கோடு|அருகில்",
    re.IGNORECASE,
)

_OFF_TOPIC_RE = re.compile(
    r"\b(?:"
    r"cricket|score|match|recommend|good\s+phone|accha\s+phone|weather|movie|news|"
    r"joke|recipe|song|jeeta|phone\s+batao|election|politics|president|prime\s+minister|"
    r"temperature|forecast|stock\s+market"
    r")\b"
    r"|मैच|जीता|फ़ोन\s*बताओ|மேட்ச்|ஜெயித்தார்",
    re.IGNORECASE,
)


_MAYBE_ADDRESS_RE = re.compile(
    r"\b(?:"
    r"address|pata|flat|house|plot|door|apt|apartment|villa|residency|heights|towers?|"
    r"society|lane|road|rd|street|st|avenue|cross|sector|block|nagar|colony|enclave|"
    r"extension|layout|phase|floor|ward|gali|marg|chowk|bazaar|mandir|temple|masjid|"
    r"church|school|hospital|bank|station|mall|depot|near|opposite|opp|behind|beside|"
    r"next\s+to|landmark|pincode|pin\s*code|pin|ghar|makan|ke\s+paas|ke\s+peeche|ke\s+samne"
    r")\b"
    r"|पता|मकान|फ्लैट|गली|नगर|कॉलोनी|सड़क|रोड|के\s*पास|के\s*पीछे|के\s*सामने|पिनकोड|मंदिर"
    r"|முகவரி|வீடு|பிளாட்|தெரு|நகர்|சாலை|அருகில்|பின்கோடு",
    re.IGNORECASE,
)


def looks_like_address(text: str) -> bool:
    """Broad check: True if a message may contain any address fragment in EN/Hinglish/HI/TA.
    Used to guarantee addresses never reach a third-party LLM."""
    if not text or not text.strip():
        return False
    if _MAYBE_ADDRESS_RE.search(text):
        return True
    if extract_pincode(text) is not None:
        return True
    parts = parse_address(text)
    return bool(parts.line1 or parts.landmark or parts.pincode)


def classify_intent(text: str) -> str:
    """Classify customer message intent using deterministic rules."""
    if not text or not text.strip():
        return "unclear"

    if is_stop(text):
        return "stop"
    if _IDENTITY_RE.search(text):
        return "who_are_you"
    if _ABUSE_RE.search(text):
        return "abuse"
    if _DISCOUNT_REFUND_RE.search(text):
        return "ask_discount_refund"
    if _PREPAID_RE.search(text):
        if _DECLINE_PREPAID_NEG_RE.search(text):
            return "decline_prepaid"
        return "accept_prepaid"
    if _REFUSE_RE.search(text):
        return "refuse_or_not_ordered"

    sr = parse_slot_request(text, date.today())
    addr = parse_address(text)
    if _ADDRESS_INTENT_RE.search(text):
        # "the address is correct, just come tomorrow evening" -> reschedule, not address update.
        if (sr.date is not None or sr.slot is not None) and addr.line1 is None and addr.landmark is None and addr.pincode is None:
            return "provide_slot"
        return "provide_address"
    if addr.line1 is not None or addr.landmark is not None:
        return "provide_address"
    if _OFF_TOPIC_RE.search(text):
        return "off_topic"

    if sr.date is not None or sr.slot is not None:
        return "provide_slot"

    return "unclear"
