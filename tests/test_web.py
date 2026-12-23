"""Customer chat page and ops console page.

Routes to add:
  GET  /chat                    customer chat page (static HTML), conversation id in ?c=
  GET  /console                 ops console page (static HTML); it asks for the console token and sends it as X-Console-Token
  GET  /api/chat/{cid}          -> {"messages":[{"role":"agent"|"customer"|"operator","text":str}], "closed": bool}
  POST /api/chat/{cid}          {"text": str (1..1000 chars)} -> same shape
  POST /api/console/conversations  {"awb": str}  (console auth; uses the server's own TMS key)
                                -> {"conversation_id": str, "chat_url": "/chat?c=<id>"}
The chat routes are public (the unguessable id is the access key). They never return events, the AWB or any PII
field of the shipment. Both pages must render message text as text, never as HTML.
"""
import re

from fastapi.testclient import TestClient

from conftest import World


def make(token="s3cret"):
    from app.main import create_app
    w = World()
    return w, TestClient(create_app(w.engine, eval_hooks=False, console_token=token))


def test_pages_are_served():
    w, c = make()
    for path in ("/chat", "/console"):
        r = c.get(path)
        assert r.status_code == 200 and "text/html" in r.headers["content-type"]


def test_pages_never_inject_message_text_as_html():
    w, c = make()
    for path in ("/chat", "/console"):
        html = c.get(path).text
        assert not re.search(r"\.innerHTML\s*[+]?=|insertAdjacentHTML|document\.write", html), path
        assert "s3cret" not in html


def test_customer_chat_round_trip():
    w, c = make()
    awb, cid, _ = w.open("CUSTOMER_NOT_REACHABLE", language="en")
    j = c.get(f"/api/chat/{cid}").json()
    assert set(j) == {"messages", "closed"} and j["messages"][0]["role"] == "agent"
    c.post(f"/api/chat/{cid}", json={"text": "tomorrow evening"})
    j = c.post(f"/api/chat/{cid}", json={"text": "yes"}).json()
    assert [m["role"] for m in j["messages"]].count("customer") == 2
    assert w.tms.state(awb)["status"] == "REATTEMPT_SCHEDULED"
    assert all(set(m) == {"role", "text"} for m in j["messages"])
    assert awb not in str(j) and "9167021521" not in str(j)


def test_chat_rejects_bad_input():
    w, c = make()
    _, cid, _ = w.open(language="en")
    assert c.get("/api/chat/CONV-nope").status_code == 404
    assert c.post("/api/chat/CONV-nope", json={"text": "hi"}).status_code == 404
    assert c.post(f"/api/chat/{cid}", json={"text": ""}).status_code == 422
    assert c.post(f"/api/chat/{cid}", json={"text": "x" * 1001}).status_code == 422


def test_operator_messages_reach_the_customer_chat():
    w, c = make()
    _, cid, _ = w.open(language="en")
    h = {"X-Console-Token": "s3cret"}
    c.post(f"/api/console/conversations/{cid}/takeover", json={"operator": "ops1"}, headers=h)
    c.post(f"/api/console/conversations/{cid}/reply", json={"text": "Desk here"}, headers=h)
    msgs = c.get(f"/api/chat/{cid}").json()["messages"]
    assert {"role": "operator", "text": "Desk here"} in msgs


def test_console_can_start_a_conversation_and_requires_the_token():
    w, c = make()
    awb = w.tms.add_ndr(language="en")
    assert c.post("/api/console/conversations", json={"awb": awb}).status_code == 401
    assert c.get("/api/console/conversations").status_code == 401
    r = c.post("/api/console/conversations", json={"awb": awb}, headers={"X-Console-Token": "s3cret"})
    assert r.status_code == 200
    j = r.json()
    assert j["chat_url"] == f"/chat?c={j['conversation_id']}"
