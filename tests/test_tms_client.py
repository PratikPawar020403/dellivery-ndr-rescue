"""AC-1 to AC-5: TMS client."""
import pytest

from app.tms.client import TmsClient, TmsOptedOut, TmsTransientError, TmsValidationError


def window_max(times, width=60.0):
    times = sorted(times)
    best = 0
    j = 0
    for i, t in enumerate(times):
        while times[j] <= t - width:
            j += 1
        best = max(best, i - j + 1)
    return best


def test_ac1_limiter_counts_every_attempt(tms, client, clock):
    awb = tms.add_ndr()
    tms.fail_next(3)  # three 500s that are retried, all of them count
    for _ in range(80):
        client.get_shipment(awb)
    times = [r["t"] for r in tms.requests]
    assert len(times) >= 83
    assert window_max(times) <= 25


def test_ac2_retries_5xx_with_growing_backoff(tms, client, clock):
    awb = tms.add_ndr()
    tms.fail_next(3, status=500)
    assert client.get_shipment(awb)["awb"] == awb
    assert len(tms.requests) == 4
    waits = [s for s in clock.sleeps if s > 0]
    assert len(waits) >= 3
    assert waits[-1] >= waits[0]


def test_ac2_gives_up_after_five_attempts(tms, client):
    awb = tms.add_ndr()
    tms.fail_next(50, status=500)
    with pytest.raises(TmsTransientError):
        client.get_shipment(awb)
    assert len(tms.requests) == 5


def test_ac2_honours_retry_after_on_429(tms, client, clock):
    awb = tms.add_ndr()
    tms.rate_limit_next(1, retry_after=7)
    assert client.get_shipment(awb)["awb"] == awb
    assert max(clock.sleeps) >= 7


def test_ac3_422_is_not_retried(tms, client):
    awb = tms.add_ndr()
    with pytest.raises(TmsValidationError) as e:
        client.reattempt(awb, "2026-12-30", "morning", "x", idempotency_key="k1")
    assert e.value.code == "BAD_DATE"
    assert len(tms.posts("reattempt")) == 1


def test_ac3_409_opted_out_is_not_retried(tms, client):
    awb = tms.add_ndr(opted_out=True)
    with pytest.raises(TmsOptedOut):
        client.reattempt(awb, "2026-12-23", "morning", "x", idempotency_key="k1")
    assert len(tms.posts("reattempt")) == 1


def test_ac4_pagination_follows_next_page_and_dedupes(tms, client):
    for _ in range(120):
        tms.add_ndr()
    first = tms.ndrs[tms.order[0]]
    tms.order.append(tms.order[0])      # a duplicate event shows up on the last page
    tms.ndrs[tms.order[-1]] = first
    events = client.list_open_ndrs()
    ids = [e["ndr_id"] for e in events]
    assert len(ids) == len(set(ids)) == 120
    pages = [r["query"].get("page") for r in tms.requests if r["path"] == "/v1/ndr"]
    assert pages == ["1", "2", "3"]


def test_ac5_every_write_sends_an_idempotency_key(tms, client):
    awb = tms.add_ndr()
    client.reattempt(awb, "2026-12-23", "morning", "n", idempotency_key="a1")
    client.set_address(awb, "Flat 1", "SBI ATM", "Mumbai", "400021", idempotency_key="a2")
    client.set_prepaid(awb, idempotency_key="a3")
    client.rto(awb, "refused", idempotency_key="a4")
    client.opt_out(awb, idempotency_key="a5")
    posts = tms.posts()
    assert [p["headers"].get("idempotency-key") for p in posts] == ["a1", "a2", "a3", "a4", "a5"]


def test_ac5_lookup_helpers(tms, client):
    awb = tms.add_ndr()
    assert client.get_ndr_by_awb(awb)["awb"] == awb
    assert client.get_ndr_by_awb("NOPE") is None
    assert client.get_pincode("41102")["valid"] is False
    assert client.get_pincode("999999") == {"pincode": "999999", "valid": True, "serviceable": False}
