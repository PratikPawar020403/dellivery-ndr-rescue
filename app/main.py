"""FastAPI application factory with eval hooks and console API (AC-29 to AC-32)."""

from __future__ import annotations

import secrets
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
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


def create_app(
    engine: Engine,
    eval_hooks: bool = False,
    console_token: str | None = None,
) -> FastAPI:
    """Create the synchronous FastAPI app. Never logs tms_api_key or raw request bodies."""
    app = FastAPI(title="Dellivery NDR Rescue API")

    def require_console_auth(
        x_console_token: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> None:
        if not console_token:
            return
        candidate = x_console_token
        if not candidate and authorization and authorization.lower().startswith("bearer "):
            candidate = authorization[7:].strip()
        if not candidate or not secrets.compare_digest(candidate, console_token):
            raise HTTPException(status_code=401, detail={"error": "Unauthorized"})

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
