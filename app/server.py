"""Production entrypoint for uvicorn (`uvicorn app.server:app`).
Builds Engine from env vars / .env and runs background reminders (and optional poller)."""

from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path
from typing import Any

import yaml

from app.convo.engine import Engine
from app.convo.llm import GeminiLlm
from app.convo.nlu import Nlu
from app.main import create_app
from app.poller import poll_once
from app.store.db import Database
from app.tms.client import TmsClient

logger = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv() -> dict[str, str]:
    env: dict[str, str] = {}
    env_path = ROOT / ".env"
    if not env_path.exists():
        return env
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def _cfg(name: str, dotenv: dict[str, str], default: str = "") -> str:
    return os.environ.get(name) or dotenv.get(name) or default


def _load_brands() -> dict[str, dict[str, Any]]:
    path = ROOT / "brands.yaml"
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def build_app():
    dotenv = _load_dotenv()
    db_path = _cfg("DB_PATH", dotenv, "ndr_rescue.db")
    tms_base_url = _cfg("TMS_BASE_URL", dotenv, "https://d2fx6o52qv8n2b.cloudfront.net")
    default_tms_key = _cfg("TMS_API_KEY", dotenv) or None
    eval_hooks = _cfg("EVAL_HOOKS", dotenv, "0") == "1"
    poll_enabled = _cfg("POLL_ENABLED", dotenv, "0") == "1"
    poll_max_new = int(_cfg("POLL_MAX_NEW", dotenv, "3"))
    poll_interval = float(_cfg("POLL_INTERVAL_SECONDS", dotenv, "60"))
    tick_interval = float(_cfg("TICK_INTERVAL_SECONDS", dotenv, "60"))
    console_token = _cfg("CONSOLE_TOKEN", dotenv) or None
    demo_mode = _cfg("DEMO_MODE", dotenv, "0") == "1"
    demo_token = _cfg("DEMO_CONSOLE_TOKEN", dotenv) or None
    price_in = float(_cfg("PRICE_PER_1K_INPUT", dotenv, "0.0"))
    price_out = float(_cfg("PRICE_PER_1K_OUTPUT", dotenv, "0.0"))

    # Use real Gemini Flash Lite if a key is available; fall back cleanly to rules-only.
    llm = None
    gemini_key = dotenv.get("GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY")
    if gemini_key:
        try:
            llm = GeminiLlm(api_key=gemini_key, model=_cfg("GEMINI_MODEL", dotenv) or None)
        except Exception as exc:
            logger.warning("GeminiLlm init failed, using rules-only NLU: %s", type(exc).__name__)

    db = Database(db_path)

    def tms_factory(api_key: str) -> TmsClient:
        return TmsClient(tms_base_url, api_key, sleep=time.sleep, now=time.time)

    engine = Engine(
        db=db,
        tms_factory=tms_factory,
        nlu=Nlu(llm=llm, rules_first=True),
        now=time.time,
        sleep=time.sleep,
        brands=_load_brands(),
        default_tms_key=default_tms_key,
        price_per_1k_input=price_in,
        price_per_1k_output=price_out,
    )

    def _background_loop() -> None:
        last_poll = 0.0
        while True:
            time.sleep(max(1.0, tick_interval))
            try:
                engine.tick()
            except Exception as exc:
                logger.warning("Background tick error: %s", type(exc).__name__)
            if poll_enabled and default_tms_key and (time.time() - last_poll) >= poll_interval:
                last_poll = time.time()
                try:
                    poll_client = engine._get_or_create_client(default_tms_key)
                    poll_once(engine, poll_client, max_new=poll_max_new)
                except Exception as exc:
                    logger.warning("Background poll error: %s", type(exc).__name__)

    thread = threading.Thread(target=_background_loop, name="ndr-background", daemon=True)
    thread.start()

    demo_factory = None
    active_demo_token = None
    if demo_mode and demo_token and default_tms_key:
        active_demo_token = demo_token

        def _demo_factory() -> str:
            client = engine._get_or_create_client(default_tms_key)
            ndr = client.create_sandbox_ndr(reason_code="CUSTOMER_NOT_REACHABLE", language="en")
            return str(ndr["awb"])

        demo_factory = _demo_factory

    return create_app(
        engine,
        eval_hooks=eval_hooks,
        console_token=console_token,
        demo_factory=demo_factory,
        demo_token=active_demo_token,
    )


app = build_app()
