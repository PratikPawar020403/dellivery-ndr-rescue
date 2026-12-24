"""Synchronous TMS API client with rolling rate limiter, retries, and typed errors."""

from __future__ import annotations

import logging
import random
import threading
import time
from collections import deque
from typing import Any, Callable

import httpx

# Never let httpx/httpcore log raw URLs containing pincodes or customer data.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)


class TmsError(Exception):
    """Base error for TMS client failures."""

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.code = code or "TMS_ERROR"
        self.message = message


class TmsValidationError(TmsError):
    """Raised on non-retryable HTTP 422 validation errors."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}", code=code)


class TmsOptedOut(TmsError):
    """Raised on non-retryable HTTP 409 when a customer has opted out."""

    def __init__(self, message: str = "Customer opted out of messages") -> None:
        super().__init__(message, code="OPTED_OUT")


class TmsTransientError(TmsError):
    """Raised when retries are exhausted on 5xx, 429, or network/timeout errors."""

    def __init__(self, message: str, *, retry_after: float | None = None) -> None:
        super().__init__(message, code="TRANSIENT")
        self.retry_after = retry_after


class RollingWindowLimiter:
    """Thread-safe rolling window limiter counting every HTTP attempt."""

    def __init__(
        self,
        max_requests: int = 25,
        window_seconds: float = 60.0,
        now: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._now = now
        self._sleep = sleep
        self._lock = threading.Lock()
        self._timestamps: deque[float] = deque()

    def acquire(self) -> None:
        while True:
            wait = 0.0
            with self._lock:
                current = self._now()
                cutoff = current - self.window_seconds
                while self._timestamps and self._timestamps[0] <= cutoff:
                    self._timestamps.popleft()
                if len(self._timestamps) < self.max_requests:
                    self._timestamps.append(current)
                    return
                oldest = self._timestamps[0]
                wait = max(0.0, (oldest + self.window_seconds) - current) + 0.05
            self._sleep(wait)


def _extract_error(response: httpx.Response) -> tuple[str, str]:
    try:
        data = response.json()
        if isinstance(data, dict) and isinstance(data.get("error"), dict):
            err = data["error"]
            return str(err.get("code") or f"HTTP_{response.status_code}"), str(err.get("message") or "")
    except Exception:
        pass
    return f"HTTP_{response.status_code}", f"HTTP {response.status_code}"


def _parse_retry_after(header_value: str | None) -> float:
    if not header_value:
        return 1.0
    try:
        return max(0.0, float(header_value))
    except ValueError:
        return 1.0


class TmsClient:
    """Synchronous client for Dellivery's mock TMS API."""

    MAX_ATTEMPTS = 5
    TIMEOUT_SECONDS = 10.0
    BACKOFF_BASE_SECONDS = 0.5

    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], float] = time.time,
        max_per_minute: int = 25,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self._sleep = sleep
        self._now = now
        self._limiter = RollingWindowLimiter(
            max_requests=max_per_minute,
            window_seconds=60.0,
            now=now,
            sleep=sleep,
        )
        self._http = httpx.Client(
            base_url=self.base_url,
            transport=transport,
            timeout=self.TIMEOUT_SECONDS,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Accept": "application/json",
            },
        )

    def _backoff(self, attempt: int) -> float:
        base = self.BACKOFF_BASE_SECONDS * (2 ** (attempt - 1))
        jitter = random.uniform(0.0, 0.15)
        return base + jitter

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
        max_attempts: int | None = None,
    ) -> Any:
        attempts = max_attempts if max_attempts is not None else self.MAX_ATTEMPTS
        headers: dict[str, str] = {}
        if idempotency_key is not None:
            headers["Idempotency-Key"] = idempotency_key

        last_err: str | None = None
        for attempt in range(1, attempts + 1):
            self._limiter.acquire()
            try:
                response = self._http.request(
                    method,
                    path,
                    params=params,
                    json=json_body,
                    headers=headers if headers else None,
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_err = type(exc).__name__
                if attempt < attempts:
                    self._sleep(self._backoff(attempt))
                    continue
                raise TmsTransientError(f"TMS request failed after {attempts} attempts: {last_err}") from exc

            status = response.status_code
            if 200 <= status < 300:
                if not response.content:
                    return {}
                try:
                    return response.json()
                except ValueError as exc:
                    raise TmsError(f"Unparseable JSON response (HTTP {status})", code=f"HTTP_{status}") from exc

            if status == 422:
                code, message = _extract_error(response)
                raise TmsValidationError(code, message)

            if status == 409:
                _, message = _extract_error(response)
                raise TmsOptedOut(message)

            if status == 429:
                wait = _parse_retry_after(response.headers.get("retry-after")) + random.uniform(0.0, 0.25)
                last_err = "RATE_LIMITED"
                if attempt < attempts:
                    self._sleep(wait)
                    continue
                raise TmsTransientError(f"TMS rate limited after {attempts} attempts", retry_after=wait)

            if 500 <= status < 600:
                code, _ = _extract_error(response)
                last_err = f"HTTP_{status}_{code}"
                if attempt < attempts:
                    self._sleep(self._backoff(attempt))
                    continue
                raise TmsTransientError(f"TMS server error after {attempts} attempts: {last_err}")

            code, message = _extract_error(response)
            raise TmsError(f"TMS unexpected HTTP {status}: {code} {message}", code=code)

        raise TmsTransientError(f"TMS request exhausted retries: {last_err}")

    # ---- Read methods -------------------------------------------------------

    def list_open_ndrs_page(self, page: int = 1, per_page: int = 50) -> dict[str, Any]:
        return self._request(
            "GET",
            "/v1/ndr",
            params={"status": "open", "page": page, "per_page": per_page},
        )

    def list_open_ndrs(self, per_page: int = 50) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        page: int | None = 1
        while page is not None:
            data = self.list_open_ndrs_page(page=page, per_page=per_page)
            items = data.get("data") or []
            for item in items:
                ndr_id = item.get("ndr_id")
                if ndr_id is not None:
                    if ndr_id in seen_ids:
                        continue
                    seen_ids.add(ndr_id)
                events.append(item)
            page = data.get("next_page")
        return events

    def get_ndr_by_awb(self, awb: str) -> dict[str, Any] | None:
        data = self._request("GET", "/v1/ndr", params={"awb": awb})
        items = data.get("data") or []
        return items[0] if items else None

    def get_shipment(self, awb: str) -> dict[str, Any]:
        return self._request("GET", f"/v1/shipments/{awb}")

    def get_pincode(self, pincode: str) -> dict[str, Any]:
        return self._request("GET", f"/v1/pincodes/{pincode}")

    # ---- Write methods ------------------------------------------------------

    def reattempt(
        self,
        awb: str,
        date: str,
        slot: str,
        note: str,
        *,
        idempotency_key: str,
        _max_attempts: int | None = None,
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/v1/shipments/{awb}/reattempt",
            json_body={"date": date, "slot": slot, "note": note},
            idempotency_key=idempotency_key,
            max_attempts=_max_attempts,
        )

    def set_address(
        self,
        awb: str,
        line1: str,
        landmark: str,
        city: str,
        pincode: str,
        *,
        idempotency_key: str,
        _max_attempts: int | None = None,
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/v1/shipments/{awb}/address",
            json_body={
                "line1": line1,
                "landmark": landmark,
                "city": city,
                "pincode": pincode,
            },
            idempotency_key=idempotency_key,
            max_attempts=_max_attempts,
        )

    def set_prepaid(
        self,
        awb: str,
        *,
        idempotency_key: str,
        _max_attempts: int | None = None,
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/v1/shipments/{awb}/payment-mode",
            json_body={"mode": "prepaid"},
            idempotency_key=idempotency_key,
            max_attempts=_max_attempts,
        )

    def rto(
        self,
        awb: str,
        reason: str,
        *,
        idempotency_key: str,
        _max_attempts: int | None = None,
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/v1/shipments/{awb}/rto",
            json_body={"reason": reason},
            idempotency_key=idempotency_key,
            max_attempts=_max_attempts,
        )

    def opt_out(
        self,
        awb: str,
        *,
        idempotency_key: str,
        _max_attempts: int | None = None,
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/v1/shipments/{awb}/opt-out",
            json_body={},
            idempotency_key=idempotency_key,
            max_attempts=_max_attempts,
        )

    def create_sandbox_ndr(
        self,
        reason_code: str = "CUSTOMER_NOT_REACHABLE",
        language: str = "en",
        customer_name: str = "Demo Customer",
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            "/v1/sandbox/ndr",
            json_body={
                "reason_code": reason_code,
                "language": language,
                "customer_name": customer_name,
            },
        )
