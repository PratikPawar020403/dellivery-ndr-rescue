"""Budget-aware, paged NDR feed poller (AC-31).

Reads at most `max_pages` (default 2) list pages per cycle, stops once `max_new`
new conversations have started, resumes from that page on the next cycle, and
wraps back to page 1 after the last page.
"""

from __future__ import annotations

import hashlib
import logging
from typing import Any

from app.tms.client import TmsError, TmsTransientError

logger = logging.getLogger(__name__)


def _cursor_key(api_key: str | None) -> str:
    raw = api_key or "default"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _get_cursor_map(engine: Any) -> dict[str, int]:
    cursors = getattr(engine, "_poll_cursors", None)
    if cursors is None:
        cursors = {}
        setattr(engine, "_poll_cursors", cursors)
    return cursors


def poll_once(
    engine: Any,
    client: Any,
    *,
    max_new: int | None = None,
    max_pages: int = 2,
    per_page: int = 50,
) -> int:
    """Fetch up to `max_pages` pages of open NDRs starting from the saved cursor.
    Returns the count of NEW conversations started."""
    api_key = getattr(client, "api_key", None)
    db = getattr(engine, "_db", None)
    cursors = _get_cursor_map(engine)
    ckey = _cursor_key(api_key)
    page = cursors.get(ckey, 1)

    started = 0
    pages_fetched = 0
    has_paged_method = hasattr(client, "list_open_ndrs_page")

    if not has_paged_method:
        try:
            events = client.list_open_ndrs()
        except (TmsTransientError, TmsError) as exc:
            logger.warning("poll_once failed to list open NDRs: %s", type(exc).__name__)
            return 0
        for ev in events:
            if max_new is not None and started >= max_new:
                break
            ndr_id = ev.get("ndr_id")
            awb = ev.get("awb")
            if not awb:
                continue
            if ndr_id and db is not None and db.get_conversation_by_ndr_id(str(ndr_id)) is not None:
                continue
            try:
                engine.start(awb, api_key)
                started += 1
            except (TmsTransientError, TmsError) as exc:
                logger.warning("poll_once failed starting conversation for %s: %s", awb, type(exc).__name__)
            except Exception as exc:
                logger.warning("poll_once unexpected error for %s: %s", awb, type(exc).__name__)
        return started

    while pages_fetched < max_pages:
        try:
            data = client.list_open_ndrs_page(page=page, per_page=per_page)
        except (TmsTransientError, TmsError) as exc:
            logger.warning("poll_once failed on page %s: %s", page, type(exc).__name__)
            # Keep cursor on this page so the next cycle retries it.
            cursors[ckey] = page
            break

        pages_fetched += 1
        items = data.get("data") or []
        hit_limit = False

        for ev in items:
            if max_new is not None and started >= max_new:
                hit_limit = True
                break
            ndr_id = ev.get("ndr_id")
            awb = ev.get("awb")
            if not awb:
                continue
            if ndr_id and db is not None and db.get_conversation_by_ndr_id(str(ndr_id)) is not None:
                continue
            try:
                engine.start(awb, api_key)
                started += 1
            except (TmsTransientError, TmsError) as exc:
                logger.warning("poll_once failed starting conversation for %s: %s", awb, type(exc).__name__)
            except Exception as exc:
                logger.warning("poll_once unexpected error for %s: %s", awb, type(exc).__name__)

        if hit_limit:
            # Stay on this page next cycle to finish any unseen NDRs left on it.
            cursors[ckey] = page
            break

        next_page = data.get("next_page")
        if next_page is None:
            cursors[ckey] = 1
            break
        page = int(next_page)
        cursors[ckey] = page

    return started
