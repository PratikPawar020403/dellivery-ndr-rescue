"""An operator may message the customer only after taking over, and never after STOP."""
from fastapi.testclient import TestClient

from conftest import World

H = {"X-Console-Token": "s3cret"}


def make():
    from app.main import create_app
    w = World()
    c = TestClient(create_app(w.engine, eval_hooks=False, console_token="s3cret"))
    _, cid, _ = w.open("CUSTOMER_NOT_REACHABLE", language="en")
    return w, c, cid


def take_over(c, cid):
    r = c.post(f"/api/console/conversations/{cid}/takeover", json={"operator": "ops1"}, headers=H)
    assert r.status_code == 200


def reply(c, cid):
    return c.post(f"/api/console/conversations/{cid}/reply", json={"text": "Desk here"}, headers=H)


def operator_messages(c, cid):
    return [m for m in c.get(f"/api/chat/{cid}").json()["messages"] if m["role"] == "operator"]


def test_reply_needs_takeover_first():
    _, c, cid = make()
    assert reply(c, cid).status_code == 409
    assert operator_messages(c, cid) == []


def test_reply_is_blocked_again_after_hand_back():
    _, c, cid = make()
    take_over(c, cid)
    assert reply(c, cid).status_code == 200
    assert c.post(f"/api/console/conversations/{cid}/hand-back", headers=H).status_code == 200
    assert reply(c, cid).status_code == 409
    assert len(operator_messages(c, cid)) == 1


def test_operator_cannot_message_after_stop():
    w, c, cid = make()
    w.say(cid, "STOP")
    take_over(c, cid)
    assert reply(c, cid).status_code == 409
    assert operator_messages(c, cid) == []
