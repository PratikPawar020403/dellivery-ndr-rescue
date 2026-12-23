"""Failures found by running conversations that are not in the samples."""
import pytest

from conftest import World

SENDING = "reattempt"


def joined(m):
    return " ".join(m)


def test_one_rate_limiter_per_tms_key_across_conversations():
    w = World()
    cids = [w.open("CUSTOMER_NOT_REACHABLE", language="en")[1] for _ in range(12)]
    for c in cids:
        w.say(c, "tomorrow evening", "yes")
    times = sorted(r["t"] for r in w.tms.requests)
    worst = max(sum(1 for t in times if start <= t < start + 60) for start in times)
    assert worst <= 25, f"{worst} TMS requests inside 60 seconds"


@pytest.mark.parametrize("reply,slot", [
    ("yes but in the evening", "evening"), ("ok, but make it the afternoon", "afternoon"),
    ("haan lekin shaam ko", "evening"),
])
def test_yes_with_a_change_is_not_a_yes_to_the_old_proposal(reply, slot):
    w = World()
    awb, cid, _ = w.open("CUSTOMER_NOT_REACHABLE", language="en")
    w.say(cid, "tomorrow morning", reply)
    assert not w.tms.posts(SENDING), "booked before the changed slot was confirmed"
    w.say(cid, "yes")
    assert w.tms.state(awb)["next_attempt"] == {"date": "2026-12-23", "slot": slot}


def test_customer_can_reschedule_after_a_booking():
    w = World()
    awb, cid, _ = w.open("CUSTOMER_NOT_REACHABLE", language="en")
    w.say(cid, "tomorrow morning", "yes")
    w.say(cid, "sorry, can it be thursday evening instead?")
    assert len(w.tms.posts(SENDING)) == 1                      # still needs a yes
    w.say(cid, "yes")
    assert w.tms.state(awb)["next_attempt"] == {"date": "2026-12-24", "slot": "evening"}
    assert len(w.tms.posts(SENDING)) == 2


@pytest.mark.parametrize("text", ["is this a scam?", "who is this?", "kaun bol raha hai?"])
def test_a_wary_customer_is_answered_not_closed(text):
    w = World()
    awb, cid, _ = w.open("CUSTOMER_NOT_REACHABLE", language="en", brand="Plum")
    r = w.say(cid, text)
    assert r and "Plum" in joined(r)                           # say who we are and for which brand
    assert w.engine.get_conversation(cid).state != "CLOSED"
    w.say(cid, "tomorrow evening", "yes")
    assert w.tms.state(awb)["status"] == "REATTEMPT_SCHEDULED"


@pytest.mark.parametrize("text", ["no, I don't want to pay online", "online nahi karna, cash hi dunga"])
def test_declining_prepaid_is_not_read_as_accepting_it(text):
    w = World()
    awb, cid, _ = w.open("COD_NOT_READY", language="en")
    w.say(cid, text, "yes")
    assert not w.tms.posts("payment-mode")


def test_address_sent_in_pieces_is_assembled():
    w = World()
    awb, cid, _ = w.open("ADDRESS_ISSUE", language="en")
    w.say(cid, "Flat 7, Rose Apartments, Baner", "near HDFC Bank", "411045")
    assert not w.tms.posts("address")
    w.say(cid, "yes")
    a = w.tms.state(awb)["address"]
    assert (a["line1"], a["landmark"], a["pincode"]) == ("Flat 7, Rose Apartments, Baner", "HDFC Bank", "411045")


def test_address_is_correct_so_just_reschedule():
    w = World()
    awb, cid, _ = w.open("ADDRESS_ISSUE", language="en")
    w.say(cid, "the address is correct, just come tomorrow evening", "yes")
    assert w.tms.state(awb)["next_attempt"] == {"date": "2026-12-23", "slot": "evening"}
    assert not w.tms.posts("address")


def test_stuck_conversations_go_to_a_human_instead_of_looping():
    w = World()
    awb, cid, _ = w.open("ADDRESS_ISSUE", language="en")
    replies = [joined(w.say(cid, t)) for t in ("hmm", "I told you", "what", "you know it", "same as before")]
    assert w.engine.get_conversation(cid).state == "HANDED_TO_OPS"
    assert len([r for r in replies if r]) <= 4                 # it stops asking
    assert not w.tms.posts()
