"""Polling must stay within the TMS budget even with a large backlog of open NDRs."""
from conftest import World


def backlog(n):
    w = World()
    awbs = [w.tms.add_ndr(language="en") for _ in range(n)]
    return w, awbs


def cycle(w, max_new=3):
    from app.poller import poll_once
    before = len(w.tms.requests)
    started = poll_once(w.engine, w.client, max_new=max_new)
    used = len(w.tms.requests) - before
    w.clock.advance(60)
    return started, used


def test_one_cycle_does_not_download_the_whole_backlog():
    w, _ = backlog(500)
    started, total = cycle(w)
    assert started == 3
    assert total <= 12, f"{total} TMS requests in one poll cycle"


def test_later_cycles_keep_advancing_through_the_backlog_cheaply():
    w, _ = backlog(500)
    for i in range(40):
        started, total = cycle(w)
        assert started == 3, f"cycle {i} started {started}"
        assert total <= 14, f"cycle {i} used {total} TMS requests"
    assert len(w.db.list_conversations()) == 120


def test_new_ndr_is_still_picked_up_after_the_backlog_is_done():
    w, awbs = backlog(7)
    assert sum(cycle(w)[0] for _ in range(4)) == 7
    late = w.tms.add_ndr(language="en")
    assert sum(cycle(w)[0] for _ in range(3)) == 1
    assert late in {c.awb for c in w.db.list_conversations()}


def test_no_shipment_is_contacted_twice():
    w, awbs = backlog(120)
    for _ in range(50):
        cycle(w)
    got = [c.awb for c in w.db.list_conversations()]
    assert sorted(got) == sorted(awbs)
