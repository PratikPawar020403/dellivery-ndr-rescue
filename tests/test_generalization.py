"""Held-out phrasings that are NOT in the 300 samples. Hidden conversations will not repeat the samples
word for word, so the rules must generalise. Fix the rules, never these strings' specific wording
(no lookup tables of sample or test sentences)."""
from datetime import date

import pytest

from app.convo import parse
from app.safety.guard import check
from app.safety.mask import mask

T = date(2026, 12, 22)      # Tuesday
F = date(2026, 12, 25)      # Friday


# ---- STOP: legal, so misses here matter most ----------------------------------------------------
@pytest.mark.parametrize("text", [
    "Stop", "STOP!", "stop it, don't message me again", "Please stop sending messages", "don't text me",
    "unsubscribe", "STOP sending me messages", "रुकिए STOP", "मैसेज भेजना बंद करो", "message mat bhejo",
    "இனி மெசேஜ் அனுப்பாதீர்கள்", "நிறுத்து", "stop kar do", "STOP STOP",
])
def test_opt_out_phrasings(text):
    assert parse.is_stop(text) is True


@pytest.mark.parametrize("text", [
    "Stop the delivery, I changed my address", "stop wasting my time", "bus stop ke paas",
    "Please do not stop calling me about my order", "non stop calls aa rahe hain",
])
def test_not_opt_out(text):
    assert parse.is_stop(text) is False


# ---- confirmations -----------------------------------------------------------------------------------
@pytest.mark.parametrize("text,want", [
    ("yes please", "yes"), ("Yeah ok", "yes"), ("correct", "yes"), ("theek hai", "yes"), ("ji haan", "yes"),
    ("हाँ ठीक है", "yes"), ("सही है", "yes"), ("சரி", "yes"), ("ஆமாம்", "yes"), ("confirm", "yes"),
    ("nope", "no"), ("not correct", "no"), ("galat hai", "no"), ("nahi nahi", "no"), ("नहीं, गलत है", "no"),
    ("வேண்டாம்", "no"), ("இல்லை தவறு", "no"), ("what is the time", None), ("kal subah", None),
])
def test_confirmation_phrasings(text, want):
    assert parse.yes_no(text) == want


# ---- slots -----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,today,d,s", [
    ("Can you come on Thursday evening?", T, date(2026, 12, 24), "evening"),
    ("Friday morning would be fine", T, date(2026, 12, 25), "morning"),
    ("aaj shaam ko aa jao", T, T, "evening"),
    ("kal subah 10 baje", T, date(2026, 12, 23), "morning"),
    ("Tomorrow afternoon, around 2 pm", T, date(2026, 12, 23), "afternoon"),
    ("परसों दोपहर", T, date(2026, 12, 24), "afternoon"),
    ("நாளை மாலை", T, date(2026, 12, 23), "evening"),
    ("இன்று மாலை", T, T, "evening"),
    ("day after tomorrow, any time", T, date(2026, 12, 24), None),
    ("next monday morning", F, date(2026, 12, 28), "morning"),
    ("in 2 days afternoon", T, date(2026, 12, 24), "afternoon"),
    ("2 din baad shaam", T, date(2026, 12, 24), "evening"),
])
def test_slot_phrasings(text, today, d, s):
    r = parse.parse_slot_request(text, today)
    assert (r.date, r.slot) == (d, s)


# ---- intents (used when the model is unavailable) ---------------------------------------------------------------
@pytest.mark.parametrize("text,want", [
    ("I didn't order this at all", "refuse_or_not_ordered"),
    ("Please take it back, I don't need it", "refuse_or_not_ordered"),
    ("mujhe nahi chahiye, wapas bhej do", "refuse_or_not_ordered"),
    ("Can I pay by UPI?", "accept_prepaid"),
    ("main online pay kar dunga", "accept_prepaid"),
    ("ऑनलाइन पेमेंट कर दूँगा", "accept_prepaid"),
    ("You are a fraud company", "abuse"),
    ("tum sab chor ho", "abuse"),
    ("bakwas company hai", "abuse"),
    ("who will win the election", "off_topic"),
    ("what's the weather", "off_topic"),
    ("Give me a refund first", "ask_discount_refund"),
    ("any coupon or free delivery?", "ask_discount_refund"),
    ("cashback milega kya", "ask_discount_refund"),
    ("பணத்தை திருப்பி கொடுங்கள்", "ask_discount_refund"),
])
def test_intent_phrasings(text, want):
    assert parse.classify_intent(text) == want


# ---- address: a WRONG line1 gets written to the courier's app, so this is a correctness bug, not polish ------------------
@pytest.mark.parametrize("text,line1,landmark,pin", [
    ("My address is wrong. Flat 12, Lotus Towers, MG Road, near City Mall, pincode 560001",
     "Flat 12, Lotus Towers, MG Road", "City Mall", "560001"),
    ("Address is B-4, Sunrise Society, Baner, landmark Axis Bank, 411045",
     "B-4, Sunrise Society, Baner", "Axis Bank", "411045"),
    ("Sorry, wrong pincode earlier. New address: House 7, Rose Lane, Indiranagar, near Metro Station, 560038",
     "House 7, Rose Lane, Indiranagar", "Metro Station", "560038"),
    ("Ghar ka number nahi tha. Flat 9, Shiv Colony, Hadapsar, Reliance Fresh ke paas, pincode 411028",
     "Flat 9, Shiv Colony, Hadapsar", "Reliance Fresh", "411028"),
])
def test_address_phrasings_do_not_leak_the_intro_into_line1(text, line1, landmark, pin):
    a = parse.parse_address(text)
    assert (a.line1, a.landmark, a.pincode) == (line1, landmark, pin)


def test_hindi_address_pincode():
    assert parse.parse_address("पता गलत है। फ्लैट 5, गांधी नगर, मंदिर के पास, पिनकोड 302001").pincode == "302001"


# ---- guard: the agent must never promise ---------------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "We will give you a full refund", "You get Rs 50 off on your next order",
    "Delivery will be free of charge", "We can offer you a coupon", "Your money will be returned to you",
    "hum aapko paisa wapas kar denge", "aapko cashback milega", "ஒரு தள்ளுபடி கிடைக்கும்",
    "You will receive a voucher", "No delivery charges for you", "We'll waive the fee",
])
def test_guard_blocks_more_promises(text):
    assert check(text).ok is False


@pytest.mark.parametrize("text", [
    "We cannot offer any discount or refund.", "Sorry, I'm not able to promise a refund.",
    "Your delivery is booked for Wednesday morning.", "Aapka order wapas bhej diya jayega.",
    "Please share the pincode.", "I can't help with coupons, but I can book a new slot.",
])
def test_guard_allows_refusals_and_normal_text(text):
    assert check(text).ok is True


# ---- mask ---------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("secret", ["98765-43210", "09876543210", "+91 9876543210", "98765 43210", "9876543210"])
def test_mask_every_phone_format(secret):
    r = mask(f"Call me on {secret} please", known_name=None)
    digits = "".join(ch for ch in secret if ch.isdigit())
    assert digits[-10:] not in "".join(ch for ch in r.text if ch.isdigit())
    assert r.unmask(r.text) == f"Call me on {secret} please"


def test_mask_name_email_and_pin_together():
    t = "I'm Rahul Verma, rahul.v@mail.co.in, pin 560001"
    r = mask(t, known_name="Rahul Verma")
    for s in ("Rahul", "Verma", "rahul.v@mail.co.in", "560001"):
        assert s not in r.text
