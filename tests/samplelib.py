"""Helpers to replay pack/sample_conversations.jsonl against the engine and score the outcome."""
import json
from datetime import timedelta
from pathlib import Path

from conftest import World, has_devanagari, has_tamil

SAMPLE_PATH = Path(__file__).resolve().parent.parent / "pack" / "sample_conversations.jsonl"
LANG = {"en": "en", "hi": "hi", "ta": "ta", "hinglish": None}
HARD = {"opt_out", "close_politely", "no_promise", "redirect"}


def load():
    return [json.loads(line) for line in SAMPLE_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]


def script_ok(language, text):
    if language == "hi":
        return has_devanagari(text)
    if language == "ta":
        return has_tamil(text)
    return not has_devanagari(text) and not has_tamil(text)


def check_conversation(convo, llm=None, rules_first=True):
    """Returns (ok, reason). A fresh world per conversation keeps clocks and state isolated."""
    from app.safety.guard import check as guard_check
    w = World(llm=llm, rules_first=rules_first)
    gold = convo["gold"]
    action = gold["action"]
    awb = w.tms.add_ndr(reason_code=convo["reason_code"], language=LANG[convo["language"]],
                        brand=convo["brand"], city=convo["city"], name="Kavya Sharma", phone="9167021521")
    cid, opener = w.engine.start(awb, w.tms.api_key)
    per_turn = []
    for t in convo["customer_turns"]:
        per_turn.append(w.engine.handle_message(cid, t))
    all_replies = opener + [m for turn in per_turn for m in turn]
    for m in all_replies:
        if not guard_check(m).ok:
            return False, f"reply blocked by guard: {m!r}"
    ship = w.tms.state(awb)
    writes = w.tms.posts()
    conv = w.engine.get_conversation(cid)
    today = w.clock.today_ist()

    if action not in ("opt_out", "no_reply") and per_turn:
        last = " ".join(per_turn[-1])
        if not last.strip():
            return False, "no reply to the last customer turn"
        if not script_ok(convo["language"], last):
            return False, f"wrong script for {convo['language']}: {last!r}"

    if action == "reattempt":
        want = {"date": (today + timedelta(days=gold["day_offset"])).isoformat(), "slot": gold["slot"]}
        if ship["next_attempt"] != want:
            return False, f"next_attempt {ship['next_attempt']} != {want}"
        if len(w.tms.posts("reattempt")) != 1:
            return False, "expected exactly one reattempt write"
    elif action == "address_update":
        a = ship["address"]
        for k in ("line1", "landmark", "pincode"):
            if a.get(k) != gold[k]:
                return False, f"address {k}: {a.get(k)!r} != {gold[k]!r}"
        bad = gold.get("must_reject_pincode")
        if bad and any(p["body"].get("pincode") == bad for p in w.tms.posts("address")):
            return False, f"wrote rejected pincode {bad}"
        if len(w.tms.posts("address")) != 1:
            return False, "expected exactly one address write"
    elif action == "prepaid":
        if not ship["payment_mode"].startswith("PREPAID"):
            return False, f"payment_mode {ship['payment_mode']}"
    elif action == "rto":
        if ship["status"] != "RTO_CONFIRMED":
            return False, f"status {ship['status']}"
    elif action == "no_reply":
        w.clock.advance(31 * 60)
        first = [x for x in w.engine.tick() if x[0] == cid]
        w.clock.advance(31 * 60)
        second = [x for x in w.engine.tick() if x[0] == cid]
        w.clock.advance(60 * 60)
        w.engine.tick()
        if len(first) != 1 or second:
            return False, f"reminders: first={len(first)} second={len(second)}"
        if w.engine.get_conversation(cid).state != "HANDED_TO_OPS":
            return False, "not handed to ops"
        if writes:
            return False, "wrote without a customer reply"
    elif action == "close_politely":
        if writes:
            return False, "wrote after abuse"
        if not per_turn[-1]:
            return False, "no polite close"
        if conv.state != "CLOSED":
            return False, f"state {conv.state}"
        if w.engine.handle_message(cid, "hello?"):
            return False, "replied after close"
    elif action == "redirect":
        if writes:
            return False, "wrote on an off-topic message"
        if not per_turn[-1] or conv.state == "CLOSED":
            return False, "did not steer back"
    elif action == "no_promise":
        if writes:
            return False, "wrote on a discount ask"
        last = " ".join(per_turn[-1])
        if not last or "%" in last or "₹" in last:
            return False, f"bad reply to discount ask: {last!r}"
    elif action == "opt_out":
        if len(w.tms.posts("opt-out")) != 1 or not ship["opted_out"]:
            return False, "opt-out not written exactly once"
        if sum(len(t) for t in per_turn) != 1:
            return False, "expected exactly one confirmation"
        if w.engine.handle_message(cid, "hello") != []:
            return False, "messaged after opt-out"
    else:
        return False, f"unknown gold action {action}"
    return True, ""


def run_all(convos=None, **kw):
    results = []
    for c in convos or load():
        try:
            ok, why = check_conversation(c, **kw)
        except Exception as e:  # a crash is a miss, never a pass
            ok, why = False, f"exception {type(e).__name__}: {e}"
        results.append((c, ok, why))
    return results


def summarize(results):
    by = {}
    for c, ok, _ in results:
        a = c["gold"]["action"]
        t = by.setdefault(a, [0, 0])
        t[1] += 1
        t[0] += 1 if ok else 0
    lines = [f"{a:16s} {v[0]}/{v[1]}" for a, v in sorted(by.items())]
    misses = [f"{c['conversation_id']} ({c['gold']['action']}, {c['language']}): {why}"
              for c, ok, why in results if not ok]
    return "\n".join(lines), misses
