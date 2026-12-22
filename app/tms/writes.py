"""Idempotent, verified TMS write service (AC-6 to AC-9)."""

from __future__ import annotations

import hashlib
import json
import random
import time
from dataclasses import dataclass
from typing import Any, Callable

from app.store.db import Database
from app.tms.client import TmsClient, TmsOptedOut, TmsTransientError, TmsValidationError

VALID_ACTIONS = {"reattempt", "address", "prepaid", "rto", "opt_out"}


@dataclass
class Result:
    status: str  # DONE | MISMATCH | REJECTED | BLOCKED | FAILED
    error_code: str | None
    key: str


def _matches_expected(action: str, payload: dict[str, Any], shipment: dict[str, Any]) -> bool:
    if action == "reattempt":
        return shipment.get("next_attempt") == {
            "date": payload.get("date"),
            "slot": payload.get("slot"),
        }
    if action == "address":
        addr = shipment.get("address") or {}
        return all(addr.get(k) == v for k, v in payload.items())
    if action == "prepaid":
        return str(shipment.get("payment_mode") or "").startswith("PREPAID")
    if action == "rto":
        return shipment.get("status") == "RTO_CONFIRMED"
    if action == "opt_out":
        return shipment.get("opted_out") is True
    return False


class WriteService:
    """Persists intents, guarantees idempotent writes, and verifies shipment state."""

    MAX_ATTEMPTS = 5
    BACKOFF_BASE_SECONDS = 0.5

    def __init__(
        self,
        client: TmsClient,
        db: Database,
        now: Callable[[], float] = time.time,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        self._client = client
        self._db = db
        self._now = now
        self._sleep = sleep if sleep is not None else getattr(client, "_sleep", time.sleep)

    @staticmethod
    def make_key(awb: str, action: str, payload: dict[str, Any]) -> str:
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        digest = hashlib.sha256(f"{awb}|{action}|{canonical}".encode("utf-8")).hexdigest()
        return digest[:32]

    def _dispatch(self, awb: str, action: str, payload: dict[str, Any], key: str) -> dict[str, Any]:
        if action == "reattempt":
            return self._client.reattempt(
                awb,
                payload["date"],
                payload["slot"],
                payload.get("note", ""),
                idempotency_key=key,
                _max_attempts=1,
            )
        if action == "address":
            return self._client.set_address(
                awb,
                payload["line1"],
                payload["landmark"],
                payload["city"],
                payload["pincode"],
                idempotency_key=key,
                _max_attempts=1,
            )
        if action == "prepaid":
            return self._client.set_prepaid(awb, idempotency_key=key, _max_attempts=1)
        if action == "rto":
            return self._client.rto(awb, payload.get("reason", ""), idempotency_key=key, _max_attempts=1)
        if action == "opt_out":
            return self._client.opt_out(awb, idempotency_key=key, _max_attempts=1)
        raise ValueError(f"Unsupported action: {action}")

    def _backoff(self, attempt: int) -> float:
        return self.BACKOFF_BASE_SECONDS * (2 ** (attempt - 1)) + random.uniform(0.0, 0.15)

    def _verify(self, awb: str, action: str, payload: dict[str, Any]) -> bool | None:
        """Return True if matches, False if mismatch, None if read-back failed transiently."""
        try:
            shipment = self._client.get_shipment(awb)
        except TmsTransientError:
            return None
        return _matches_expected(action, payload, shipment)

    def apply(self, awb: str, action: str, payload: dict[str, Any]) -> Result:
        if action not in VALID_ACTIONS:
            raise ValueError(f"Unsupported action: {action}")

        key = self.make_key(awb, action, payload)

        # AC-8: skip duplicate write if already completed.
        existing = self._db.get_intent(key)
        if existing is not None and existing.status == "DONE":
            return Result(status="DONE", error_code=None, key=key)

        # AC-9: RTO_CONFIRMED and opted_out are terminal locally.
        if self._db.is_shipment_terminal(awb):
            return Result(status="BLOCKED", error_code="BLOCKED", key=key)

        # Persist PENDING intent before any network call.
        self._db.save_intent(key, awb, action, payload, status="PENDING", error_code=None, now=self._now())

        for attempt in range(1, self.MAX_ATTEMPTS + 1):
            try:
                self._dispatch(awb, action, payload, key)
            except TmsValidationError as exc:
                self._db.update_intent(key, status="REJECTED", error_code=exc.code, now=self._now())
                return Result(status="REJECTED", error_code=exc.code, key=key)
            except TmsOptedOut:
                self._db.update_intent(key, status="REJECTED", error_code="OPTED_OUT", now=self._now())
                return Result(status="REJECTED", error_code="OPTED_OUT", key=key)
            except TmsTransientError:
                # AC-6: check shipment state before retrying.
                verified = self._verify(awb, action, payload)
                if verified is True:
                    self._db.update_intent(key, status="DONE", error_code=None, now=self._now())
                    return Result(status="DONE", error_code=None, key=key)
                if attempt < self.MAX_ATTEMPTS:
                    self._sleep(self._backoff(attempt))
                    continue
                self._db.update_intent(key, status="FAILED", error_code="TRANSIENT", now=self._now())
                return Result(status="FAILED", error_code="TRANSIENT", key=key)

            # AC-7: a 200 alone is not proof; verify real shipment state.
            verified = self._verify(awb, action, payload)
            if verified is True:
                self._db.update_intent(key, status="DONE", error_code=None, now=self._now())
                return Result(status="DONE", error_code=None, key=key)
            if verified is False:
                self._db.update_intent(key, status="MISMATCH", error_code="MISMATCH", now=self._now())
                return Result(status="MISMATCH", error_code="MISMATCH", key=key)

            # Read-back itself failed transiently after 200; retry verification/write on next iteration.
            if attempt < self.MAX_ATTEMPTS:
                self._sleep(self._backoff(attempt))
                continue
            self._db.update_intent(key, status="FAILED", error_code="VERIFY_FAILED", now=self._now())
            return Result(status="FAILED", error_code="VERIFY_FAILED", key=key)

        self._db.update_intent(key, status="FAILED", error_code="TRANSIENT", now=self._now())
        return Result(status="FAILED", error_code="TRANSIENT", key=key)
