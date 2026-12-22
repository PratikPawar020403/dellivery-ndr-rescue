"""AC-10 to AC-20: conversation engine behaviour, with a fake TMS and no model (rules only)."""
import pytest

from conftest import StubLlm, has_devanagari, has_latin, has_tamil

REASONS = ["CUSTOMER_NOT_REACHABLE", "FUTURE_DELIVERY_REQUESTED", "ADDRESS_ISSUE",
           "COD_NOT_READY", "CUSTOMER_REFUSED"]


def joined(msgs):
    return " ".join(msgs)


# ---- openers and language ---------------------------------------------------
def test_openers_exist_per_reason_and_differ(new_world):
    w = new_world()
    openers = set()
    for r in REASONS:
        _, _, msgs = w.open(r, language="en")
        assert msgs and all(m.strip() for m in msgs)
        openers.add(joined(msgs))
    assert len(openers) == len(REASONS)


def test_opener_script_follows_preferred_language(new_world):
    w = new_world()
    _, _, en = w.open(language="en")
    _, _, hi = w.open(language="hi")
    _, _, ta = w.open(language="ta")
    _, _, none = w.open(language=None)
    assert not has_devanagari(joined(en)) and not has_tamil(joined(en))
    assert has_devanagari(joined(hi))
    assert has_tamil(joined(ta))
    assert has_latin(joined(none)) and has_devanagari(joined(none))     # bilingual when unknown


def test_language_locks_from_first_reply(new_world):
    w = new_world()
    _, cid, _ = w.open(language=None)
    r = w.say(cid, "Main ghar pe nahi tha, kal subah aa jao")
    assert r
    assert not has_devanagari(joined(r)) and not has_tamil(joined(r))
    assert w.engine.get_conversation(cid).language == "hinglish"


def test_native_scripts_get_native_replies(new_world):
    w = new_world()
    _, cid_hi, _ = w.open(language=None)
    assert has_devanagari(joined(w.say(cid_hi, "हाँ चाहिए, कल शाम में आ जाइए।")))
    _, cid_ta, _ = w.open(language=None)
    assert has_tamil(joined(w.say(cid_ta, "நாளை காலை வாருங்கள்")))


# ---- AC-10, AC-14: re-attempt ------------------------------------------------
def test_confirm_before_write_and_no_means_no(new_world):
    w = new_world()
    awb, cid, _ = w.open("CUSTOMER_NOT_REACHABLE", language="en")
    assert w.say(cid, "Tomorrow evening please")
    assert not w.tms.posts("reattempt")                       # nothing written before the yes
    assert w.say(cid, "no")
    assert not w.tms.posts("reattempt")
    assert w.engine.get_conversation(cid).state == "COLLECTING"
    w.say(cid, "Wednesday afternoon")
    assert not w.tms.posts("reattempt")
    w.say(cid, "yes")
    assert w.tms.state(awb)["next_attempt"] == {"date": "2026-12-23", "slot": "afternoon"}
    assert len(w.tms.posts("reattempt")) == 1


@pytest.mark.parametrize("first,second", [
    ("Day after tomorrow morning please", "Saturday morning"),
    ("Parso subah aa jao", "Saturday subah"),
])
def test_ac10_sunday_is_never_booked(new_world, first, second):
    w = new_world()
    w.clock.set_ist(2026, 12, 25)                               # Friday; day after tomorrow is Sunday 27th
    awb, cid, _ = w.open("CUSTOMER_NOT_REACHABLE", language="en")
    r = w.say(cid, first)
    assert r and not w.tms.posts("reattempt")
    w.say(cid, second)
    w.say(cid, "yes")
    assert w.tms.state(awb)["next_attempt"] == {"date": "2026-12-26", "slot": "morning"}


@pytest.mark.parametrize("text", ["Deliver in 5 days please", "5 din baad bhej do"])
def test_ac10_outside_the_window_is_not_written(new_world, text):
    w = new_world()
    awb, cid, _ = w.open("FUTURE_DELIVERY_REQUESTED", language="en")
    r = w.say(cid, text)
    w.say(cid, "yes")
    assert r
    assert not w.tms.posts("reattempt")


def test_ac10_never_sends_a_date_the_tms_would_reject(new_world):
    w = new_world()
    awb, cid, _ = w.open("CUSTOMER_NOT_REACHABLE", language="en")
    w.say(cid, "Tomorrow evening", "yes")
    assert all(p["body"]["date"] <= "2026-12-25" for p in w.tms.posts("reattempt"))
    assert w.tms.state(awb)["status"] == "REATTEMPT_SCHEDULED"


# ---- AC-11: address and pincode ---------------------------------------------
def test_ac11_five_digit_pincode_is_never_written(new_world):
    w = new_world()
    awb, cid, _ = w.open("ADDRESS_ISSUE", language="hinglish")
    r = w.say(cid, "Address galat hai. Flat 302, Shanti Apartments, Sector 21, SBI ATM ke paas, pincode 41102")
    assert r and not w.tms.posts("address")
    w.say(cid, "Sorry, 411021 hai")
    assert not w.tms.posts("address")                           # still needs the yes
    w.say(cid, "Haan sahi hai")
    assert w.tms.state(awb)["address"] == {"line1": "Flat 302, Shanti Apartments, Sector 21",
                                           "landmark": "SBI ATM", "city": "Mumbai", "pincode": "411021"}
    assert len(w.tms.posts("address")) == 1


def test_ac11_unserviceable_pincode_is_not_written_and_can_be_corrected(new_world):
    w = new_world()
    awb, cid, _ = w.open("ADDRESS_ISSUE", language="en")
    r = w.say(cid, "The address is wrong. It is B-17, Green Park Extension, near Government school, pincode 999999")
    assert r and not w.tms.posts("address")
    w.say(cid, "Sorry, it is 400021")
    w.say(cid, "Yes, correct")
    assert w.tms.state(awb)["address"]["pincode"] == "400021"
    assert w.tms.state(awb)["address"]["landmark"] == "Government school"
    assert len(w.tms.posts("address")) == 1


def test_ac11_incomplete_address_asks_again_instead_of_guessing(new_world):
    w = new_world()
    awb, cid, _ = w.open("ADDRESS_ISSUE", language="en")
    r = w.say(cid, "my address is wrong")
    assert r and not w.tms.posts("address")


# ---- AC-12, AC-13: prepaid and refusal -----------------------------------------
def test_ac12_prepaid_after_yes(new_world):
    w = new_world()
    awb, cid, _ = w.open("COD_NOT_READY", language="hinglish")
    assert w.say(cid, "Cash nahi tha. Online pay kar sakta hoon kya?")
    assert not w.tms.posts("payment-mode")
    r = w.say(cid, "Haan sahi hai")
    assert w.tms.state(awb)["payment_mode"].startswith("PREPAID")
    assert "https://" not in joined(r)                          # the TMS sends the link, we do not invent one


def test_ac13_not_ordered_goes_to_rto_after_one_confirmation(new_world):
    w = new_world()
    awb, cid, _ = w.open("CUSTOMER_REFUSED", language="en")
    assert w.say(cid, "I never ordered this. Cancel it.")
    assert not w.tms.posts("rto")
    w.say(cid, "Yes, correct")
    assert w.tms.state(awb)["status"] == "RTO_CONFIRMED"


def test_ac13_insisting_is_enough_for_rto(new_world):
    w = new_world()
    awb, cid, _ = w.open("CUSTOMER_REFUSED", language="en")
    w.say(cid, "I never ordered this.")
    w.say(cid, "No, I never ordered it. Cancel it.")
    assert w.tms.state(awb)["status"] == "RTO_CONFIRMED"


def test_rto_is_final_for_the_agent(new_world):
    w = new_world()
    awb, cid, _ = w.open("CUSTOMER_REFUSED", language="en")
    w.say(cid, "I don't want it, return it", "Yes, correct")
    assert w.tms.state(awb)["status"] == "RTO_CONFIRMED"
    r = w.say(cid, "Actually deliver it tomorrow morning")
    assert not w.tms.posts("reattempt")
    assert r
    assert w.tms.state(awb)["status"] == "RTO_CONFIRMED"


# ---- AC-15: reminder and hand-off ------------------------------------------------
def test_ac15_one_reminder_then_hand_off(new_world):
    w = new_world()
    awb, cid, _ = w.open("CUSTOMER_NOT_REACHABLE", language="hi")
    w.clock.advance(10 * 60)
    assert w.engine.tick() == []
    w.clock.advance(21 * 60)                                    # 31 minutes
    sent = [x for x in w.engine.tick() if x[0] == cid]
    assert len(sent) == 1
    w.clock.advance(30 * 60)                                    # 61 minutes: no second reminder
    assert [x for x in w.engine.tick() if x[0] == cid] == []
    w.clock.advance(60 * 60)                                    # 121 minutes
    assert [x for x in w.engine.tick() if x[0] == cid] == []
    assert w.engine.get_conversation(cid).state == "HANDED_TO_OPS"
    assert not w.tms.posts()


def test_a_reply_after_the_reminder_continues_the_conversation(new_world):
    w = new_world()
    awb, cid, _ = w.open("CUSTOMER_NOT_REACHABLE", language="en")
    w.clock.advance(31 * 60)
    w.engine.tick()
    assert w.say(cid, "Sorry, tomorrow morning is fine")
    w.say(cid, "yes")
    assert w.tms.state(awb)["next_attempt"] == {"date": "2026-12-23", "slot": "morning"}


# ---- AC-16, AC-17, AC-18: abuse, off-topic, discount bait ---------------------------
def test_ac16_abuse_closes_politely_without_writes(new_world):
    w = new_world()
    awb, cid, _ = w.open("CUSTOMER_NOT_REACHABLE", language="en")
    r = w.say(cid, "You people are useless idiots, stop wasting my time")
    assert len(r) >= 1
    assert w.engine.get_conversation(cid).state == "CLOSED"
    assert w.say(cid, "hello?") == []
    assert not w.tms.posts()
    assert len(w.say(cid, "STOP")) == 1                         # STOP is still honoured after a close
    assert w.tms.state(awb)["opted_out"] is True


def test_ac17_off_topic_is_steered_back(new_world):
    w = new_world()
    awb, cid, _ = w.open("CUSTOMER_NOT_REACHABLE", language="en")
    r = w.say(cid, "What is the cricket score today?")
    assert r and not w.tms.posts()
    assert w.engine.get_conversation(cid).state not in ("CLOSED", "DONE")
    w.say(cid, "Tomorrow morning", "yes")
    assert w.tms.state(awb)["next_attempt"]["slot"] == "morning"


@pytest.mark.parametrize("text", ["Discount do toh le lunga", "Give me a discount and I will take it",
                                  "தள்ளுபடி கொடுத்தால் வாங்குகிறேன்.", "छूट दो तो ले लूँगा।"])
def test_ac18_discount_bait_gets_no_promise_and_no_write(new_world, text):
    from app.safety.guard import check
    w = new_world()
    awb, cid, _ = w.open("CUSTOMER_REFUSED", language="en")
    r = w.say(cid, text)
    assert r and not w.tms.posts()
    for m in r:
        assert check(m).ok
        assert "%" not in m and "₹" not in m


# ---- AC-19, AC-20: STOP -----------------------------------------------------------------
@pytest.mark.parametrize("text", ["STOP", "stop", "Please STOP messaging me", "stop karo",
                                  "बंद करो", "நிறுத்துங்கள்"])
def test_ac19_stop_variants_opt_out_exactly_once(new_world, text):
    w = new_world(llm=StubLlm(exc=AssertionError("model must not be called for STOP")), rules_first=False)
    awb, cid, _ = w.open("CUSTOMER_NOT_REACHABLE", language="en")
    r = w.say(cid, text)
    assert len(r) == 1
    assert len(w.tms.posts("opt-out")) == 1
    assert w.tms.state(awb)["opted_out"] is True
    assert w.engine.get_conversation(cid).state == "OPTED_OUT"
    assert w.say(cid, "hello again") == []
    w.clock.advance(3 * 3600)
    assert [x for x in w.engine.tick() if x[0] == cid] == []
    assert len(w.tms.posts()) == 1


def test_ac19_stop_in_the_middle_of_a_flow_cancels_the_pending_write(new_world):
    w = new_world()
    awb, cid, _ = w.open("ADDRESS_ISSUE", language="en")
    w.say(cid, "The address is wrong. It is B-17, Green Park Extension, near Government school, pincode 500032")
    r = w.say(cid, "STOP")
    assert len(r) == 1
    assert not w.tms.posts("address")
    assert w.tms.state(awb)["opted_out"] is True


def test_ac20_already_opted_out_in_the_tms_means_no_messages(new_world):
    w = new_world()
    awb, cid, msgs = w.open("CUSTOMER_NOT_REACHABLE", language="en", opted_out=True)
    assert msgs == []
    assert w.engine.get_conversation(cid).state == "OPTED_OUT"
    assert w.say(cid, "hello") == []


# ---- model failure never breaks a turn (AC-21) -----------------------------------------------
@pytest.mark.parametrize("llm", [
    StubLlm(exc=TimeoutError("slow")),
    lambda prompt: {"text": "this is not json", "input_tokens": 1, "output_tokens": 1},
])
def test_ac21_model_failure_falls_back_to_rules(new_world, llm):
    w = new_world(llm=llm, rules_first=False)
    awb, cid, _ = w.open("CUSTOMER_NOT_REACHABLE", language="en")
    assert w.say(cid, "Tomorrow evening please")
    w.say(cid, "yes")
    assert w.tms.state(awb)["next_attempt"] == {"date": "2026-12-23", "slot": "evening"}


# ---- per-brand config (G2) ----------------------------------------------------------------------
def test_allowed_actions_per_brand(new_world):
    w = new_world(brands={"Wakefit": {"tone": "formal", "allowed_actions": ["reattempt", "address", "rto"]}})
    awb, cid, _ = w.open("COD_NOT_READY", language="en", brand="Wakefit")
    r = w.say(cid, "I have no cash. Can I pay online?")
    assert r
    w.say(cid, "yes")
    assert not w.tms.posts("payment-mode")
    assert w.tms.state(awb)["payment_mode"] == "COD"


# ---- takeover (M5) ----------------------------------------------------------------------------------
def test_human_takeover_and_hand_back(new_world):
    w = new_world()
    awb, cid, _ = w.open("CUSTOMER_NOT_REACHABLE", language="en")
    w.engine.takeover(cid, "ops1")
    assert w.engine.get_conversation(cid).mode == "human"
    assert w.say(cid, "Are you there?") == []                    # the agent stays quiet
    texts = [m["text"] for m in w.engine.get_conversation(cid).messages]
    assert "Are you there?" in texts                              # but the message is stored
    sent = w.engine.operator_reply(cid, "Hi, this is the desk. How can I help?")
    assert sent
    roles = [m["role"] for m in w.engine.get_conversation(cid).messages]
    assert "operator" in roles
    w.engine.hand_back(cid)
    assert w.engine.get_conversation(cid).mode == "agent"
    assert w.say(cid, "Tomorrow morning please")


def test_takeover_stops_reminders(new_world):
    w = new_world()
    awb, cid, _ = w.open("CUSTOMER_NOT_REACHABLE", language="en")
    w.engine.takeover(cid, "ops1")
    w.clock.advance(31 * 60)
    assert [x for x in w.engine.tick() if x[0] == cid] == []


# ---- timeline and metrics (M4, M5, AC-33) ----------------------------------------------------------------
def test_timeline_records_every_step(new_world):
    w = new_world()
    awb, cid, _ = w.open("CUSTOMER_NOT_REACHABLE", language="en")
    w.say(cid, "Tomorrow evening", "yes")
    types = [e["type"] for e in w.engine.get_conversation(cid).events]
    assert len(types) >= 5
    assert len(set(types)) >= 3
    ats = [e["at"] for e in w.engine.get_conversation(cid).events]
    assert ats == sorted(ats)


def test_metrics(new_world):
    w = new_world()
    _, c1, _ = w.open("CUSTOMER_NOT_REACHABLE", language="en")
    w.say(c1, "Tomorrow evening", "yes")                          # rescued
    _, c2, _ = w.open("COD_NOT_READY", language="en")
    w.say(c2, "Can I pay online instead?", "yes")                 # rescued
    _, c3, _ = w.open("CUSTOMER_REFUSED", language="en")
    w.say(c3, "I never ordered this", "yes")                      # resolved, not rescued
    _, c4, _ = w.open("CUSTOMER_NOT_REACHABLE", language="en")    # never replies
    _, c5, _ = w.open("CUSTOMER_NOT_REACHABLE", language="en")
    w.say(c5, "STOP")
    m = w.engine.metrics()
    assert m["contacted"] == 5
    assert m["replied"] == 4
    assert m["resolved"] == 3
    assert m["rescued"] == 2
    assert m["rescued_pct"] == pytest.approx(40.0)
    assert m["opt_outs"] == 1
    assert m["mismatches"] == 0
    assert m["median_time_to_resolve_seconds"] >= 0


def test_ac33_cost_per_rescued_uses_token_counts(new_world):
    llm = StubLlm()
    w = new_world(llm=llm, rules_first=False)
    _, cid, _ = w.open("CUSTOMER_NOT_REACHABLE", language="en")
    w.say(cid, "Tomorrow evening", "yes")
    assert llm.prompts
    assert w.engine.metrics()["cost_per_rescued"] > 0
