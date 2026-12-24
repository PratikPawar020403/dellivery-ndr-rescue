"""G2: each brand's `tone` and `languages` in brands.yaml must change what the customer receives."""
import pytest

from conftest import World
from samplelib import script_ok

REASONS = ["CUSTOMER_NOT_REACHABLE", "FUTURE_DELIVERY_REQUESTED", "ADDRESS_ISSUE",
           "COD_NOT_READY", "CUSTOMER_REFUSED"]
LANGS = ["en", "hinglish", "hi", "ta"]


def world(**cfg):
    return World(brands={"Wakefit": cfg})


def opening(w, reason="CUSTOMER_NOT_REACHABLE", language="en"):
    _, cid, msgs = w.open(reason, language=language)
    assert len(msgs) == 1
    return cid, msgs[0]


@pytest.mark.parametrize("reason", REASONS)
@pytest.mark.parametrize("lang", LANGS)
def test_tone_changes_the_opener(reason, lang):
    from app.safety import guard
    _, formal = opening(world(tone="formal"), reason, lang)
    _, friendly = opening(world(tone="friendly"), reason, lang)
    assert formal != friendly
    for text in (formal, friendly):
        assert "Wakefit" in text
        assert script_ok(lang, text)
        assert guard.check(text).ok


@pytest.mark.parametrize("preferred", ["hi", "ta"])
def test_disallowed_preferred_language_falls_back_to_the_first_listed(preferred):
    _, text = opening(world(languages=["en"]), language=preferred)
    assert script_ok("en", text)


def test_first_listed_language_is_the_fallback():
    _, got = opening(world(languages=["hinglish", "en"]), language="ta")
    _, want = opening(world(languages=["hinglish", "en"]), language="hinglish")
    assert got == want


def test_unknown_language_opener_uses_only_allowed_languages():
    _, text = opening(world(languages=["en"]), language=None)
    assert script_ok("en", text)


def test_customer_in_a_disallowed_language_is_understood_but_answered_in_an_allowed_one():
    w = world(languages=["en"])
    cid, _ = opening(w)
    replies = w.say(cid, "बंद करो")
    assert len(replies) == 1 and script_ok("en", replies[0])
    assert w.engine.get_conversation(cid).state == "OPTED_OUT"


def test_replies_and_reminder_stay_in_allowed_languages():
    w = world(languages=["en"])
    cid, _ = opening(w, language="ta")
    w.clock.advance(31 * 60)
    reminders = [text for c, text in w.engine.tick() if c == cid]
    assert len(reminders) == 1 and script_ok("en", reminders[0])


def test_allowed_languages_are_left_alone():
    _, text = opening(world(languages=["en", "ta"]), language="ta")
    assert script_ok("ta", text)
