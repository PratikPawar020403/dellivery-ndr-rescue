"""NDR feed poller (AC-31). Poll is the source of truth; respects the shared limiter."""

from __future__ import annotations

import logging
from typing import Any

from app.tms.client import TmsError, TmsTransientError

logger = logging.getLogger(__name__)


def poll_once(engine: Any, client: Any, *, max_new: int | None = None) -> int:
    """Fetch open NDRs and start conversations for unseen ndr_ids.
    Returns the count of NEW conversations started."""
    try:
        events = client.list_open_ndrs()
    except (TmsTransientError, TmsError) as exc:
        logger.warning("poll_once failed to list open NDRs: %s", type(exc).__name__)
        return 0

    started = 0
    api_key = getattr(client, "api_key", None)
    db = getattr(engine, "_db", None)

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
            _, msgs = engine.start(awb, api_key)
            started += 1
        except (TmsTransientError, TmsError) as exc:
            logger.warning("poll_once failed starting conversation for %s: %s", awb, type(exc).__name__)
        except Exception as exc:
            logger.warning("poll_once unexpected error for %s: %s", awb, type(exc).__name__)

    return started
