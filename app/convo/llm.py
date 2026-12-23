"""Real Gemini Flash client matching the injected llm(prompt) -> dict contract."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import httpx

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
GEMINI_TIMEOUT_SECONDS = 8.0


def _load_dotenv_key(name: str) -> str | None:
    env_path = Path(__file__).resolve().parent.parent.parent / ".env"
    if not env_path.exists():
        return None
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        if k.strip() == name:
            return v.strip().strip('"').strip("'")
    return None


class GeminiLlm:
    """Synchronous Gemini generateContent client returning strict JSON text + token counts."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        timeout: float = GEMINI_TIMEOUT_SECONDS,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._api_key = api_key or _load_dotenv_key("GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY")
        if not self._api_key:
            raise RuntimeError("GEMINI_API_KEY is not set")
        self.model = model or os.environ.get("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL
        self.timeout = timeout
        self._http = httpx.Client(timeout=timeout, transport=transport)

    def __call__(self, prompt: str) -> dict[str, Any]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "temperature": 0.0,
            },
        }
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self._api_key,
        }
        resp = self._http.post(url, json=payload, headers=headers)
        resp.raise_for_status()
        data = resp.json()
        text = ""
        candidates = data.get("candidates") or []
        if candidates:
            parts = ((candidates[0].get("content") or {}).get("parts")) or []
            text_parts = [str(p.get("text") or "") for p in parts if not p.get("thought") and p.get("text")]
            if text_parts:
                text = text_parts[-1].strip()
        # Strip optional markdown code fences so callers always get raw JSON text.
        if text.startswith("```"):
            lines = text.splitlines()
            if len(lines) >= 2 and lines[-1].strip().startswith("```"):
                text = "\n".join(lines[1:-1]).strip()
        usage = data.get("usageMetadata") or {}
        return {
            "text": text,
            "input_tokens": int(usage.get("promptTokenCount") or 0),
            "output_tokens": int(usage.get("candidatesTokenCount") or 0),
        }
