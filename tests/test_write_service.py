"""AC-6 to AC-9: idempotent write-back."""
from app.tms.writes import WriteService

RE = {"date": "2026-12-23", "slot": "evening", "note": "customer asked"}


def test_key_is_deterministic_and_payload_sensitive():
    k1 = WriteService.make_key("AWB1", "reattempt", RE)
    k2 = WriteService.make_key("AWB1", "reattempt", dict(reversed(list(RE.items()))))
    k3 = WriteService.make_key("AWB1", "reattempt", {**RE, "date": "2026-12-24"})
    k4 = WriteService.make_key("AWB2", "reattempt", RE)
    assert k1 == k2 and len(k1) == 32
    assert len({k1, k3, k4}) == 3


def test_intent_is_saved_before_the_network_call(tms, writes, db):
    awb = tms.add_ndr()
    seen = {}

    def hook(entry):
        if entry["method"] == "POST":
            intent = db.get_intent(entry["headers"]["idempotency-key"])
            seen["status"] = intent.status if intent else None

    tms.on_request = hook
    writes.apply(awb, "reattempt", RE)
    assert seen["status"] == "PENDING"


def test_ac8_applying_twice_writes_once(tms, writes):
    awb = tms.add_ndr()
    assert writes.apply(awb, "reattempt", RE).status == "DONE"
    assert writes.apply(awb, "reattempt", RE).status == "DONE"
    assert len(tms.posts("reattempt")) == 1
    assert tms.timeline_count(awb, "REATTEMPT_SCHEDULED") == 1


def test_ac6_lost_response_is_not_resent(tms, writes):
    awb = tms.add_ndr()
    tms.drop_response_after_next_write()
    res = writes.apply(awb, "reattempt", RE)
    assert res.status == "DONE"
    assert len(tms.posts("reattempt")) == 1          # read back, saw it applied, did not resend
    assert tms.timeline_count(awb, "REATTEMPT_SCHEDULED") == 1


def test_ac6_failed_write_is_retried_with_the_same_key(tms, writes):
    awb = tms.add_ndr()
    tms.fail_next(2, status=500)
    res = writes.apply(awb, "reattempt", RE)
    assert res.status == "DONE"
    keys = {p["headers"]["idempotency-key"] for p in tms.posts("reattempt")}
    assert len(keys) == 1
    assert tms.timeline_count(awb, "REATTEMPT_SCHEDULED") == 1


def test_ac7_a_200_that_changed_nothing_is_a_mismatch(tms, writes, db):
    awb = tms.add_ndr()
    tms.ignore_next_write()
    res = writes.apply(awb, "reattempt", RE)
    assert res.status == "MISMATCH"
    assert db.get_intent(res.key).status == "MISMATCH"
    assert tms.state(awb)["next_attempt"] is None


def test_validation_error_is_rejected_without_retry(tms, writes):
    awb = tms.add_ndr()
    res = writes.apply(awb, "reattempt", {**RE, "date": "2026-12-30"})
    assert res.status == "REJECTED" and res.error_code == "BAD_DATE"
    assert len(tms.posts("reattempt")) == 1


def test_unserviceable_pincode_is_rejected(tms, writes):
    awb = tms.add_ndr()
    res = writes.apply(awb, "address", {"line1": "Flat 1", "landmark": "SBI ATM",
                                        "city": "Mumbai", "pincode": "999999"})
    assert res.status == "REJECTED" and res.error_code == "NOT_SERVICEABLE"


def test_ac9_rto_is_terminal_in_our_service(tms, writes):
    awb = tms.add_ndr()
    assert writes.apply(awb, "rto", {"reason": "customer refused"}).status == "DONE"
    before = len(tms.posts())
    res = writes.apply(awb, "reattempt", RE)
    assert res.status == "BLOCKED"
    assert len(tms.posts()) == before
    assert tms.state(awb)["status"] == "RTO_CONFIRMED"


def test_ac9_opted_out_shipments_are_blocked_locally(tms, writes):
    awb = tms.add_ndr()
    assert writes.apply(awb, "opt_out", {}).status == "DONE"
    before = len(tms.posts())
    assert writes.apply(awb, "reattempt", RE).status == "BLOCKED"
    assert len(tms.posts()) == before


def test_other_actions_are_verified(tms, writes):
    awb = tms.add_ndr()
    assert writes.apply(awb, "address", {"line1": "Flat 302, Shanti Apartments", "landmark": "SBI ATM",
                                         "city": "Mumbai", "pincode": "400021"}).status == "DONE"
    assert writes.apply(awb, "prepaid", {}).status == "DONE"
    assert tms.state(awb)["address"]["landmark"] == "SBI ATM"
    assert tms.state(awb)["payment_mode"].startswith("PREPAID")
