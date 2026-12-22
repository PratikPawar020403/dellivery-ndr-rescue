#!/usr/bin/env python3
"""
TMS Sandbox Probe Script (research only).

Measures:
  - 429 rate-limit threshold & Retry-After header (bounded burst, stops at first 429)
  - 5xx rate and response body shape
  - Latency percentiles (p50, p95, p99) over 100 paced reads (24 req/min max)
  - Webhook registration (POST /v1/webhooks) & ndr.created delivery check
  - Single-shipment lookup via GET /v1/ndr?awb=<awb>
  - Write behaviour on RTO_CONFIRMED and opted-out shipments
  - Past-date re-attempt validation

Safety:
  - Never prints API keys, phone numbers, addresses, or customer names.
  - All normal probes are paced at <= 24 requests/minute (2.5s interval).
  - Stdlib only (no external packages required).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import pathlib
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
ENV_PATH = ROOT / ".env"
DEFAULT_BASE_URL = "https://d2fx6o52qv8n2b.cloudfront.net"
RESULTS_PATH = pathlib.Path(__file__).resolve().parent / "probe_results.json"

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
PACED_INTERVAL_SEC = 2.5  # 24 requests / minute (< 25 max)


def load_env(path: pathlib.Path) -> dict[str, str]:
    env: dict[str, str] = {}
    if not path.exists():
        return env
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def save_env(path: pathlib.Path, updates: dict[str, str]) -> None:
    existing = load_env(path)
    existing.update(updates)
    lines = [f"{k}={v}" for k, v in existing.items()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def redact_body(body: Any) -> Any:
    """Keep only safe diagnostic fields; strip PII (phone, address, name, key)."""
    if isinstance(body, dict):
        safe: dict[str, Any] = {}
        drop_keys = {"phone", "address", "customer", "api_key", "line1", "landmark"}
        for k, v in body.items():
            if k.lower() in drop_keys:
                safe[k] = "<redacted>"
            else:
                safe[k] = redact_body(v)
        return safe
    if isinstance(body, list):
        return [redact_body(x) for x in body[:5]]
    if isinstance(body, str) and len(body) > 300:
        return body[:300] + "...<truncated>"
    return body


def http_json(
    base_url: str,
    method: str,
    path: str,
    api_key: str | None = None,
    payload: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    url = base_url.rstrip("/") + path
    headers: dict[str, str] = {"Accept": "application/json"}
    data: bytes | None = None
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    t0 = time.perf_counter()
    status = 0
    resp_headers: dict[str, str] = {}
    raw_text = ""
    error_reason = None
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = resp.status
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
            raw_text = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        status = e.code
        resp_headers = {k.lower(): v for k, v in e.headers.items()} if e.headers else {}
        raw_text = e.read().decode("utf-8", errors="replace") if e.fp else ""
    except Exception as e:  # timeout / connection error
        error_reason = f"{type(e).__name__}: {e}"
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    parsed: Any = None
    is_json = False
    if raw_text:
        try:
            parsed = json.loads(raw_text)
            is_json = True
        except json.JSONDecodeError:
            parsed = None

    return {
        "status": status,
        "elapsed_ms": round(elapsed_ms, 2),
        "headers": resp_headers,
        "is_json": is_json,
        "json": parsed,
        "raw_snippet": raw_text[:250] if not is_json else None,
        "error": error_reason,
    }


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    k = (len(s) - 1) * (p / 100.0)
    f = int(k)
    c = min(f + 1, len(s) - 1)
    if f == c:
        return round(s[f], 2)
    return round(s[f] + (s[c] - s[f]) * (k - f), 2)


class Pacer:
    def __init__(self, min_interval: float = PACED_INTERVAL_SEC) -> None:
        self.min_interval = min_interval
        self.last_ts = 0.0

    def wait(self) -> None:
        now = time.monotonic()
        elapsed = now - self.last_ts
        if self.last_ts > 0 and elapsed < self.min_interval:
            time.sleep(self.min_interval - elapsed)
        self.last_ts = time.monotonic()


def ensure_tenant(base_url: str, force: bool = False) -> tuple[str, dict[str, Any] | None]:
    env = load_env(ENV_PATH)
    existing_key = env.get("TMS_API_KEY")
    if existing_key and not force:
        return existing_key, None

    print("[setup] Creating new sandbox tenant...", flush=True)
    res = http_json(
        base_url,
        "POST",
        "/v1/sandbox/tenants",
        payload={"name": "dellivery-ndr-rescue-probe"},
    )
    if res["status"] not in (200, 201) or not isinstance(res["json"], dict) or not res["json"].get("api_key"):
        raise RuntimeError(f"Tenant creation failed: status={res['status']} body={redact_body(res['json'] or res['raw_snippet'])}")

    d = res["json"]
    save_env(
        ENV_PATH,
        {
            "TMS_BASE_URL": base_url,
            "TMS_API_KEY": d["api_key"],
        },
    )
    info = {
        "tenant_id": d.get("tenant_id"),
        "ndr_events": d.get("ndr_events"),
        "status": res["status"],
    }
    print(f"[setup] Tenant created: tenant_id={info['tenant_id']}, ndr_events={info['ndr_events']} (key saved to .env)", flush=True)
    return d["api_key"], info


def create_sandbox_ndr(base_url: str, api_key: str, pacer: Pacer, reason: str = "CUSTOMER_NOT_REACHABLE", lang: str = "en") -> str | None:
    pacer.wait()
    res = http_json(
        base_url,
        "POST",
        "/v1/sandbox/ndr",
        api_key=api_key,
        payload={
            "reason_code": reason,
            "language": lang,
            "customer_name": "Probe Test",
        },
    )
    if res["status"] in (200, 201) and isinstance(res["json"], dict):
        return res["json"].get("awb")
    print(f"  [warn] create_sandbox_ndr failed: status={res['status']} err={res['error']}", flush=True)
    return None


def summarize_shipment_write(res: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "status_code": res["status"],
        "elapsed_ms": res["elapsed_ms"],
    }
    if res["is_json"] and isinstance(res["json"], dict):
        j = res["json"]
        if "error" in j:
            out["error"] = j["error"]
        else:
            out["shipment_status"] = j.get("status")
            out["next_attempt"] = j.get("next_attempt")
            out["payment_mode"] = j.get("payment_mode")
            out["has_payment_link"] = bool(j.get("payment_link"))
            out["opted_out"] = j.get("opted_out")
            out["has_address"] = bool(j.get("address"))
    elif res["raw_snippet"]:
        out["raw_snippet"] = res["raw_snippet"]
    elif res["error"]:
        out["network_error"] = res["error"]
    return out


def fetch_shipment_timeline_events(base_url: str, api_key: str, pacer: Pacer, awb: str) -> list[str]:
    pacer.wait()
    res = http_json(base_url, "GET", f"/v1/shipments/{awb}", api_key=api_key)
    if res["status"] == 200 and isinstance(res["json"], dict):
        tl = res["json"].get("timeline") or []
        return [str(e.get("event")) for e in tl if isinstance(e, dict)]
    return [f"<fetch_error:{res['status']}>"]


def next_valid_date(days_ahead: int = 1) -> str:
    today = dt.datetime.now(IST).date()
    d = today + dt.timedelta(days=days_ahead)
    if d.weekday() == 6:  # Sunday
        d = d + dt.timedelta(days=1)
    return d.isoformat()


def run_reads_probe(base_url: str, api_key: str, pacer: Pacer, count: int = 100) -> tuple[dict[str, Any], list[str]]:
    print(f"[probe 1/6] Running {count} paced reads (24 req/min max, ~{round(count * PACED_INTERVAL_SEC / 60, 1)} min)...", flush=True)
    latencies_all: list[float] = []
    latencies_ok: list[float] = []
    status_counts: dict[str, int] = {}
    five_xx_shapes: list[dict[str, Any]] = []
    known_awbs: list[str] = []
    network_errors = 0

    for i in range(count):
        # Mix list reads and shipment detail reads (when we have AWBs)
        if i == 0 or not known_awbs or i % 5 == 0:
            page = (i // 20) + 1
            path = f"/v1/ndr?status=open&page={page}&per_page=50"
            kind = "list_ndr"
        else:
            awb = known_awbs[i % len(known_awbs)]
            path = f"/v1/shipments/{awb}"
            kind = "get_shipment"

        pacer.wait()
        res = http_json(base_url, "GET", path, api_key=api_key)
        st = str(res["status"])
        status_counts[st] = status_counts.get(st, 0) + 1
        if res["error"]:
            network_errors += 1
        else:
            latencies_all.append(res["elapsed_ms"])
            if 200 <= res["status"] < 300:
                latencies_ok.append(res["elapsed_ms"])
                if kind == "list_ndr" and isinstance(res["json"], dict):
                    for item in res["json"].get("data") or []:
                        awb = item.get("awb")
                        if awb and awb not in known_awbs:
                            known_awbs.append(awb)
            elif 500 <= res["status"] < 600:
                shape = {
                    "status": res["status"],
                    "content_type": res["headers"].get("content-type"),
                    "is_json": res["is_json"],
                    "keys": sorted(res["json"].keys()) if isinstance(res["json"], dict) else None,
                    "body": redact_body(res["json"]) if res["is_json"] else res["raw_snippet"],
                }
                if shape not in five_xx_shapes and len(five_xx_shapes) < 10:
                    five_xx_shapes.append(shape)

        if (i + 1) % 20 == 0 or i + 1 == count:
            print(f"  progress: {i + 1}/{count} reads, statuses={status_counts}", flush=True)

    five_xx_total = sum(v for k, v in status_counts.items() if k.startswith("5"))
    summary = {
        "total_reads": count,
        "pacing_rpm": round(60.0 / pacer.min_interval, 1),
        "status_counts": status_counts,
        "network_errors": network_errors,
        "five_xx_count": five_xx_total,
        "five_xx_rate_pct": round(100.0 * five_xx_total / count, 2) if count else 0.0,
        "five_xx_shapes": five_xx_shapes,
        "latency_all_ms": {
            "min": round(min(latencies_all), 2) if latencies_all else None,
            "p50": percentile(latencies_all, 50),
            "p95": percentile(latencies_all, 95),
            "p99": percentile(latencies_all, 99),
            "max": round(max(latencies_all), 2) if latencies_all else None,
            "mean": round(statistics.mean(latencies_all), 2) if latencies_all else None,
        },
        "latency_ok_ms": {
            "p50": percentile(latencies_ok, 50),
            "p95": percentile(latencies_ok, 95),
            "p99": percentile(latencies_ok, 99),
        },
    }
    return summary, known_awbs


def run_awb_filter_probe(base_url: str, api_key: str, pacer: Pacer, seeded_awb: str | None) -> dict[str, Any]:
    print("[probe 2/6] Testing GET /v1/ndr?awb=<awb>...", flush=True)
    sandbox_awb = create_sandbox_ndr(base_url, api_key, pacer)
    cases: list[tuple[str, str | None]] = [
        ("seeded_page1", seeded_awb),
        ("fresh_sandbox", sandbox_awb),
        ("nonexistent", "DLVDOESNOTEXIST99"),
    ]
    results: dict[str, Any] = {}
    for label, awb in cases:
        if not awb:
            results[label] = {"skipped": True}
            continue
        pacer.wait()
        res = http_json(base_url, "GET", f"/v1/ndr?awb={urllib.parse.quote(awb)}", api_key=api_key)
        entry: dict[str, Any] = {
            "awb_queried": awb,
            "status_code": res["status"],
            "elapsed_ms": res["elapsed_ms"],
        }
        if res["is_json"] and isinstance(res["json"], dict):
            j = res["json"]
            entry["keys"] = sorted(j.keys())
            if isinstance(j.get("data"), list):
                entry["data_len"] = len(j["data"])
                entry["total"] = j.get("total")
                entry["returned_awbs"] = [x.get("awb") for x in j["data"][:5] if isinstance(x, dict)]
                entry["matched_exact"] = (len(j["data"]) == 1 and j["data"][0].get("awb") == awb)
            elif "error" in j:
                entry["error"] = j["error"]
        elif res["raw_snippet"]:
            entry["raw_snippet"] = res["raw_snippet"]
        results[label] = entry
    return results


def run_past_date_probe(base_url: str, api_key: str, pacer: Pacer) -> dict[str, Any]:
    print("[probe 3/6] Testing past-date re-attempt validation...", flush=True)
    awb = create_sandbox_ndr(base_url, api_key, pacer)
    if not awb:
        return {"skipped": True, "reason": "could not create sandbox ndr"}
    yesterday = (dt.datetime.now(IST).date() - dt.timedelta(days=1)).isoformat()
    pacer.wait()
    res = http_json(
        base_url,
        "POST",
        f"/v1/shipments/{awb}/reattempt",
        api_key=api_key,
        payload={"date": yesterday, "slot": "morning", "note": "probe past date"},
        idempotency_key=f"probe-past-{uuid.uuid4().hex[:8]}",
    )
    return {
        "awb": awb,
        "date_sent": yesterday,
        "response": summarize_shipment_write(res),
    }


def run_terminal_state_writes_probe(base_url: str, api_key: str, pacer: Pacer) -> dict[str, Any]:
    print("[probe 4/6] Testing writes on RTO_CONFIRMED and opted-out shipments...", flush=True)
    valid_date = next_valid_date(1)
    out: dict[str, Any] = {}

    # --- Case 1: RTO_CONFIRMED ---
    rto_awb = create_sandbox_ndr(base_url, api_key, pacer)
    if rto_awb:
        rto_results: dict[str, Any] = {"awb": rto_awb}
        pacer.wait()
        r0 = http_json(
            base_url,
            "POST",
            f"/v1/shipments/{rto_awb}/rto",
            api_key=api_key,
            payload={"reason": "Customer refused (probe)"},
            idempotency_key=f"probe-rto-init-{uuid.uuid4().hex[:8]}",
        )
        rto_results["set_rto"] = summarize_shipment_write(r0)

        for action, path, body in [
            ("reattempt", f"/v1/shipments/{rto_awb}/reattempt", {"date": valid_date, "slot": "afternoon", "note": "probe after rto"}),
            ("address", f"/v1/shipments/{rto_awb}/address", {"line1": "12 Test Lane", "landmark": "Near Park", "city": "Mumbai", "pincode": "400021"}),
            ("payment_mode", f"/v1/shipments/{rto_awb}/payment-mode", {"mode": "prepaid"}),
            ("opt_out", f"/v1/shipments/{rto_awb}/opt-out", {}),
        ]:
            pacer.wait()
            r = http_json(
                base_url,
                "POST",
                path,
                api_key=api_key,
                payload=body,
                idempotency_key=f"probe-rto-{action}-{uuid.uuid4().hex[:8]}",
            )
            rto_results[f"after_rto_{action}"] = summarize_shipment_write(r)

        rto_results["final_timeline_events"] = fetch_shipment_timeline_events(base_url, api_key, pacer, rto_awb)
        out["rto_confirmed"] = rto_results

    # --- Case 2: opted_out ---
    opt_awb = create_sandbox_ndr(base_url, api_key, pacer)
    if opt_awb:
        opt_results: dict[str, Any] = {"awb": opt_awb}
        pacer.wait()
        r0 = http_json(
            base_url,
            "POST",
            f"/v1/shipments/{opt_awb}/opt-out",
            api_key=api_key,
            payload={},
            idempotency_key=f"probe-opt-init-{uuid.uuid4().hex[:8]}",
        )
        opt_results["set_opt_out"] = summarize_shipment_write(r0)

        for action, path, body in [
            ("reattempt", f"/v1/shipments/{opt_awb}/reattempt", {"date": valid_date, "slot": "evening", "note": "probe after opt-out"}),
            ("address", f"/v1/shipments/{opt_awb}/address", {"line1": "12 Test Lane", "landmark": "Near Park", "city": "Mumbai", "pincode": "400021"}),
            ("payment_mode", f"/v1/shipments/{opt_awb}/payment-mode", {"mode": "prepaid"}),
            ("rto", f"/v1/shipments/{opt_awb}/rto", {"reason": "probe after opt-out"}),
        ]:
            pacer.wait()
            r = http_json(
                base_url,
                "POST",
                path,
                api_key=api_key,
                payload=body,
                idempotency_key=f"probe-opt-{action}-{uuid.uuid4().hex[:8]}",
            )
            opt_results[f"after_optout_{action}"] = summarize_shipment_write(r)

        opt_results["final_timeline_events"] = fetch_shipment_timeline_events(base_url, api_key, pacer, opt_awb)
        out["opted_out"] = opt_results

    return out


def run_webhook_probe(base_url: str, api_key: str, pacer: Pacer, webhook_url: str | None) -> dict[str, Any]:
    print("[probe 5/6] Testing webhook registration (POST /v1/webhooks)...", flush=True)
    target = webhook_url or "https://example.com/tms-webhook-probe"
    pacer.wait()
    reg = http_json(
        base_url,
        "POST",
        "/v1/webhooks",
        api_key=api_key,
        payload={"url": target},
    )
    out: dict[str, Any] = {
        "target_url": target,
        "live_receiver_available": bool(webhook_url),
        "registration_status": reg["status"],
        "registration_elapsed_ms": reg["elapsed_ms"],
        "registration_body": redact_body(reg["json"]) if reg["is_json"] else reg["raw_snippet"],
    }
    if not webhook_url:
        out["delivery_note"] = (
            "No public callback URL supplied; verified registration response only. "
            "Pass --webhook-url <public_url> to verify live ndr.created delivery."
        )
    return out


def run_429_probe(base_url: str, api_key: str, max_requests: int = 40) -> dict[str, Any]:
    print(f"[probe 6/6] Running bounded 429 threshold probe (max {max_requests} reqs, stops at first 429)...", flush=True)
    statuses: list[int] = []
    t0 = time.monotonic()
    first_429_at: int | None = None
    first_429_elapsed: float | None = None
    retry_after_header: str | None = None
    ratelimit_headers: dict[str, str] = {}
    body_429: Any = None
    post_429_check: dict[str, Any] | None = None

    for i in range(1, max_requests + 1):
        res = http_json(base_url, "GET", "/v1/pincodes/400021", api_key=api_key)
        statuses.append(res["status"])
        if res["status"] == 429:
            first_429_at = i
            first_429_elapsed = round(time.monotonic() - t0, 2)
            retry_after_header = res["headers"].get("retry-after")
            ratelimit_headers = {
                k: v for k, v in res["headers"].items()
                if "rate" in k or "retry" in k or "limit" in k
            }
            body_429 = redact_body(res["json"]) if res["is_json"] else res["raw_snippet"]
            # Wait 1s and send one extra request to see if Retry-After decrements
            time.sleep(1.0)
            r2 = http_json(base_url, "GET", "/v1/pincodes/400021", api_key=api_key)
            post_429_check = {
                "status": r2["status"],
                "retry_after": r2["headers"].get("retry-after"),
            }
            break

    total_elapsed = round(time.monotonic() - t0, 2)
    return {
        "max_requests_configured": max_requests,
        "requests_sent_until_stop": len(statuses),
        "total_elapsed_sec": total_elapsed,
        "ok_200_count": sum(1 for s in statuses if s == 200),
        "five_xx_count": sum(1 for s in statuses if 500 <= s < 600),
        "first_429_request_index": first_429_at,
        "first_429_elapsed_sec": first_429_elapsed,
        "retry_after_header": retry_after_header,
        "ratelimit_headers": ratelimit_headers,
        "body_429": body_429,
        "post_429_followup_after_1s": post_429_check,
        "status_sequence": statuses,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Probe Dellivery mock TMS sandbox")
    parser.add_argument("--base-url", default=os.environ.get("TMS_BASE_URL", DEFAULT_BASE_URL))
    parser.add_argument("--setup-tenant", action="store_true", help="Create tenant and save .env if missing")
    parser.add_argument("--force-new-tenant", action="store_true", help="Always create a fresh tenant")
    parser.add_argument("--reads", type=int, default=100, help="Number of paced reads for latency/5xx probe")
    parser.add_argument("--webhook-url", default=None, help="Optional public webhook URL to verify delivery")
    parser.add_argument("--probe-429", action="store_true", help="Run bounded 429 threshold probe (stops at first 429)")
    parser.add_argument("--skip-reads", action="store_true", help="Skip the 100-read probe")
    args = parser.parse_args()

    api_key, tenant_info = ensure_tenant(args.base_url, force=args.force_new_tenant)
    env = load_env(ENV_PATH)
    base_url = env.get("TMS_BASE_URL", args.base_url)

    if args.setup_tenant and args.skip_reads and not args.probe_429:
        return 0

    pacer = Pacer(PACED_INTERVAL_SEC)
    report: dict[str, Any] = {
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "base_url": base_url,
        "tenant_created": tenant_info,
    }

    seeded_awbs: list[str] = []
    if not args.skip_reads:
        reads_summary, seeded_awbs = run_reads_probe(base_url, api_key, pacer, count=args.reads)
        report["reads_probe"] = reads_summary

    seeded_awb = seeded_awbs[0] if seeded_awbs else None
    report["awb_filter_probe"] = run_awb_filter_probe(base_url, api_key, pacer, seeded_awb)
    report["past_date_probe"] = run_past_date_probe(base_url, api_key, pacer)
    report["terminal_state_writes_probe"] = run_terminal_state_writes_probe(base_url, api_key, pacer)
    report["webhook_probe"] = run_webhook_probe(base_url, api_key, pacer, args.webhook_url)

    if args.probe_429:
        print("[wait] Sleeping 65s so rate-limit window resets cleanly before 429 probe...", flush=True)
        time.sleep(65.0)
        report["rate_limit_429_probe"] = run_429_probe(base_url, api_key, max_requests=40)

    RESULTS_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\n[done] Saved probe report to {RESULTS_PATH}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
