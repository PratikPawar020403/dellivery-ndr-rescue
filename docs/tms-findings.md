# TMS findings

Verified by hand with Postman against `https://d2fx6o52qv8n2b.cloudfront.net` on 2026-12-21.
Sections marked TO PROBE have not been tested yet.

## Tenant and data
- `POST /v1/sandbox/tenants {"name"}` returns `{tenant_id, api_key, ndr_events}`. A new tenant is seeded with 2000 NDR events, all open.
- Live AWBs look like `DLV2036100000` (seeded) and `DLVSE5D6C81B` (sandbox-created). They differ from the pack's `DLVSAMPLE...` AWBs, so the pack's AWBs do not work here.
- `POST /v1/sandbox/ndr` returns the NDR event itself (same 12 fields as the feed). Its `courier_remark` is always "Phone switched off, no answer at door" regardless of reason_code, so rely on `reason_code`.

## Reading
- `GET /v1/ndr?status=open&page=1&per_page=50` returns `{data[50], page, per_page, total, next_page}`. `next_page` is a number, null on the last page.
- NDR event fields: `ndr_id, awb, brand, reason_code, courier_remark, attempt_no, attempted_at, payment_mode, cod_amount, customer{name,phone,preferred_language}, address{line1,city,pincode}, items[]`.
- `GET /v1/shipments/{awb}` returns `{awb, brand, status, payment_mode, cod_amount, address, next_attempt, opted_out, timeline[]}`. Timeline entries are `{at (UTC), event, detail}`. Initial status is `NDR`.
- Read these fields after every write: `status`, `next_attempt`, `payment_mode`, `payment_link`, `opted_out`, `address`.

## Writes
Write responses return `{awb, status, next_attempt, address, payment_mode, payment_link, opted_out}`.

- **reattempt**: status becomes `REATTEMPT_SCHEDULED`, `next_attempt = {date, slot}`. Timeline gets `REATTEMPT_SCHEDULED` with detail `"<date> <slot>: <note>"`.
- **address**: stores `line1, landmark, city, pincode`. A `landmark` field appears only after an address write. Status and `next_attempt` unchanged.
- **payment-mode**: `payment_mode` becomes `PREPAID_PENDING`, `payment_link` is set by the TMS (the agent does not generate it).
- **rto**: status becomes `RTO_CONFIRMED`, `next_attempt` becomes null. Timeline gets `RTO_CONFIRMED` with the reason as detail.
- **opt-out**: `opted_out` becomes true. Status unchanged. The agent must check this flag before any outbound message.

## Idempotency (most important)
Tested on re-attempts.
1. Same key, same payload, sent twice: second response is identical, timeline has ONE entry.
2. Different key, same payload: a SECOND `REATTEMPT_SCHEDULED` timeline entry is created (duplicate).
3. Same key, different payload: returns HTTP 200 with the ORIGINAL result. The change is silently ignored. No error.
4. New key, different payload: a genuine change. `next_attempt` is overwritten (latest wins) and a new timeline entry is added.
5. No key: not tested, expected to duplicate (the TMS engineer said it does not dedupe without a key).

Rules that follow:
- Build the key deterministically from `awb + action + normalised payload`, so a changed request gets a new key and a retry of the same request reuses its key.
- Never trust a 200. After a write, compare the shipment's real state with the intended one and flag a mismatch.
- On timeout or 5xx, read the shipment back before retrying.

## Errors and validation
- Error body: `{"error": {"code", "message"}}`.
- Validation errors return HTTP 422 (confirmed for Sunday, probably also for the others). Do not retry a 422.
- `BAD_DATE`: `"date must be between 2026-12-21 and 2026-12-24"`. The window is today to +3 days, inclusive, in IST. A Sunday (2026-12-27) returned the same BAD_DATE message; it was also outside the window, so a Sunday inside the window is untested. Apply the no-Sunday rule in the client.
- `NOT_SERVICEABLE`: `"We do not deliver to this pincode"`, returned when an address write uses an unserviceable pincode. HTTP status not recorded; expected 422.
- A GET sent to a POST-only route returned a CloudFront 403 HTML page, not JSON.

## Pincodes
`GET /v1/pincodes/{p}` returns `{pincode, valid, serviceable}`.
- `400021` -> valid true, serviceable true.
- `41102` (5 digits) -> valid false, serviceable false. No error status.
- `999999` -> valid true, serviceable false.

Agent behaviour: write an address only when `serviceable` is true. If `valid` is false, ask the customer to recheck the digits. If valid but not serviceable, say the area cannot be served.

## TO PROBE
- At what request rate does 429 start, and is `Retry-After` sent? Do 429s count against the limit?
- 5xx rate, shape of a 5xx body, latency percentiles.
- Webhook (`POST /v1/webhooks`): does it deliver `ndr.created`, how reliably, what payload?
- `?awb=` lookup on `/v1/ndr` for an arbitrary shipment.
- Behaviour of writes on a shipment that is already `RTO_CONFIRMED` or opted out.
- A re-attempt for a past date.

## Scripted probes
Run via [scripts/probe_tms.py](file:///c:/Users/prati/OneDrive/Desktop/dellivery-ndr-rescue/scripts/probe_tms.py) on 2026-12-21 against tenant `ta7cbb360` (2,000 seeded NDR events). Raw JSON report: [scripts/probe_results.json](file:///c:/Users/prati/OneDrive/Desktop/dellivery-ndr-rescue/scripts/probe_results.json). Normal probes paced at 24 req/min (2.5s interval).

### Rate limit (429) and `Retry-After`
- Bounded burst against `GET /v1/pincodes/400021` (after a 65s reset wait):
  - First `429` occurred on request **31** (after 27× `200` and 3× `500` in 4.56s). **500s count toward the 30 req/min limit.**
  - `Retry-After` header is sent as integer seconds (observed `"17"`). A follow-up request 1s later returned `429` with `Retry-After: "16"` (decrements normally, does not extend the window).
  - No `X-RateLimit-*` headers observed.
  - Body shape: `{"error": {"code": "RATE_LIMITED", "message": "Too many requests"}}`.
- Zero `429`s occurred during the 100 paced reads at 24 req/min.

### 5xx rate, body shape, and latency (100 paced reads)
- Mix of `GET /v1/ndr?status=open&page=...&per_page=50` and `GET /v1/shipments/{awb}` at 24 req/min.
- Status counts: `200` = 85, `500` = 15, network errors = 0.
- **5xx rate:** `15.0%` (15/100).
- **5xx body shape** (`application/json`): `{"error": {"code": "INTERNAL", "message": "Upstream timeout"}}`.
- **Latency (all 100 reads):** min `102.41 ms`, **p50 `140.57 ms`**, **p95 `186.56 ms`**, p99 `207.33 ms`, max `360.64 ms`, mean `146.66 ms`.
- **Latency (`200` OK only):** p50 `141.14 ms`, p95 `187.02 ms`, p99 `230.56 ms`.

### Single-shipment lookup (`GET /v1/ndr?awb=<awb>`)
- Seeded AWB (`DLVA7CB100000`): HTTP `200`, `{data[1], next_page, page, per_page, total}` with `total: 1` (exact match).
- Fresh sandbox-created AWB (`DLVSE50EE4F1`): HTTP `200`, `total: 1` (exact match).
- Non-existent AWB (`DLVDOESNOTEXIST99`): HTTP `200`, `data: []`, `total: 0` (no `404`).

### Past-date re-attempt validation
- Sent `2026-12-20` (yesterday IST) on fresh sandbox NDR `DLVS38B04F39`:
  - HTTP `422`, `{"error": {"code": "BAD_DATE", "message": "date must be between 2026-12-21 and 2026-12-24"}}`.

### Writes on terminal/opted-out shipments
- **`RTO_CONFIRMED` (`DLVSD5ECD940`) — NOT guarded by TMS:**
  - After `rto` succeeded (`status: RTO_CONFIRMED`), calling `reattempt`, `address`, `payment-mode`, and `opt-out` all returned HTTP `200` and mutated the shipment. `reattempt` flipped `status` back to `REATTEMPT_SCHEDULED`.
  - Final timeline: `DELIVERY_FAILED` → `RTO_CONFIRMED` → `REATTEMPT_SCHEDULED` → `ADDRESS_UPDATED` → `PAYMENT_LINK_SENT` → `CUSTOMER_OPTED_OUT`.
  - **Implication:** our client/orchestrator must enforce that `RTO_CONFIRMED` is terminal and block subsequent writes.
- **`opted_out` (`DLVSE1EF1F5D`) — guarded by TMS:**
  - After `opt-out` succeeded (`opted_out: true`), calling `reattempt`, `address`, `payment-mode`, and `rto` all returned HTTP **`409`**: `{"error": {"code": "OPTED_OUT", "message": "Customer opted out of messages"}}`.
  - Final timeline stayed `DELIVERY_FAILED` → `CUSTOMER_OPTED_OUT`.

### Webhook (`POST /v1/webhooks`)
- Registration with placeholder `https://example.com/tms-webhook-probe` returned HTTP `200` with `{"url": "https://example.com/tms-webhook-probe"}`.
- Live `ndr.created` event delivery was **not verified** in this run (no public callback URL/receiver available). Pass `--webhook-url <public_url>` to test live delivery; keep polling `/v1/ndr` as primary ingestion.
