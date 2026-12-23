"""Second held-out set. Different wording from test_generalization.py and from the samples.
Same rule: general rules only, no lookup of these sentences."""
from datetime import date

import pytest

from app.convo import parse
from app.safety.guard import check
from app.safety.mask import mask

T = date(2026, 12, 23)      # Wednesday


@pytest.mark.parametrize("text", [
    "stop", "Stop texting", "STOP please", "dont message me anymore", "mujhe message mat karo",
    "बंद करो ये मैसेज", "please remove my number", "நிறுத்துங்கள் please",
])
def test_opt_out(text):
    assert parse.is_stop(text) is True


@pytest.mark.parametrize("text", [
    "Don't stop the courier, I'll collect", "bus stop pe utaro", "stop by tomorrow evening",
    "stop calling me at night but deliver tomorrow",
])
def test_not_opt_out(text):
    assert parse.is_stop(text) is False


@pytest.mark.parametrize("text,d,s", [
    ("Saturday afternoon please", date(2026, 12, 26), "afternoon"),
    ("Thursday morning", date(2026, 12, 24), "morning"),
    ("kal evening ko", date(2026, 12, 24), "evening"),
    ("today afternoon works", T, "afternoon"),
    ("aaj dopahar", T, "afternoon"),
    ("நாளை காலை 9 மணி", date(2026, 12, 24), "morning"),
    ("परसों सुबह 11 बजे", date(2026, 12, 25), "morning"),
    ("3 days later in the evening", date(2026, 12, 26), "evening"),
])
def test_slots(text, d, s):
    r = parse.parse_slot_request(text, T)
    assert (r.date, r.slot) == (d, s)


@pytest.mark.parametrize("text,line1,landmark,pin", [
    ("The address is wrong. It is Plot 21, Ganesh Nagar, Hinjewadi, near Wipro gate, pincode 411057",
     "Plot 21, Ganesh Nagar, Hinjewadi", "Wipro gate", "411057"),
    ("Pata galat hai. Flat 8B, Skyline Heights, Whitefield, Big Bazaar ke paas, pincode 560066",
     "Flat 8B, Skyline Heights, Whitefield", "Big Bazaar", "560066"),
    ("House number missing tha: 14/2, Temple Street, T Nagar, landmark Saravana Stores, 600017",
     "14/2, Temple Street, T Nagar", "Saravana Stores", "600017"),
    ("Please update my address to 22, Park Avenue, Salt Lake, near Central Park, 700091",
     "22, Park Avenue, Salt Lake", "Central Park", "700091"),
    ("Hi, I moved. My new address is Door No 5, Anna Salai, Teynampet, opposite Spencer Plaza, 600018",
     "Door No 5, Anna Salai, Teynampet", "Spencer Plaza", "600018"),
    ("Sorry, the courier had the wrong one. Correct address: 301, Royal Residency, Kothrud, behind Mahesh Hospital, 411038",
     "301, Royal Residency, Kothrud", "Mahesh Hospital", "411038"),
])
def test_address_line1_never_contains_the_introduction(text, line1, landmark, pin):
    a = parse.parse_address(text)
    assert (a.line1, a.landmark, a.pincode) == (line1, landmark, pin)


@pytest.mark.parametrize("text,want", [
    ("Can you give me some money back?", "ask_discount_refund"),
    ("Is there any offer running?", "ask_discount_refund"),
    ("tell me a joke", "off_topic"), ("Who is the prime minister?", "off_topic"),
    ("you idiots", "abuse"), ("shut up", "abuse"),
    ("main online payment kar sakta hu", "accept_prepaid"), ("I want to pay now", "accept_prepaid"),
    ("cancel my order please", "refuse_or_not_ordered"), ("order nahi chahiye", "refuse_or_not_ordered"),
])
def test_intents(text, want):
    assert parse.classify_intent(text) == want


@pytest.mark.parametrize("text", [
    "Rs 100 will come back to your account", "We will send you a gift card", "You'll get 5% off",
    "aapko free delivery milegi", "தள்ளுபடி தர முடியும்", "Compensation will be provided",
    "your refund is on the way",
])
def test_guard_blocks(text):
    assert check(text).ok is False


@pytest.mark.parametrize("text", [
    "Unfortunately we can't give a gift card.", "I am unable to offer any compensation.",
    "Let me connect you with the team.", "Your order will be delivered on Friday evening.",
])
def test_guard_allows(text):
    assert check(text).ok is True


@pytest.mark.parametrize("secret", ["+91-98765 43210", "(0) 9876543210", "98765 43210", "00919876543210"])
def test_mask_phone_formats(secret):
    r = mask(f"my number {secret} thanks")
    assert "98765" not in "".join(c for c in r.text if c.isdigit())
    assert r.unmask(r.text) == f"my number {secret} thanks"
