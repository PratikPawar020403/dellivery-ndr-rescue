#!/usr/bin/env python3
"""G1 Evaluation Harness: replays pack/sample_conversations.jsonl against Engine + FakeTms.

Reuses tests/samplelib.py and prints:
  - per-action accuracy and overall accuracy
  - every miss
  - model calls, fallback count, input/output tokens, and INR cost per rescued shipment

Usage:
  python scripts/eval_conversations.py
  python scripts/eval_conversations.py --real-model
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from samplelib import check_conversation, load, summarize  # noqa: E402

# From render.yaml / ai.google.dev (gemini-3.5-flash-lite, INR per 1K tokens)
PRICE_PER_1K_INPUT_INR = 0.0278
PRICE_PER_1K_OUTPUT_INR = 0.2319


class CountingLlm:
    """Wraps an LLM callable, recording calls, fallbacks (exceptions), and token counts."""

    def __init__(self, inner: Any, pace_seconds: float = 0.0) -> None:
        self._inner = inner
        self._pace = pace_seconds
        self._last_ts = 0.0
        self.calls = 0
        self.fallbacks = 0
        self.input_tokens = 0
        self.output_tokens = 0

    def __call__(self, prompt: str) -> dict[str, Any]:
        if self._pace > 0 and self._last_ts > 0:
            elapsed = time.monotonic() - self._last_ts
            if elapsed < self._pace:
                time.sleep(self._pace - elapsed)
        self._last_ts = time.monotonic()
        self.calls += 1
        try:
            res = self._inner(prompt)
            self.input_tokens += int(res.get("input_tokens") or 0)
            self.output_tokens += int(res.get("output_tokens") or 0)
            return res
        except Exception:
            self.fallbacks += 1
            raise


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate NDR Rescue on the 300 sample conversations")
    parser.add_argument("--real-model", action="store_true", help="Use GeminiLlm with GEMINI_API_KEY from .env")
    parser.add_argument("--always-llm", action="store_true", help="Pass rules_first=False so LLM is called on non-STOP turns")
    parser.add_argument("--pace", type=float, default=4.5, help="Seconds between real model calls (free-tier pacing)")
    parser.add_argument("--limit", type=int, default=0, help="Optional limit on number of sample conversations (0 = all)")
    args = parser.parse_args()

    convos = load()
    if args.limit > 0:
        convos = convos[: args.limit]

    llm = None
    model_label = "rules-only (no LLM)"
    if args.real_model:
        from app.convo.llm import GeminiLlm

        real = GeminiLlm()  # reads GEMINI_API_KEY from .env; never printed
        llm = CountingLlm(real, pace_seconds=args.pace)
        model_label = f"real-model ({real.model})"

    rules_first = not args.always_llm
    results = []
    rescued = 0
    for c in convos:
        try:
            ok, why = check_conversation(c, llm=llm, rules_first=rules_first)
        except Exception as exc:
            ok, why = False, f"exception {type(exc).__name__}: {exc}"
        if ok and c["gold"]["action"] in ("reattempt", "address_update", "prepaid"):
            rescued += 1
        results.append((c, ok, why))

    table, misses = summarize(results)
    total = len(results)
    passed = sum(1 for _, ok, _ in results if ok)
    acc = (passed / total * 100.0) if total else 0.0

    calls = llm.calls if llm else 0
    fallbacks = llm.fallbacks if llm else 0
    in_tok = llm.input_tokens if llm else 0
    out_tok = llm.output_tokens if llm else 0
    total_cost_inr = (in_tok / 1000.0) * PRICE_PER_1K_INPUT_INR + (out_tok / 1000.0) * PRICE_PER_1K_OUTPUT_INR
    cost_per_rescued = (total_cost_inr / rescued) if rescued > 0 else 0.0

    print(f"Mode: {model_label} | rules_first={rules_first}")
    print(f"Overall: {passed}/{total} ({acc:.1f}%)")
    print("\nAccuracy per action:")
    print(table)
    print(f"\nMisses ({len(misses)}):")
    for m in misses:
        print(f"  - {m}")
    print("\nCost & Model Usage:")
    print(f"  model_calls: {calls}")
    print(f"  fallbacks: {fallbacks}")
    print(f"  input_tokens: {in_tok}")
    print(f"  output_tokens: {out_tok}")
    print(f"  total_cost_inr: ₹{total_cost_inr:.4f}")
    print(f"  rescued_shipments: {rescued}")
    print(f"  cost_per_rescued_inr: ₹{cost_per_rescued:.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
