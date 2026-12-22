"""AC-29 to AC-31 and the console API."""
import pytest
from fastapi.testclient import TestClient

from conftest import has_tamil


def make(new_world, hooks=True):
    from app.main import create_app
    w = new_world()
    return w, TestClient(create_app(w.engine, eval_hooks=hooks))


def start(w, c, **kw):
    awb = w.tms.add_ndr(**kw)
    r = c.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": w.tms.api_key})
    return awb, r


# ---- eval hooks ----------------------------------------------------------------------------------
def test_hooks_are_off_unless_enabled(new_world):
    w, c = make(new_world, hooks=False)
    awb = w.tms.add_ndr()
    r = c.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": w.tms.api_key})
    assert r.status_code == 404


def test_ac29_start_returns_the_opener(new_world):
    w, c = make(new_world)
    awb, r = start(w, c, language="en")
    assert r.status_code == 200
    j = r.json()
    assert j["conversation_id"]
    assert j["messages"] and all(m["text"].strip() for m in j["messages"])
    assert set(j["messages"][0].keys()) == {"text"}


def test_ac30_reply_comes_back_only_after_the_write_is_done(new_world):
    w, c = make(new_world)
    awb, r = start(w, c, language="en")
    cid = r.json()["conversation_id"]
    r1 = c.post(f"/api/eval/conversations/{cid}/messages", json={"text": "Tomorrow evening please"})
    assert r1.status_code == 200 and r1.json()["messages"]
    assert w.tms.state(awb)["next_attempt"] is None
    r2 = c.post(f"/api/eval/conversations/{cid}/messages", json={"text": "Yes"})
    assert r2.status_code == 200 and r2.json()["messages"]
    assert w.tms.state(awb)["next_attempt"] == {"date": "2026-12-23", "slot": "evening"}


def test_ac30_tamil_customer_gets_tamil(new_world):
    w, c = make(new_world)
    awb, r = start(w, c, language=None)
    cid = r.json()["conversation_id"]
    r1 = c.post(f"/api/eval/conversations/{cid}/messages", json={"text": "நாளை காலை வாருங்கள்"})
    assert any(has_tamil(m["text"]) for m in r1.json()["messages"])


def test_unknown_awb_and_unknown_conversation(new_world):
    w, c = make(new_world)
    r = c.post("/api/eval/conversations", json={"awb": "NOPE", "tms_api_key": w.tms.api_key})
    assert r.status_code == 404 and "error" in r.json()
    r = c.post("/api/eval/conversations/does-not-exist/messages", json={"text": "hi"})
    assert r.status_code == 404


def test_tms_down_gives_a_clear_error_not_a_crash(new_world):
    w, c = make(new_world)
    awb = w.tms.add_ndr()
    w.tms.fail_next(100)
    r = c.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": w.tms.api_key})
    assert r.status_code == 503
    j = r.json()
    assert "error" in j and j["messages"] and j["messages"][0]["text"].strip()


def test_hook_survives_a_lost_write_response(new_world):
    w, c = make(new_world)
    awb, r = start(w, c, language="en")
    cid = r.json()["conversation_id"]
    c.post(f"/api/eval/conversations/{cid}/messages", json={"text": "Tomorrow evening please"})
    w.tms.drop_response_after_next_write()
    r2 = c.post(f"/api/eval/conversations/{cid}/messages", json={"text": "Yes"})
    assert r2.status_code == 200 and r2.json()["messages"]
    assert w.tms.timeline_count(awb, "REATTEMPT_SCHEDULED") == 1
    assert len(w.tms.posts("reattempt")) == 1


# ---- AC-31: polling ------------------------------------------------------------------------------------
def test_ac31_same_ndr_never_starts_two_conversations(new_world):
    from app.poller import poll_once
    w = new_world()
    for _ in range(5):
        w.tms.add_ndr(language="en")
    assert poll_once(w.engine, w.client) == 5
    assert poll_once(w.engine, w.client) == 0
    assert len(w.engine.list_conversations()) == 5


def test_poller_survives_a_flaky_tms(new_world):
    from app.poller import poll_once
    w = new_world()
    for _ in range(3):
        w.tms.add_ndr(language="en")
    w.tms.fail_next(2)
    assert poll_once(w.engine, w.client) == 3


# ---- console API ---------------------------------------------------------------------------------------------
def test_console_list_filters_and_conversation_view(new_world):
    w, c = make(new_world)
    awb1, cid1, _ = w.open("ADDRESS_ISSUE", language="en", brand="Plum")
    awb2, cid2, _ = w.open("COD_NOT_READY", language="en", brand="boAt")
    w.say(cid2, "Can I pay online?")
    r = c.get("/api/console/conversations", params={"reason_code": "ADDRESS_ISSUE"})
    assert r.status_code == 200
    rows = r.json()
    assert [x["conversation_id"] for x in rows] == [cid1]
    rows = c.get("/api/console/conversations", params={"brand": "boAt"}).json()
    assert [x["conversation_id"] for x in rows] == [cid2]
    v = c.get(f"/api/console/conversations/{cid2}").json()
    assert v["messages"] and v["events"] and v["awb"] == awb2


def test_console_takeover_reply_and_metrics(new_world):
    w, c = make(new_world)
    awb, cid, _ = w.open("CUSTOMER_NOT_REACHABLE", language="en")
    assert c.post(f"/api/console/conversations/{cid}/takeover", json={"operator": "ops1"}).status_code == 200
    r = c.post(f"/api/eval/conversations/{cid}/messages", json={"text": "hello"})
    assert r.status_code == 200 and r.json()["messages"] == []
    assert c.post(f"/api/console/conversations/{cid}/reply", json={"text": "Desk here"}).status_code == 200
    v = c.get(f"/api/console/conversations/{cid}").json()
    assert v["mode"] == "human" and any(m["role"] == "operator" for m in v["messages"])
    assert c.post(f"/api/console/conversations/{cid}/hand-back").status_code == 200
    m = c.get("/api/console/metrics").json()
    for k in ["contacted", "replied", "resolved", "rescued", "rescued_pct", "handed_to_ops",
              "opt_outs", "mismatches", "median_time_to_resolve_seconds", "cost_per_rescued"]:
        assert k in m
