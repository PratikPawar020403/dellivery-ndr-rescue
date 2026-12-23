# Interface contract used by the tests

The tests are written first. The builder must make the code match these signatures exactly. All code is **synchronous** (httpx.Client, plain functions, FastAPI sync endpoints). If a signature here seems wrong, flag it; do not edit the tests.

## Injected dependencies (so tests control time, network and the model)
- `now`: a callable returning epoch seconds as a float.
- `sleep`: a callable taking seconds.
- `transport`: an `httpx.BaseTransport` passed to the TMS client (tests pass `httpx.MockTransport`).
- `llm`: a callable `llm(prompt: str) -> dict` returning `{"text": <JSON string>, "input_tokens": int, "output_tokens": int}`. It may raise (timeout, 429); the code must survive that.

## app.tms.client
```python
TmsClient(base_url, api_key, *, transport=None, sleep=time.sleep, now=time.time)
  .list_open_ndrs() -> list[dict]            # all pages, de-duplicated by ndr_id
  .get_ndr_by_awb(awb) -> dict | None        # None when data == []
  .get_shipment(awb) -> dict
  .get_pincode(pincode) -> dict              # {"pincode","valid","serviceable"}
  .reattempt(awb, date, slot, note, *, idempotency_key) -> dict
  .set_address(awb, line1, landmark, city, pincode, *, idempotency_key) -> dict
  .set_prepaid(awb, *, idempotency_key) -> dict
  .rto(awb, reason, *, idempotency_key) -> dict
  .opt_out(awb, *, idempotency_key) -> dict
exceptions: TmsValidationError(code, message), TmsOptedOut, TmsTransientError
```
Every attempt, including retries, counts toward the limiter (max 25 per rolling 60 s). `Retry-After` is honoured. Max 5 attempts on 5xx or timeout.

## app.store.db
```python
Database(path_or_memory)           # ":memory:" in tests
  .get_intent(key) -> obj | None   # obj.status in {"PENDING","DONE","MISMATCH","REJECTED","FAILED"}
```

## app.tms.writes
```python
WriteService(client, db, now=time.time)
  .apply(awb, action, payload) -> Result   # action in {"reattempt","address","prepaid","rto","opt_out"}
  WriteService.make_key(awb, action, payload) -> str   # 32 hex chars, static
Result: .status in {"DONE","MISMATCH","REJECTED","BLOCKED","FAILED"}, .error_code (str|None), .key
```
payloads: reattempt `{"date","slot","note"}`; address `{"line1","landmark","city","pincode"}`; prepaid `{}`; rto `{"reason"}`; opt_out `{}`.
`BLOCKED` means no request was sent because the shipment is locally RTO_CONFIRMED or opted out.

## app.convo.nlu
```python
Nlu(llm=None, rules_first=True)
```
`rules_first=False` makes the model be consulted on every turn that is not STOP, so tests can inspect prompts.

## app.convo.engine
```python
Engine(db, tms_factory, nlu, now, sleep, brands=None, default_tms_key=None,
       price_per_1k_input=0.0, price_per_1k_output=0.0)
  .start(awb, tms_api_key=None) -> (conversation_id: str, messages: list[str])
  .handle_message(conversation_id, text) -> list[str]   # only after any TMS write is finished
  .tick() -> list[tuple[str, str]]                      # (conversation_id, text) for reminders sent now
  .get_conversation(cid) -> obj   # .state .mode .language .brand .reason_code .awb .messages[{"role","text"}] .events[{"at","type","detail"}]
  .list_conversations(**filters) -> list[obj]           # filters: status, reason_code, brand, language, mode
  .takeover(cid, operator) / .hand_back(cid)
  .operator_reply(cid, text) -> str
  .metrics() -> dict
```
States: `OPENED, COLLECTING, CONFIRMING, DONE, REMINDED, HANDED_TO_OPS, CLOSED, OPTED_OUT`. Modes: `agent`, `human`.
`metrics()` keys: `contacted, replied, resolved, rescued, rescued_pct, handed_to_ops, opt_outs, mismatches, median_time_to_resolve_seconds, cost_per_rescued`.
`resolved` = a TMS outcome was written (including RTO). `rescued` = resolved with reattempt, address or prepaid. `rescued_pct = rescued / contacted * 100`.

## app.safety
```python
mask(text, known_name=None) -> MaskResult    # .text (masked), .unmask(s) -> str
guard.check(text) -> GuardResult             # .ok (bool), .reason (str|None)
```

## app.main and app.poller
```python
create_app(engine, eval_hooks=False) -> FastAPI
poll_once(engine, client) -> int             # number of NEW conversations started
```
Routes: see `docs/spec.md` sections 7 and 9. Console routes used by the tests:
`GET /api/console/conversations?reason_code=&brand=&status=`, `GET /api/console/conversations/{id}`,
`POST /api/console/conversations/{id}/takeover` (json `{"operator"}`), `POST .../hand-back`,
`POST .../reply` (json `{"text"}`), `GET /api/console/metrics`.
When the TMS cannot be reached after retries, the eval start route returns HTTP 503 with JSON `{"error": ..., "messages": [{"text": ...}]}`. An unknown AWB returns 404 with `{"error": ...}`.

## app.convo.parse (pure functions, tested in tests/test_parse.py)
```python
is_stop(text) -> bool                       # an opt-out COMMAND, not any sentence containing "stop"
detect_language(text) -> "en"|"hinglish"|"hi"|"ta"
yes_no(text) -> "yes"|"no"|None
classify_intent(text) -> str|None           # one of the intents in docs/spec.md section 5, or None
parse_slot_request(text, today: date) -> SlotRequest   # .date: date|None, .slot: "morning"|"afternoon"|"evening"|None
check_window(d: date, today: date) -> "ok"|"past"|"too_far"|"sunday"   # precedence: past, too_far, sunday
nearest_valid_day(d: date, today: date) -> date         # inside today..today+3 and not a Sunday
extract_pincode(text) -> str|None           # first run of 5 or 6 digits
pincode_format_ok(p: str) -> bool           # exactly 6 digits
parse_address(text) -> AddressParts         # .line1 .landmark .pincode, each str|None
```
`is_stop` must be False for "You people are useless idiots, stop wasting my time" (abuse, sample CONV159).
`parse_slot_request` reports the requested date as is, even if it is a Sunday or out of range; the engine applies `check_window`.
