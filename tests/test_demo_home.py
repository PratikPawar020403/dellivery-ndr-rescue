"""The submitted live link must work for a reviewer with no help from us."""
from fastapi.testclient import TestClient

from conftest import World


def make(demo=True, demo_token="demo-123"):
    from app.main import create_app
    w = World()
    kw = {}
    if demo:
        kw = {"demo_factory": lambda: w.tms.add_ndr(language="en"), "demo_token": demo_token}
    c = TestClient(create_app(w.engine, eval_hooks=False, console_token="private-s3cret", **kw))
    return w, c


def console(c, token):
    return c.get("/api/console/metrics", headers={"X-Console-Token": token}).status_code


def test_home_page_offers_the_demo_and_the_console():
    _, c = make()
    r = c.get("/")
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    assert "Try the demo" in r.text
    assert "/console" in r.text
    assert "demo-123" in r.text
    assert "private-s3cret" not in r.text


def test_demo_button_opens_a_working_chat():
    _, c = make()
    r = c.post("/api/demo/start")
    assert r.status_code == 200
    url = r.json()["chat_url"]
    assert url.startswith("/chat?c=")
    cid = url.split("c=")[1]
    assert len(c.get(f"/api/chat/{cid}").json()["messages"]) == 1


def test_demo_is_rate_limited_and_recovers():
    w, c = make()
    codes = [c.post("/api/demo/start").status_code for _ in range(7)]
    assert codes == [200] * 5 + [429] * 2
    w.clock.advance(11 * 60)
    assert c.post("/api/demo/start").status_code == 200


def test_demo_token_opens_the_console_and_private_token_still_works():
    _, c = make()
    assert console(c, "demo-123") == 200
    assert console(c, "private-s3cret") == 200
    assert console(c, "wrong") in (401, 403)


def test_without_demo_mode_nothing_is_exposed():
    _, c = make(demo=False)
    r = c.get("/")
    assert r.status_code == 200
    assert "Try the demo" not in r.text and "private-s3cret" not in r.text
    assert c.post("/api/demo/start").status_code == 404
    assert console(c, "demo-123") in (401, 403)
