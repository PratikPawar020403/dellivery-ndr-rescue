"""Edge cases found while reviewing Task 1. These must pass without weakening any earlier test."""
from app.tms.writes import WriteService

A = {"date": "2026-12-23", "slot": "evening", "note": "first choice"}
B = {"date": "2026-12-24", "slot": "morning", "note": "changed my mind"}


def test_429_on_a_write_waits_for_retry_after(tms, writes, clock):
    awb = tms.add_ndr()
    tms.rate_limit_next(1, retry_after=9)
    res = writes.apply(awb, "reattempt", A)
    assert res.status == "DONE"
    assert max(clock.sleeps) >= 9                     # not just our own 0.5 s backoff
    assert tms.timeline_count(awb, "REATTEMPT_SCHEDULED") == 1


def test_unknown_shipment_is_a_failed_result_not_an_exception(tms, writes, db):
    res = writes.apply("NO-SUCH-AWB", "reattempt", A)
    assert res.status == "FAILED"
    assert res.error_code in ("NOT_FOUND", "HTTP_404")
    assert db.get_intent(res.key).status == "FAILED"   # never left PENDING


def test_bad_api_key_is_a_failed_result_not_an_exception(tms, db, clock):
    from app.tms.client import TmsClient
    bad = TmsClient("https://tms.test", "wrong-key", transport=tms.transport(),
                    sleep=clock.sleep, now=clock.now)
    awb = tms.add_ndr()
    res = WriteService(bad, db, now=clock.now).apply(awb, "reattempt", A)
    assert res.status == "FAILED"
    assert db.get_intent(res.key).status == "FAILED"


def test_going_back_to_an_earlier_slot_is_applied_again(tms, writes):
    awb = tms.add_ndr()
    assert writes.apply(awb, "reattempt", A).status == "DONE"
    assert writes.apply(awb, "reattempt", B).status == "DONE"
    assert tms.state(awb)["next_attempt"] == {"date": B["date"], "slot": B["slot"]}
    res = writes.apply(awb, "reattempt", A)           # A -> B -> A: same intent key as the first call
    assert res.status == "DONE"
    assert tms.state(awb)["next_attempt"] == {"date": A["date"], "slot": A["slot"]}


def test_repeating_the_current_state_still_writes_once(tms, writes):
    awb = tms.add_ndr()
    writes.apply(awb, "reattempt", A)
    writes.apply(awb, "reattempt", A)
    writes.apply(awb, "reattempt", A)
    assert len(tms.posts("reattempt")) == 1
    assert tms.timeline_count(awb, "REATTEMPT_SCHEDULED") == 1


def test_lost_response_after_a_return_to_an_earlier_slot(tms, writes):
    awb = tms.add_ndr()
    writes.apply(awb, "reattempt", A)
    writes.apply(awb, "reattempt", B)
    tms.drop_response_after_next_write()
    res = writes.apply(awb, "reattempt", A)
    assert res.status == "DONE"
    assert tms.state(awb)["next_attempt"] == {"date": A["date"], "slot": A["slot"]}
    assert tms.timeline_count(awb, "REATTEMPT_SCHEDULED") == 3   # A, B, A: once each, no duplicates
