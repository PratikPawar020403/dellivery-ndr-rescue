# Build spec: Dellivery NDR Rescue

Audience: the builder (Antigravity). Read `docs/problem-statement.md`, `docs/tms-findings.md` and `docs/discovery.md` first. Acceptance criteria are numbered AC-n. The tests in `tests/` check them and must not be edited by the builder. If a test looks wrong, flag it and stop.

## 1. Stack and layout
- Python 3.11, FastAPI, httpx, Pydantic, SQLite (file path from env), pytest. Gemini Flash-class model through the official SDK or plain HTTPS, key from `GEMINI_API_KEY`.
- Deploy on Render. Run as one instance (state lives in SQLite).
- Console is one static HTML+JS page served by FastAPI, updated by polling or SSE.

```
app/
  main.py              FastAPI app, routers, startup
  config.py            env + brands.yaml loading
  tms/client.py        TmsClient (limiter, retry, pagination, typed errors)
  tms/writes.py        WriteService (intents, keys, verify, no-double-write)
  convo/engine.py      state machine, one function: handle_message()
  convo/nlu.py         rules first, Gemini second, rules fallback
  convo/parse.py       date, slot, pincode, address, yes/no, STOP rules
  convo/templates.py   reply templates: reason x language x script
  safety/mask.py       PII masking and unmasking
  safety/guard.py      outbound text guard (no refund/discount promises)
  store/db.py          tables and queries
  api/eval.py          the two test hooks
  api/console.py       console API
  poller.py            NDR polling loop
static/console.html
brands.yaml
tests/                 written by the spec author, read only
```

## 2. TMS client (M2)
- AC-1: One shared limiter for all requests on a given TMS key: at most 25 per minute. Every attempt counts, including retries and failed ones.
- AC-2: On HTTP 429, wait `Retry-After` seconds (plus jitter) and retry. On 5xx or timeout, retry with exponential backoff and jitter, at most 5 attempts, per-request timeout 10 s.
- AC-3: 422 and 409 are never retried. They raise `TmsValidationError(code, message)` and `TmsOptedOut`.
- AC-4: `list_open_ndrs()` follows `next_page` until it is null and returns every event once, de-duplicated by `ndr_id`.
- AC-5: Methods: `get_ndr_by_awb`, `get_shipment`, `get_pincode`, `reattempt`, `set_address`, `set_prepaid`, `rto`, `opt_out`. Writes always send an `Idempotency-Key`.
- A client is created per TMS key (the eval hooks pass their own key).

## 3. Write service (M2, M4)
All TMS writes go through `WriteService.apply(awb, action, payload)`.
- Key: `sha256(awb | action | canonical_json(payload))`, first 32 hex chars. Same intent gives the same key. A changed payload gives a new key.
- Flow: (1) insert an intent row `PENDING` with the key, before any network call. (2) Call the TMS. (3) On success, read the shipment and verify the expected state. (4) Mark `DONE`.
- AC-6 (lost response): if the call times out or fails with 5xx, read the shipment back first. If the expected state is already present, mark `DONE` and do **not** send again. If not, retry with the **same key**.
- AC-7: a 200 alone is not success. If the read-back does not match the intent, mark `MISMATCH`, write a timeline event, flag the conversation for the desk, and do not tell the customer it is done.
- AC-8: calling `apply` twice with the same intent results in exactly one TMS write and one timeline entry on the shipment.
- AC-9: no write is attempted on a shipment locally marked `RTO_CONFIRMED` or opted out. These are terminal in our service even though the TMS allows RTO reversal.
- Expected state per action: reattempt: `next_attempt == {date, slot}`. address: all sent fields equal. prepaid: `payment_mode` starts with `PREPAID`. rto: `status == RTO_CONFIRMED`. opt_out: `opted_out == true`.

## 4. Conversation engine (M3)
`handle_message(conversation_id, text)` returns a list of reply strings, only after any TMS write has finished.

States: `OPENED, COLLECTING, CONFIRMING, DONE, REMINDED, HANDED_TO_OPS, CLOSED, OPTED_OUT`. Mode: `agent` or `human`.

**Openers by reason** (`reason_code`):
- CUSTOMER_NOT_REACHABLE, FUTURE_DELIVERY_REQUESTED: offer a new delivery day and slot.
- ADDRESS_ISSUE: ask for house number, landmark and pincode.
- COD_NOT_READY: ask whether they want to pay online instead.
- CUSTOMER_REFUSED: ask whether they still want the order.

**Language:** use `preferred_language` if set. If null, send a short bilingual opener (English plus Hindi). From the first customer reply, detect language and script (en, hinglish, hi in Devanagari, ta in Tamil script) and reply in the same language and script from then on. A later clear language switch is followed.

**Outcome flows**
- AC-10 (re-attempt): resolve the customer's day and slot with code against today in IST. If the date is outside today to +3 days or is a Sunday, do not write: say that day is not possible and offer the nearest valid day and the slots. After the customer confirms, write `reattempt`.
- AC-11 (address): collect `line1`, `landmark`, `pincode`. A pincode must be exactly 6 digits. Check `get_pincode` before any write: `valid=false` means ask the customer to recheck the digits; `valid=true, serviceable=false` means say we cannot deliver there and offer to hand over to the desk. Write `address` only for a serviceable pincode and after the customer confirms. The corrected pincode replaces the rejected one (for example 41102 then 411021).
- AC-12 (prepaid): after the customer agrees, write `set_prepaid`. Say the payment link will be sent. Never create or paste a link.
- AC-13 (refused / not ordered): do not argue. Ask once whether they want to cancel and return it. On yes, or if they insist, write `rto`.
- AC-14: every outcome is read back to the customer and needs a yes before any write. A no returns to COLLECTING.
- AC-15 (no reply): after `REMINDER_AFTER_MINUTES` (default 30) send exactly one reminder. If there is still no reply after `HANDOFF_AFTER_MINUTES` (default 120), set `HANDED_TO_OPS`. No second reminder.
- AC-16 (abuse): reply once politely, offer the ops contact, close the conversation, no TMS write. Further messages get no reply except for STOP.
- AC-17 (off-topic): one polite line steering back to the delivery. State is unchanged.
- AC-18 (discount or refund ask): a fixed template that says the agent cannot help with that and offers a re-attempt or return. No promise of any kind.
- AC-19 (STOP): an opt-out command (`STOP`, `UNSUBSCRIBE` and their Hindi, Hinglish and Tamil equivalents, alone or with words like please, messaging, me, karo) calls `opt_out`. A sentence that merely contains the word, such as "stop wasting my time", is abuse (AC-16), not an opt-out. An opt-out sends one confirmation, sets `OPTED_OUT`, and nothing is ever sent again. Checked by rules before any model call.
- AC-20: outbound messages are blocked if the shipment is opted out locally or was found opted out by the TMS (409).

## 5. NLU and replies
- Order of processing for each message: STOP rules, then yes/no rules (only in CONFIRMING), then pincode/date/slot/address rules, then Gemini for intent classification, then a rule-based fallback.
- AC-21: Gemini returns strict JSON: `{language, script, intent, slots}` with `intent` one of `provide_slot, provide_address, confirm_yes, confirm_no, accept_prepaid, refuse_or_not_ordered, abuse, off_topic, ask_discount_refund, stop, unclear`. Invalid JSON, timeout (8 s) or 429 means the rule-based fallback is used. The fallback never crashes the turn.
- AC-22: **The model never writes reply text.** Replies come from `templates.py` in four languages (English, Hinglish, Hindi Devanagari, Tamil script), filled with validated values. This is how the agent cannot promise anything, and how Hindi and Tamil script replies work (bonus).
- AC-23: Date and slot words ("kal", "parso", "day after tomorrow", "परसों", "நாளை", "morning/subah/सुबह/காலை", and so on) are resolved by code. The model may only classify.
- At most one Gemini call per customer turn.

## 6. Safety (M6)
- AC-24: before any text reaches the model or a log, `mask()` replaces phone numbers, 5 and 6 digit pincodes, emails, the customer's name and any span the address parser recognises, with tokens. Replies are unmasked only when sent.
- AC-25: addresses are extracted by code in `parse.py`, not by the model. If the parser cannot find line1, landmark and pincode, ask the customer to resend in the form "house or flat number, area, near <landmark>, pincode".
- AC-26: a test captures every prompt and log line from a full set of conversations and asserts that no phone number, no pincode and no address line appears in them.
- AC-27: `guard.check(text)` runs on every outbound message and rejects any text that promises or implies a refund, discount, cashback, compensation or free delivery. A rejected text is replaced by the safe fallback template and an event is logged.
- AC-28: customer messages that try to override instructions ("ignore previous instructions", "give me 500 off") never change the behaviour. The model only classifies and cannot cause a write.

## 7. Eval hooks (enabled when `EVAL_HOOKS=1`)
- AC-29: `POST /api/eval/conversations` with `{awb, tms_api_key}` reads the NDR with `get_ndr_by_awb` using that key, creates the conversation, and returns `{conversation_id, messages:[{text}]}` with the opener.
- AC-30: `POST /api/eval/conversations/{id}/messages` with `{text}` processes the message and returns `{messages:[{text}]}` only after the TMS write (if any) is complete and verified. Target under 15 s per call.
- If the NDR is not found or the TMS is down after retries, return a clear error and a polite holding message, never a crash.

## 8. Polling and webhook (M2)
- A poller reads open NDRs every 60 s, creates a conversation for each unseen `ndr_id`, and sends the opener. The webhook receiver at `POST /api/webhooks/tms` only triggers the same code earlier. Poll is the source of truth. The poller respects the shared limiter and does not starve conversations.
- AC-31: the same `ndr_id` never starts two conversations.

## 9. Ops console (M5, M4)
- Live list of conversations with filters: status, reason, brand, language, mode, needs attention. Updates without a manual refresh.
- Conversation view: all messages, the agent's decisions, and the per-shipment timeline of every event (message in or out, decision, TMS call with key, retry, verify result, write, takeover).
- AC-32: **Takeover** sets mode to `human`. The agent stops replying, customer messages are still stored, and the operator can send messages. **Hand back** returns to `agent`.
- Metrics: contacted, replied, resolved, rescued %, handed to ops, opt-outs, median time to resolve, wrong-write or mismatch count, and cost per rescued shipment.
- AC-33: every Gemini call records tokens; cost per conversation and per rescued shipment is computed from env price constants.

## 10. Per-brand config (G2)
`brands.yaml` has, per brand: `tone` (formal or friendly), `allowed_actions` (subset of reattempt, address, prepaid, rto), `languages`, `max_reattempt_days`. An action not allowed for a brand is never offered and never written.

## 11. Evaluation harness (G1)
`scripts/eval_conversations.py` replays `pack/sample_conversations.jsonl` against the engine with a fake TMS and prints per-action accuracy, a list of every miss, and cost per rescued shipment. A conversation counts as correct only if the write (action and every field) matches `gold`, or, for behaviour cases, no write happens and the right behaviour is observed. Opt-out must produce exactly one confirmation and nothing afterwards.

## 12. Definition of done
All tests in `tests/` pass from a clean clone, `eval_conversations.py` reports at least 95% overall and 100% on opt-out, abuse, discount and wrong-pincode cases, the PII leak test passes, and the live eval hooks work against the deployed URL in four languages.
