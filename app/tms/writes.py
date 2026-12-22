"""Idempotent, verified TMS write service (AC-6 to AC-9)."""

from __future__ import annotations

import hashlib
import json
import random
import time
from dataclasses import dataclass
from typing import Any, Callable

from app.store.db import Database
from app.tms.client import (
    TmsClient,
    TmsError,
    TmsOptedOut,
    TmsTransientError,
    TmsValidationError,
)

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

    @staticmethod
    def _derive_generation_key(base_key: str, generation: int) -> str:
        if generation == 0:
            return base_key
        digest = hashlib.sha256(f"{base_key}|gen:{generation}".encode("utf-8")).hexdigest()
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

    def _verify(self, awb: str, action: str, payload: dict[str, Any]) -> tuple[bool | None, str | None]:
        """Return (matched, error_code): True/False on read, (None, code) on failure."""
        try:
            shipment = self._client.get_shipment(awb)
        except TmsTransientError:
            return None, "TRANSIENT"
        except TmsError as exc:
            return None, exc.code
        return _matches_expected(action, payload, shipment), None

    def apply(self, awb: str, action: str, payload: dict[str, Any]) -> Result:
        if action not in VALID_ACTIONS:
            raise ValueError(f"Unsupported action: {action}")

        base_key = self.make_key(awb, action, payload)
        history = self._db.get_intents_for_payload(awb, action, payload)
        latest = history[-1] if history else None

        # Check terminal state BEFORE sending any new write (AC-9).
        # If the exact same terminal action already succeeded, verify and return DONE.
        if self._db.is_shipment_terminal(awb):
            if latest is not None and latest.status == "DONE" and action in ("rto", "opt_out"):
                return Result(status="DONE", error_code=None, key=latest.key)
            return Result(status="BLOCKED", error_code="BLOCKED", key=base_key)

        # AC-8 + A -> B -> A handling:
        # If an earlier intent for this exact payload is DONE, verify the shipment's live state.
        # - Already matches -> return DONE with NO write.
        # - Changed away (e.g. A -> B -> A) -> issue a fresh intent with a new generation key.
        key = base_key
        if latest is not None and latest.status == "DONE":
            verified, err_code = self._verify(awb, action, payload)
            if verified is True:
                return Result(status="DONE", error_code=None, key=latest.key)
            if verified is None:
                return Result(status="FAILED", error_code=err_code or "VERIFY_FAILED", key=latest.key)
            # Live state no longer matches -> derive a fresh key so TMS won't replay old response.
            gen = len(history)
            key = self._derive_generation_key(base_key, gen)
            while self._db.get_intent(key) is not None:
                gen += 1
                key = self._derive_generation_key(base_key, gen)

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
            except TmsTransientError as exc:
                # AC-6: read back before retrying; if already applied, do not resend.
                verified, _ = self._verify(awb, action, payload)
                if verified is True:
                    self._db.update_intent(key, status="DONE", error_code=None, now=self._now())
                    return Result(status="DONE", error_code=None, key=key)
                if attempt < self.MAX_ATTEMPTS:
                    wait = self._backoff(attempt)
                    if exc.retry_after is not None:
                        wait = max(wait, exc.retry_after)
                    self._sleep(wait)
                    continue
                self._db.update_intent(key, status="FAILED", error_code="TRANSIENT", now=self._now())
                return Result(status="FAILED", error_code="TRANSIENT", key=key)
            except TmsError as exc:
                self._db.update_intent(key, status="FAILED", error_code=exc.code, now=self._now())
                return Result(status="FAILED", error_code=exc.code, key=key)

            # AC-7: a 200 alone is not proof; verify real shipment state.
            verified, err_code = self._verify(awb, action, payload)
            if verified is True:
                self._db.update_intent(key, status="DONE", error_code=None, now=self._now())
                return Result(status="DONE", error_code=None, key=key)
            if verified is False:
                self._db.update_intent(key, status="MISMATCH", error_code="MISMATCH", now=self._now())
                return Result(status="MISMATCH", error_code="MISMATCH", key=key)

            # Read-back failed after 200.
            if err_code not in (None, "TRANSIENT"):
                self._db.update_intent(key, status="FAILED", error_code=err_code, now=self._now())
                return Result(status="FAILED", error_code=err_code, key=key)

            if attempt < self.MAX_ATTEMPTS:
                self._sleep(self._backoff(attempt))
                continue
            self._db.update_intent(key, status="FAILED", error_code="VERIFY_FAILED", now=self._now())
            return Result(status="FAILED", error_code="VERIFY_FAILED", key=key)

        self._db.update_intent(key, status="FAILED", error_code="TRANSIENT", now=self._now())
        return Result(status="FAILED", error_code="TRANSIENT", key=key)
