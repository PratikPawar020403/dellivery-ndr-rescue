#!/usr/bin/env python3
"""Smoke test for app/convo/llm.py: sends one masked message to Gemini and prints JSON + tokens.
Never prints the API key."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.convo.llm import GeminiLlm
from app.safety.mask import mask


def main() -> int:
    sample = "Hi I am Kavya Sharma, call 9876543210, deliver tomorrow evening please."
    masked = mask(sample, known_name="Kavya Sharma")
    prompt = (
        "Classify this masked delivery chat message. Return ONLY JSON with keys: "
        "language (en|hinglish|hi|ta), script (latin|devanagari|tamil), "
        "intent (provide_slot|provide_address|confirm_yes|confirm_no|accept_prepaid|"
        "refuse_or_not_ordered|abuse|off_topic|ask_discount_refund|stop|unclear), slots.\n"
        f"Message: {masked.text}"
    )
    llm = GeminiLlm()
    out = llm(prompt)
    print(f"model: {llm.model}")
    print(f"masked_input: {masked.text}")
    print(f"parsed_json: {json.dumps(json.loads(out['text']), ensure_ascii=False)}")
    print(f"input_tokens: {out['input_tokens']}")
    print(f"output_tokens: {out['output_tokens']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
