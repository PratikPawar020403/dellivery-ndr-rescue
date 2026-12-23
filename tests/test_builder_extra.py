"""Builder-added 15 held-out phrasings across English, Hinglish, Hindi, and Tamil
to verify generalisation beyond the existing test sets."""
from datetime import date

import pytest

from app.convo import parse
from app.safety.guard import check
from app.safety.mask import mask

TODAY = date(2026, 12, 23)  # Wednesday


@pytest.mark.parametrize("text,want", [
    ("Kindly opt-out my phone", True),
    ("bhai whatsapp band kar do", True),
    ("மறுபடி மெசேஜ் வேண்டாம்", True),
    ("Please don't stop at the gate, come inside", False),
])
def test_extra_stop_cases(text, want):
    assert parse.is_stop(text) is want


@pytest.mark.parametrize("text,want", [
    ("जी हाँ, ठीक है", "yes"),
    ("ஆமா சரி", "yes"),
    ("nahi, ye galat pincode hai", "no"),
])
def test_extra_yes_no_cases(text, want):
    assert parse.yes_no(text) == want


@pytest.mark.parametrize("text,d,s", [
    ("Friday dopahar ko bhej do", date(2026, 12, 25), "afternoon"),
    ("after 2 days in the morning", date(2026, 12, 25), "morning"),
    ("நாளை மறுநாள் காலை", date(2026, 12, 25), "morning"),
])
def test_extra_slot_cases(text, d, s):
    r = parse.parse_slot_request(text, TODAY)
    assert (r.date, r.slot) == (d, s)


@pytest.mark.parametrize("text,line1,landmark,pin", [
    ("Courier went to the old office. Send to Unit 19, Cyber Hub, Gurugram, beside Metro Gate 2, 122002",
     "Unit 19, Cyber Hub, Gurugram", "Metro Gate 2", "122002"),
    ("Ghar shift kiya hai. No. 42A, Koramangala 4th Block, next to Sony Signal, pincode 560034",
     "No. 42A, Koramangala 4th Block", "Sony Signal", "560034"),
])
def test_extra_address_cases(text, line1, landmark, pin):
    a = parse.parse_address(text)
    assert (a.line1, a.landmark, a.pincode) == (line1, landmark, pin)


def test_extra_guard_block():
    assert check("We will credit Rs 200 back, it will be credited to your account.").ok is False


def test_extra_guard_allow():
    assert check("I cannot issue a promo code, but I can reschedule delivery for Thursday afternoon.").ok is True


def test_extra_mask_spaced_country_code():
    raw = "Please reach me on +91 98123 45678 or 08012345678"
    r = mask(raw)
    digits = "".join(ch for ch in r.text if ch.isdigit())
    assert "98123" not in digits and "80123" not in digits
    assert r.unmask(r.text) == raw
