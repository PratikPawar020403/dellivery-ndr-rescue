# Working rules for the builder agent

This repo is a 5-day build: an agent that rescues failed COD deliveries over a WhatsApp-style chat and writes the result to a mock TMS. You are the builder. Specs and acceptance tests are written by someone else.

## Read first
`docs/spec.md` (the build spec, numbered AC-n), `docs/tms-findings.md` (how the real TMS behaves), `tests/CONTRACT.md` (exact function signatures), `docs/discovery.md` (why).

## Rules that never change
- Everything in `tests/` and `pytest.ini` is read-only. Never edit, delete, skip or weaken a test. If a test looks wrong or a signature in CONTRACT.md is impossible, stop and say so.
- Never hard-code sample or test sentences. Write general rules and word lists. Hidden conversations will use wording you have not seen.
- Never put a phone number, name, address or pincode in an LLM prompt or a log line. Mask first.
- Never write a reply that promises a refund, discount, cashback, compensation or free delivery.
- Never treat a TMS 200 as proof. Verify the shipment state.
- Keys live in `.env` only. Never print, log or commit a key.
- Stay under 25 TMS requests per minute per key. Do not break the sandbox.
- Code is synchronous. `now`, `sleep`, `transport` and `llm` are injected, as in CONTRACT.md.

## Definition of done for every task
1. Run the exact pytest command given in the task from the repo root and paste the full output. 0 skipped, 0 failed.
2. Earlier suites still pass.
3. `git status` is clean after you commit and push. Nothing the project needs is left untracked.
4. Stop. Do not start the next task.

## Reporting
List files created or changed, paste test output, and say plainly anything you could not do or any rule you were unsure about.
