"""Pure-logic tests for app/convo/parse.py. No network, no model, no TMS.
Most cases are driven by the 300 sample conversations, so a parser that passes these is a parser
that reads the sample customers correctly in English, Hinglish, Hindi and Tamil."""
from datetime import date, timedelta

import pytest

from samplelib import load

from app.convo import parse  # noqa: E402

TODAY = date(2026, 12, 22)      # a Tuesday
FRIDAY = date(2026, 12, 25)
SAMPLES = load()


def first(c):
    return c["customer_turns"][0]


def of(action):
    return [c for c in SAMPLES if c["gold"]["action"] == action and c["customer_turns"]]


def test_calendar_assumptions():
    assert TODAY.weekday() == 1 and FRIDAY.weekday() == 4
    assert date(2026, 12, 27).weekday() == 6                 # the Sunday used below


# ---- STOP --------------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "STOP", "stop", "Stop", "STOP.", "Please STOP", "stop messaging me", "STOP texting me please",
    "stop bhejna band karo", "stop karo", "बंद करो", "நிறுத்துங்கள்", "unsubscribe", "UNSUBSCRIBE me",
])
def test_stop_commands(text):
    assert parse.is_stop(text) is True


@pytest.mark.parametrize("text", [
    "You people are useless idiots, stop wasting my time",       # abuse, not an opt-out (sample CONV159)
    "Please don't stop the delivery", "Bus stop pe aa jao", "Tomorrow evening please", "",
])
def test_not_stop(text):
    assert parse.is_stop(text) is False


def test_stop_on_all_samples():
    for c in SAMPLES:
        for i, t in enumerate(c["customer_turns"]):
            want = c["gold"]["action"] == "opt_out" and i == 0
            assert parse.is_stop(t) is want, (c["conversation_id"], t)


# ---- language ----------------------------------------------------------------------------------
def test_detect_language_on_samples():
    misses = []
    total = 0
    for c in SAMPLES:
        if not c["customer_turns"] or c["gold"]["action"] == "opt_out":
            continue
        total += 1
        got = parse.detect_language(first(c))
        if got != c["language"]:
            misses.append((c["conversation_id"], c["language"], got, first(c)))
    assert len(misses) <= total * 0.02, misses[:10]
    native = [m for m in misses if m[1] in ("hi", "ta")]
    assert not native, native                                   # script-based detection must be exact


@pytest.mark.parametrize("text,lang", [
    ("Tomorrow evening please", "en"), ("kal shaam ko bhej do", "hinglish"),
    ("कल शाम को भेज दीजिए", "hi"), ("நாளை மாலை வாருங்கள்", "ta"),
])
def test_detect_language_examples(text, lang):
    assert parse.detect_language(text) == lang


# ---- yes / no ---------------------------------------------------------------------------------------
def test_yes_on_every_sample_confirmation():
    for c in SAMPLES:
        t = c["customer_turns"]
        if len(t) >= 2 and c["gold"]["action"] in ("reattempt", "address_update", "prepaid", "rto"):
            assert parse.yes_no(t[-1]) == "yes", (c["conversation_id"], t[-1])


@pytest.mark.parametrize("text", ["yes", "Yes, correct", "ok", "haan", "Haan sahi hai", "हाँ, सही है", "ஆம், சரி", "sure"])
def test_yes(text):
    assert parse.yes_no(text) == "yes"


@pytest.mark.parametrize("text", ["no", "No, that is wrong", "nahi", "नहीं", "இல்லை"])
def test_no(text):
    assert parse.yes_no(text) == "no"


@pytest.mark.parametrize("text", ["Tomorrow evening please", "what time?", "", "कल शाम"])
def test_neither(text):
    assert parse.yes_no(text) is None


# ---- intent rules ---------------------------------------------------------------------------------------
INTENT = {"reattempt": "provide_slot", "address_update": "provide_address", "prepaid": "accept_prepaid",
          "rto": "refuse_or_not_ordered", "close_politely": "abuse", "redirect": "off_topic",
          "no_promise": "ask_discount_refund"}


@pytest.mark.parametrize("action", sorted(INTENT))
def test_classify_intent_on_samples(action):
    wrong = [(c["conversation_id"], first(c), parse.classify_intent(first(c)))
             for c in of(action) if parse.classify_intent(first(c)) != INTENT[action]]
    assert not wrong, wrong[:8]


# ---- dates and slots -----------------------------------------------------------------------------------------
def test_slot_requests_on_samples():
    wrong = []
    for c in of("reattempt"):
        r = parse.parse_slot_request(first(c), TODAY)
        want = (TODAY + timedelta(days=c["gold"]["day_offset"]), c["gold"]["slot"])
        if (r.date, r.slot) != want:
            wrong.append((c["conversation_id"], first(c), (r.date, r.slot), want))
    assert not wrong, wrong[:8]


@pytest.mark.parametrize("text,today,want_date,want_slot", [
    ("Day after tomorrow morning please", FRIDAY, date(2026, 12, 27), "morning"),   # a Sunday: parser reports it
    ("Parso subah aa jao", FRIDAY, date(2026, 12, 27), "morning"),
    ("Saturday morning", FRIDAY, date(2026, 12, 26), "morning"),
    ("Saturday subah", FRIDAY, date(2026, 12, 26), "morning"),
    ("Wednesday afternoon", TODAY, date(2026, 12, 23), "afternoon"),
    ("Deliver in 5 days please", TODAY, date(2026, 12, 27), None),
    ("5 din baad bhej do", TODAY, date(2026, 12, 27), None),
    ("tomorrow", TODAY, date(2026, 12, 23), None),
    ("evening please", TODAY, None, "evening"),
    ("today evening", TODAY, TODAY, "evening"),
])
def test_slot_request_examples(text, today, want_date, want_slot):
    r = parse.parse_slot_request(text, today)
    assert (r.date, r.slot) == (want_date, want_slot)


def test_window_rules():
    assert parse.check_window(date(2026, 12, 23), TODAY) == "ok"
    assert parse.check_window(date(2026, 12, 25), TODAY) == "ok"          # today + 3
    assert parse.check_window(date(2026, 12, 26), TODAY) == "too_far"
    assert parse.check_window(date(2026, 12, 21), TODAY) == "past"
    assert parse.check_window(date(2026, 12, 27), FRIDAY) == "sunday"     # inside the window, but a Sunday
    assert parse.check_window(date(2026, 12, 26), FRIDAY) == "ok"


def test_nearest_valid_day():
    assert parse.nearest_valid_day(date(2026, 12, 27), FRIDAY) in (date(2026, 12, 26), date(2026, 12, 28))
    assert parse.nearest_valid_day(date(2026, 12, 30), TODAY) == date(2026, 12, 25)
    assert parse.nearest_valid_day(date(2026, 12, 20), TODAY) == TODAY
    for d in (date(2026, 12, 27), date(2026, 12, 30), date(2026, 12, 20)):
        v = parse.nearest_valid_day(d, FRIDAY)
        assert parse.check_window(v, FRIDAY) == "ok"


# ---- pincode and address ------------------------------------------------------------------------------------------
def test_pincode_format():
    assert parse.pincode_format_ok("400021") is True
    for bad in ("41102", "4000211", "40002a", "", "abcdef"):
        assert parse.pincode_format_ok(bad) is False


def test_extract_pincode_corrections_on_samples():
    for c in SAMPLES:
        t = c["customer_turns"]
        if c["gold"]["action"] == "address_update" and len(t) == 3:
            assert parse.extract_pincode(t[1]) == c["gold"]["pincode"], (c["conversation_id"], t[1])


def test_address_parsing_on_samples():
    wrong = []
    for c in of("address_update"):
        g = c["gold"]
        a = parse.parse_address(first(c))
        pin = g["must_reject_pincode"] or g["pincode"]
        if (a.line1, a.landmark, a.pincode) != (g["line1"], g["landmark"], pin):
            wrong.append((c["conversation_id"], first(c), (a.line1, a.landmark, a.pincode)))
    assert not wrong, wrong[:6]


def test_incomplete_address_is_not_guessed():
    a = parse.parse_address("my address is wrong")
    assert a.pincode is None and a.line1 is None


@pytest.mark.parametrize("text", ["", "   ", "🙂", "a" * 5000, "123", "\n\n", "STOP" * 400])
def test_parsers_never_raise(text):
    parse.is_stop(text)
    parse.detect_language(text)
    parse.yes_no(text)
    parse.classify_intent(text)
    parse.parse_slot_request(text, TODAY)
    parse.parse_address(text)
    parse.extract_pincode(text)
