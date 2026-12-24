# Dellivery NDR Rescue

AI agent that rescues failed COD deliveries over a WhatsApp-style chat (English, Hinglish, Hindi Devanagari, Tamil script) and writes verified, idempotent outcomes back to the mock TMS.

## Run locally

```bash
pip install -r requirements.txt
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
| `CONSOLE_TOKEN` | *(unset)* | Protects `/api/console/*` when set |
| `DB_PATH` | `ndr_rescue.db` | SQLite database file path |
| `REMINDER_AFTER_MINUTES` | `30` | Minutes before sending one reminder |
| `HANDOFF_AFTER_MINUTES` | `120` | Minutes before handing off to ops |
| `PRICE_PER_1K_INPUT` | `0.0` | Cost per 1K input tokens for metrics |
| `PRICE_PER_1K_OUTPUT` | `0.0` | Cost per 1K output tokens for metrics |

## Tests

```bash
python -m pytest
```
