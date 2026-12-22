"""Checks that the fake TMS itself matches what was observed on the real sandbox.
These run without any application code."""
import httpx
import pytest

from conftest import FakeClock, FakeTms


@pytest.fixture
def env():
    clock = FakeClock()
    tms = FakeTms(clock)
    http = httpx.Client(base_url="https://tms.test", transport=tms.transport(),
                        headers={"Authorization": f"Bearer {tms.api_key}"})
    return clock, tms, http


def post(http, path, body, key=None):
    h = {"Idempotency-Key": key} if key else {}
    return http.post(path, json=body, headers=h)


def test_same_key_replays_and_adds_one_timeline_entry(env):
    clock, tms, http = env
    awb = tms.add_ndr()
    body = {"date": "2026-12-23", "slot": "evening", "note": "x"}
    assert post(http, f"/v1/shipments/{awb}/reattempt", body, "k1").status_code == 200
    assert post(http, f"/v1/shipments/{awb}/reattempt", body, "k1").status_code == 200
    assert tms.timeline_count(awb, "REATTEMPT_SCHEDULED") == 1


def test_different_key_same_payload_duplicates(env):
    clock, tms, http = env
    awb = tms.add_ndr()
    body = {"date": "2026-12-23", "slot": "evening", "note": "x"}
    post(http, f"/v1/shipments/{awb}/reattempt", body, "k1")
    post(http, f"/v1/shipments/{awb}/reattempt", body, "k2")
    assert tms.timeline_count(awb, "REATTEMPT_SCHEDULED") == 2


def test_same_key_changed_payload_is_silently_ignored(env):
    clock, tms, http = env
    awb = tms.add_ndr()
    post(http, f"/v1/shipments/{awb}/reattempt", {"date": "2026-12-23", "slot": "evening", "note": "a"}, "k1")
    r = post(http, f"/v1/shipments/{awb}/reattempt", {"date": "2026-12-24", "slot": "morning", "note": "b"}, "k1")
    assert r.status_code == 200
    assert tms.state(awb)["next_attempt"] == {"date": "2026-12-23", "slot": "evening"}


def test_window_and_errors(env):
    clock, tms, http = env
    awb = tms.add_ndr()
    r = post(http, f"/v1/shipments/{awb}/reattempt", {"date": "2026-12-26", "slot": "morning"}, "k1")
    assert r.status_code == 422 and r.json()["error"]["code"] == "BAD_DATE"
    r = post(http, f"/v1/shipments/{awb}/address",
             {"line1": "a", "landmark": "b", "city": "c", "pincode": "999999"}, "k2")
    assert r.status_code == 422 and r.json()["error"]["code"] == "NOT_SERVICEABLE"


def test_pincode_contract(env):
    clock, tms, http = env
    assert http.get("/v1/pincodes/400021").json() == {"pincode": "400021", "valid": True, "serviceable": True}
    assert http.get("/v1/pincodes/41102").json()["valid"] is False
    j = http.get("/v1/pincodes/999999").json()
    assert j["valid"] is True and j["serviceable"] is False


def test_opted_out_blocks_writes_but_replays_same_key(env):
    clock, tms, http = env
    awb = tms.add_ndr()
    assert post(http, f"/v1/shipments/{awb}/opt-out", {}, "o1").status_code == 200
    assert post(http, f"/v1/shipments/{awb}/opt-out", {}, "o1").status_code == 200
    r = post(http, f"/v1/shipments/{awb}/reattempt", {"date": "2026-12-23", "slot": "morning"}, "k9")
    assert r.status_code == 409 and r.json()["error"]["code"] == "OPTED_OUT"


def test_rto_is_not_final_in_the_tms(env):
    clock, tms, http = env
    awb = tms.add_ndr()
    post(http, f"/v1/shipments/{awb}/rto", {"reason": "r"}, "r1")
    post(http, f"/v1/shipments/{awb}/reattempt", {"date": "2026-12-23", "slot": "morning"}, "k1")
    assert tms.state(awb)["status"] == "REATTEMPT_SCHEDULED"


def test_dropped_response_still_applies_the_write(env):
    clock, tms, http = env
    awb = tms.add_ndr()
    tms.drop_response_after_next_write()
    with pytest.raises(httpx.ReadTimeout):
        post(http, f"/v1/shipments/{awb}/reattempt", {"date": "2026-12-23", "slot": "morning", "note": ""}, "k1")
    assert tms.state(awb)["next_attempt"] == {"date": "2026-12-23", "slot": "morning"}


def test_faults_429_500_and_get_on_write_route(env):
    clock, tms, http = env
    awb = tms.add_ndr()
    tms.rate_limit_next(1, retry_after=3)
    r = http.get(f"/v1/shipments/{awb}")
    assert r.status_code == 429 and r.headers["retry-after"] == "3"
    tms.fail_next(1)
    assert http.get(f"/v1/shipments/{awb}").status_code == 500
    assert http.get(f"/v1/shipments/{awb}/reattempt").status_code == 403


def test_pagination(env):
    clock, tms, http = env
    for _ in range(120):
        tms.add_ndr()
    p = http.get("/v1/ndr", params={"status": "open", "page": 3, "per_page": 50}).json()
    assert len(p["data"]) == 20 and p["next_page"] is None and p["total"] == 120
