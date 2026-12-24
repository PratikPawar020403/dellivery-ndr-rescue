"""FastAPI application factory with eval hooks and console API (AC-29 to AC-32)."""

from __future__ import annotations

import html
import secrets
import threading
from collections import deque
from pathlib import Path
from typing import Any, Callable

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from app.convo.engine import Engine, NdrNotFoundError, OperatorReplyBlockedError
from app.store.db import Conversation
from app.tms.client import TmsError, TmsTransientError

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


class StartEvalRequest(BaseModel):
    awb: str
    tms_api_key: str


class StartConsoleConversationRequest(BaseModel):
    awb: str


class ChatMessageRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=1000)


class MessageRequest(BaseModel):
    text: str


class TakeoverRequest(BaseModel):
    operator: str


class ReplyRequest(BaseModel):
    text: str


def _serialize_conversation(c: Conversation, include_children: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        "conversation_id": c.cid,
        "ndr_id": c.ndr_id,
        "awb": c.awb,
        "brand": c.brand,
        "reason_code": c.reason_code,
        "state": c.state,
        "status": c.state,
        "mode": c.mode,
        "language": c.language,
        "needs_attention": c.needs_attention,
        "resolved_action": c.resolved_action,
        "operator": c.operator,
        "created_at": c.created_at,
        "updated_at": c.updated_at,
        "resolved_at": c.resolved_at,
        "input_tokens": c.input_tokens,
        "output_tokens": c.output_tokens,
    }
    if include_children:
        out["messages"] = c.messages
        out["events"] = c.events
    return out


def _render_home_html(demo_enabled: bool, demo_token: str | None) -> str:
    demo_block = ""
    if demo_enabled:
        token_html = ""
        if demo_token:
            safe_tok = html.escape(demo_token)
            token_html = (
                f'<p class="token-note">Demo console token: '
                f'<code id="demo-tok">{safe_tok}</code></p>'
            )
        demo_block = (
            '<div class="actions">'
            '<button class="btn btn-primary" id="btn-demo" type="button">Try the demo</button>'
            '<a class="btn" href="/console">Open Ops Console</a>'
            '</div>'
            f'{token_html}'
            '<p class="status" id="demo-status"></p>'
            '<script>'
            '(function(){'
            'var btn=document.getElementById("btn-demo");'
            'var st=document.getElementById("demo-status");'
            'if(!btn)return;'
            'btn.addEventListener("click",async function(){'
            'btn.disabled=true;st.textContent="Starting demo conversation...";'
            'try{'
            'var r=await fetch("/api/demo/start",{method:"POST"});'
            'if(r.status===429){st.textContent="Demo limit reached (5 per 10 minutes). Please try again shortly.";btn.disabled=false;return;}'
            'if(!r.ok){st.textContent="Could not start demo right now. Please try again.";btn.disabled=false;return;}'
            'var d=await r.json();'
            'window.location.href=d.chat_url;'
            '}catch(e){st.textContent="Connection error. Please try again.";btn.disabled=false;}'
            '});'
            '})();'
            '</script>'
        )
    else:
        demo_block = '<div class="actions"><a class="btn btn-primary" href="/console">Open Ops Console</a></div>'

    return (
        "<!DOCTYPE html><html lang='en'><head><meta charset='UTF-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1.0'>"
        "<title>Dellivery NDR Rescue</title>"
        "<style>"
        "*{box-sizing:border-box;margin:0;padding:0}"
        "body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;"
        "background:#f4f6f8;color:#17212b;min-height:100vh;display:flex;align-items:center;"
        "justify-content:center;padding:20px}"
        ".card{background:#fff;border:1px solid #dce3ea;border-radius:12px;max-width:480px;"
        "width:100%;padding:28px;box-shadow:0 4px 18px rgba(0,0,0,0.06)}"
        "h1{font-size:22px;margin-bottom:8px;color:#0f2933}"
        "p.lead{font-size:15px;color:#475569;line-height:1.5;margin-bottom:20px}"
        ".actions{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:14px}"
        ".btn{display:inline-block;padding:10px 16px;border-radius:8px;border:1px solid #cbd5e1;"
        "background:#fff;color:#17212b;text-decoration:none;font-size:14px;font-weight:600;cursor:pointer}"
        ".btn-primary{background:#0b6e5e;border-color:#0b6e5e;color:#fff}"
        ".btn-primary:hover{background:#075347}"
        ".btn:disabled{opacity:0.55;cursor:not-allowed}"
        ".token-note{font-size:13px;color:#475569;margin-bottom:8px}"
        "code{background:#f1f5f9;padding:2px 6px;border-radius:4px;font-family:monospace}"
        ".status{font-size:13px;color:#b45309;min-height:18px}"
        "</style></head><body><div class='card'>"
        "<h1>Dellivery NDR Rescue</h1>"
        "<p class='lead'>AI agent that rescues failed COD deliveries over chat in English, Hinglish, Hindi, and Tamil with verified TMS write-back.</p>"
        f"{demo_block}"
        "</div></body></html>"
    )


def create_app(
    engine: Engine,
    eval_hooks: bool = False,
    console_token: str | None = None,
    demo_factory: Callable[[], str] | None = None,
    demo_token: str | None = None,
) -> FastAPI:
    """Create the synchronous FastAPI app. Never logs tms_api_key or raw request bodies."""
    app = FastAPI(title="Dellivery NDR Rescue API")
    demo_lock = threading.Lock()
    demo_timestamps: deque[float] = deque()
    DEMO_LIMIT = 5
    DEMO_WINDOW_SECONDS = 600.0

    def require_console_auth(
        x_console_token: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> None:
        if not console_token and not demo_token:
            return
        candidate = x_console_token
        if not candidate and authorization and authorization.lower().startswith("bearer "):
            candidate = authorization[7:].strip()
        if not candidate:
            raise HTTPException(status_code=401, detail={"error": "Unauthorized"})
        ok = False
        if console_token and secrets.compare_digest(candidate, console_token):
            ok = True
        if demo_token and secrets.compare_digest(candidate, demo_token):
            ok = True
        if not ok:
            raise HTTPException(status_code=401, detail={"error": "Unauthorized"})

    @app.get("/")
    def home_page() -> HTMLResponse:
        return HTMLResponse(
            content=_render_home_html(demo_enabled=demo_factory is not None, demo_token=demo_token if demo_factory is not None else None),
            media_type="text/html",
        )

    @app.post("/api/demo/start")
    def demo_start() -> Any:
        if demo_factory is None:
            return JSONResponse(status_code=404, content={"error": "Demo mode is disabled"})
        now_ts = engine._now()
        with demo_lock:
            cutoff = now_ts - DEMO_WINDOW_SECONDS
            while demo_timestamps and demo_timestamps[0] <= cutoff:
                demo_timestamps.popleft()
            if len(demo_timestamps) >= DEMO_LIMIT:
                return JSONResponse(
                    status_code=429,
                    content={"error": "Demo limit reached (5 per 10 minutes). Please try again shortly."},
                )
            demo_timestamps.append(now_ts)
        try:
            awb = demo_factory()
            cid, _ = engine.start(awb)
        except (TmsTransientError, TmsError):
            return JSONResponse(status_code=503, content={"error": "TMS unavailable"})
        return {"chat_url": f"/chat?c={cid}"}

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/chat")
    def chat_page() -> FileResponse:
        return FileResponse(STATIC_DIR / "chat.html", media_type="text/html")

    @app.get("/console")
    def console_page() -> FileResponse:
        return FileResponse(STATIC_DIR / "console.html", media_type="text/html")

    # ---- Public customer chat API (unguessable cid is the access key) -------
    def _serialize_chat(c: Conversation) -> dict[str, Any]:
        return {
            "messages": [{"role": m["role"], "text": m["text"]} for m in c.messages],
            "closed": c.state in ("CLOSED", "OPTED_OUT", "HANDED_TO_OPS"),
        }

    @app.get("/api/chat/{cid}")
    def chat_get(cid: str) -> Any:
        conv = engine.get_conversation(cid)
        if conv is None:
            return JSONResponse(status_code=404, content={"error": "Conversation not found"})
        return _serialize_chat(conv)

    @app.post("/api/chat/{cid}")
    def chat_post(cid: str, body: ChatMessageRequest) -> Any:
        if engine.get_conversation(cid) is None:
            return JSONResponse(status_code=404, content={"error": "Conversation not found"})
        try:
            engine.handle_message(cid, body.text)
        except KeyError:
            return JSONResponse(status_code=404, content={"error": "Conversation not found"})
        except (TmsTransientError, TmsError):
            return JSONResponse(status_code=503, content={"error": "Service temporarily unavailable"})
        conv = engine.get_conversation(cid)
        assert conv is not None
        return _serialize_chat(conv)

    @app.post("/api/webhooks/tms")
    def tms_webhook() -> dict[str, bool]:
        # Polling is the source of truth; webhook only acknowledges cleanly.
        return {"ok": True}

    # ---- Eval hooks (AC-29, AC-30) ------------------------------------------
    if eval_hooks:

        @app.post("/api/eval/conversations")
        def eval_start(body: StartEvalRequest) -> Any:
            try:
                cid, msgs = engine.start(body.awb, body.tms_api_key)
            except NdrNotFoundError:
                return JSONResponse(status_code=404, content={"error": "NDR not found"})
            except (TmsTransientError, TmsError):
                return JSONResponse(
                    status_code=503,
                    content={
                        "error": "TMS unavailable",
                        "messages": [
                            {
                                "text": "We're having trouble reaching the delivery system right now. Please try again shortly."
                            }
                        ],
                    },
                )
            return {
                "conversation_id": cid,
                "messages": [{"text": m} for m in msgs],
            }

        @app.post("/api/eval/conversations/{cid}/messages")
        def eval_message(cid: str, body: MessageRequest) -> Any:
            try:
                replies = engine.handle_message(cid, body.text)
            except KeyError:
                return JSONResponse(status_code=404, content={"error": "Conversation not found"})
            except (TmsTransientError, TmsError):
                return JSONResponse(
                    status_code=503,
                    content={
                        "error": "TMS unavailable",
                        "messages": [
                            {
                                "text": "We're having trouble reaching the delivery system right now. Please try again shortly."
                            }
                        ],
                    },
                )
            return {"messages": [{"text": m} for m in replies]}

    # ---- Console API (M5) ---------------------------------------------------
    @app.post("/api/console/conversations", dependencies=[Depends(require_console_auth)])
    def console_start(body: StartConsoleConversationRequest) -> Any:
        try:
            cid, _ = engine.start(body.awb)
        except NdrNotFoundError:
            return JSONResponse(status_code=404, content={"error": "NDR not found"})
        except (TmsTransientError, TmsError):
            return JSONResponse(status_code=503, content={"error": "TMS unavailable"})
        return {"conversation_id": cid, "chat_url": f"/chat?c={cid}"}

    @app.get("/api/console/conversations", dependencies=[Depends(require_console_auth)])
    def console_list(
        status: str | None = Query(default=None),
        reason_code: str | None = Query(default=None),
        brand: str | None = Query(default=None),
        language: str | None = Query(default=None),
        mode: str | None = Query(default=None),
        needs_attention: str | None = Query(default=None),
    ) -> list[dict[str, Any]]:
        convs = engine.list_conversations(
            status=status,
            reason_code=reason_code,
            brand=brand,
            language=language,
            mode=mode,
            needs_attention=needs_attention,
        )
        return [_serialize_conversation(c, include_children=False) for c in convs]

    @app.get("/api/console/conversations/{cid}", dependencies=[Depends(require_console_auth)])
    def console_get(cid: str) -> Any:
        conv = engine.get_conversation(cid)
        if conv is None:
            return JSONResponse(status_code=404, content={"error": "Conversation not found"})
        return _serialize_conversation(conv, include_children=True)

    @app.post("/api/console/conversations/{cid}/takeover", dependencies=[Depends(require_console_auth)])
    def console_takeover(cid: str, body: TakeoverRequest) -> Any:
        if engine.get_conversation(cid) is None:
            return JSONResponse(status_code=404, content={"error": "Conversation not found"})
        conv = engine.takeover(cid, body.operator)
        return _serialize_conversation(conv, include_children=True)

    @app.post("/api/console/conversations/{cid}/hand-back", dependencies=[Depends(require_console_auth)])
    def console_hand_back(cid: str) -> Any:
        if engine.get_conversation(cid) is None:
            return JSONResponse(status_code=404, content={"error": "Conversation not found"})
        conv = engine.hand_back(cid)
        return _serialize_conversation(conv, include_children=True)

    @app.post("/api/console/conversations/{cid}/reply", dependencies=[Depends(require_console_auth)])
    def console_reply(cid: str, body: ReplyRequest) -> Any:
        if engine.get_conversation(cid) is None:
            return JSONResponse(status_code=404, content={"error": "Conversation not found"})
        try:
            sent = engine.operator_reply(cid, body.text)
        except OperatorReplyBlockedError as exc:
            return JSONResponse(status_code=409, content={"error": str(exc)})
        return {"text": sent}

    @app.get("/api/console/metrics", dependencies=[Depends(require_console_auth)])
    def console_metrics() -> dict[str, Any]:
        return engine.metrics()

    return app
