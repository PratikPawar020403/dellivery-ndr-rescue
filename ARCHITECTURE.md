# Architecture

An agent that rescues failed COD deliveries: it messages the customer, agrees what to do, and writes the result to the TMS.

```mermaid
flowchart LR
  TMS[Mock TMS] -- paged polling --> P[Poller]
  C[Customer web chat] <--> API[FastAPI]
  EH[Eval hooks] --> API
  OPS[Ops console] <--> API
  P --> E[Conversation engine]
  API --> E
  E --> R[Rules and parsers]
  R -. only if unsure and safe to send .-> M[Masker] -.-> LLM[Gemini: classify only]
  E --> T[Templates and promise guard]
  E --> W[Write service]
  W -- idempotency key, then read back --> TMS
  E --> DB[(SQLite)]
  W --> DB
```

## One failed delivery
1. The poller finds an open NDR (or an eval hook starts it).
2. The engine picks a fixed opening message for the failure reason, brand and language.
3. The customer replies. STOP is checked first, then rules; the model is consulted only when needed.
4. The date, slot or pincode is validated.
5. The customer confirms.
6. The write service records the intent, sends it with an idempotency key, reads the shipment back and only then reports success.

## Modules
| Path | Job |
|---|---|
| `app/convo/engine.py` | Conversation states, confirmation, reminder, hand-off, takeover |
| `app/convo/parse.py`, `nlu.py` | Read dates, slots, addresses and intent |
| `app/convo/llm.py` | Gemini call for classification |
| `app/convo/templates.py` | All customer-facing replies |
| `app/safety/` | PII masking and promise guard |
| `app/tms/client.py` | Retries, backoff, rate limit, pagination |
| `app/tms/writes.py` | Idempotent writes with read-back |
| `app/poller.py` | Picks up new NDRs within the request budget |
| `app/store/db.py` | SQLite storage |
| `app/main.py`, `server.py` | HTTP API, pages, startup |
| `brands.yaml` | Per-brand tone, languages and allowed actions |

## Design rules
- Code decides what to say and what to write. The model cannot do either.
- A message goes to the model only if it has no address sign, no number and at most 6 words.
- A TMS success reply is not trusted until the shipment is read back.

Trade-offs are in the [README](README.md). See also [safety](docs/safety.md) and [evaluation](docs/eval-report.md).

## Limits
SQLite on free hosting resets on restart. Channels are simulated: no real WhatsApp. Address detection is not complete.
