# Dellivery NDR Rescue

AI agent that rescues failed COD deliveries over a WhatsApp-style chat (English, Hinglish, Hindi Devanagari, Tamil script) and writes verified, idempotent outcomes back to the mock TMS.

## Architecture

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
  E --> DB[(SQLite: conversations, events, write intents)]
  W --> DB
```

## Key decisions

| Decision | Why | Cost of it |
|---|---|---|
| Rules first; the model only classifies | Replies and writes are decided by code, so the model cannot promise or book anything | New phrasings can be missed |
| Fixed reply templates | No invented promises; Hindi and Tamil script are predictable | Replies sound less natural |
| Confirm before every write (STOP excepted) | A misread date or address is caught by the customer | One extra turn |
| Idempotency key from AWB, action and payload, then read back | The TMS can apply a write and lose the response | Extra reads against the request limit |
| Polling, not webhooks | Webhook delivery was not verified | Slower to notice new NDRs behind a large backlog |
| No model call if a message has an address word, a number or more than 6 words | Addresses must not reach a third party | Those messages rely on rules alone; detection is not complete |

More: [safety](docs/safety.md), [evaluation and cost](docs/eval-report.md), [discovery](docs/discovery.md).

## Test logins

Live app: https://dellivery-ndr-rescue-rxge.onrender.com (free hosting, so the first load can be slow)

- **Customer chat:** no login. Press "Try the demo" on the home page.
- **Ops console:** `/console`, with the public demo token `demo02` (also shown on the home page). Test data only.

## Feature status

| Item | Status | Note |
|---|---|---|
| M1 Discovery note | Done | [docs/discovery.md](docs/discovery.md) |
| M2 TMS integration | Done | Retries, rate limit, pagination, idempotent writes |
| M3 Conversation agent | Done, with limits | Hindi conversation and the 30-minute reminder tested against a fake TMS only. An address update does not then ask for a delivery slot |
| M4 Write-back and timeline | Done | A lost response is tested against a fake TMS only |
| M5 Ops console | Done | Filters, takeover, metrics |
| M6 Safety | Done, with limits | Address detection is partial, see [safety](docs/safety.md) |
| G1 Eval and cost | Done | 300/300 on samples the rules were tuned on, not real-world accuracy |
| G2 Brand config | Done | `brands.yaml` |
| Bonus: Hindi and Tamil script | Done | |
| Bonus: pincode serviceability check | Done | |
| Bonus: voice call | Not built | |
| Real WhatsApp | Not built | Web chat stands in for it |

## Run locally

```bash
pip install -r requirements.txt
cp .env.example .env   # Windows: copy .env.example .env
uvicorn app.server:app --host 0.0.0.0 --port 8000
```

Set `EVAL_HOOKS=1` in `.env` or the shell to enable the evaluation endpoints:
- `POST /api/eval/conversations` — `{"awb", "tms_api_key"}`
- `POST /api/eval/conversations/{id}/messages` — `{"text"}`

## Deploy on Render

1. Push this repo to GitHub.
2. In Render, choose **New → Blueprint** and select this repository (`render.yaml` is picked up automatically).
3. Supply the secret env vars (`sync: false`):
   - `TMS_API_KEY` — your TMS sandbox key (optional when only eval hooks are used)
   - `GEMINI_API_KEY` — Gemini API key for classification fallback
   - `CONSOLE_TOKEN` — bearer / `X-Console-Token` secret protecting `/api/console/*`
4. Verify `GET /health` returns `{"status":"ok"}`.

> **Note:** On Render's free plan, the local SQLite database file (`ndr_rescue.db`) lives on ephemeral disk and **resets on restart or redeploy**.

## Model pricing (INR)

`render.yaml` configures `PRICE_PER_1K_INPUT=0.0278` and `PRICE_PER_1K_OUTPUT=0.2319` for `gemini-3.5-flash-lite`:
- Source: Google AI Studio / Gemini API standard paid-tier pricing (`ai.google.dev`), checked **2026-12-24**:
  - Input: `$0.30` per 1M tokens (`$0.0003` per 1K tokens)
  - Output (including thinking tokens): `$2.50` per 1M tokens (`$0.0025` per 1K tokens)
- Conversion: USD/INR ≈ **92.75** (late December 2026) → `0.0278` INR / 1K input tokens, `0.2319` INR / 1K output tokens.

## Environment variables

| Variable | Default | Description |
|---|---|---|
| `TMS_BASE_URL` | `https://d2fx6o52qv8n2b.cloudfront.net` | TMS sandbox base URL |
| `TMS_API_KEY` | *(unset)* | Default TMS key for polling |
| `GEMINI_API_KEY` | *(unset)* | Gemini key (falls back to rules-only if unset) |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Configurable Gemini Flash model |
| `EVAL_HOOKS` | `0` | Set to `1` to enable `/api/eval/*` |
| `POLL_ENABLED` | `0` (`"1"` in `render.yaml`) | Set to `1` to enable background paged NDR polling |
| `POLL_MAX_NEW` | `3` (`"2"` in `render.yaml`) | Max new conversations started per poll cycle (max 2 list pages per cycle; resumes from saved page cursor and wraps after last page — new NDRs behind a large backlog can take several cycles to be reached) |
| `CONSOLE_TOKEN` | *(unset)* | Protects `/api/console/*` when set (never shown on `/`) |
| `DEMO_MODE` | `0` | Set to `1` (with `DEMO_CONSOLE_TOKEN` and `TMS_API_KEY`) to enable the "Try the demo" button on `/` (`POST /api/demo/start`, limited to 5 per 10 minutes) |
| `DEMO_CONSOLE_TOKEN` | *(unset)* | Public reviewer token accepted by `/api/console/*` and displayed on `/` only when `DEMO_MODE=1` |
| `DB_PATH` | `ndr_rescue.db` | SQLite database file path |
| `REMINDER_AFTER_MINUTES` | `30` | Minutes before sending one reminder |
| `HANDOFF_AFTER_MINUTES` | `120` | Minutes before handing off to ops |
| `PRICE_PER_1K_INPUT` | `0.0` | Cost per 1K input tokens for metrics |
| `PRICE_PER_1K_OUTPUT` | `0.0` | Cost per 1K output tokens for metrics |

## Tests

```bash
python -m pytest
```

## How AI was used

- **Google Antigravity** wrote the application code.
- **Claude** helped plan, probed the API's behaviour with me, drafted the discovery note, spec and documents, wrote most of the tests and reviewed the code commits.
- **I** ran the sandbox and live checks, deployed, and moved work between the two.

### Log (from the commit history)

| Date | Work | Checked by |
|---|---|---|
| 22 Dec | Docs, acceptance tests, TMS client, safe writes, parsers | Tests |
| 23 Dec | Parser fixes, conversation engine | Added tests for unseen phrasings |
| 24 Dec | Web app, console, operator rules, brand config, poller, address safety | Tests and live sandbox checks |
| 25 Dec | Demo home page, stricter model gate | Tests, live demo booking, 30-message address check |
| 26 Dec | Architecture and submission docs | Read against the repo |

Code changes were accepted after the tests passed on a separate checkout.
