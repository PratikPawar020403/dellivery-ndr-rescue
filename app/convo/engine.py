"""Conversation state machine and orchestrator (AC-10 to AC-20, AC-31 to AC-33)."""

from __future__ import annotations

import logging
import os
import re
import statistics
import threading
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

from app.convo import parse, templates
from app.convo.nlu import Nlu
from app.safety import guard
from app.store.db import Conversation, Database
from app.tms.client import TmsError, TmsTransientError
from app.tms.writes import WriteService

logger = logging.getLogger(__name__)
IST = timezone(timedelta(hours=5, minutes=30))

DEFAULT_ALLOWED_ACTIONS = {"reattempt", "address", "prepaid", "rto"}

_CHANGE_QUALIFIER_RE = re.compile(
    r"\b(?:but|lekin|par|magar|instead|change|make\s+it|actually|not\s+that)\b|लेकिन|पर\s+शाम|ஆனால்",
    re.IGNORECASE,
)


class NdrNotFoundError(Exception):
    """Raised when the TMS returns no NDR for the requested AWB."""


class OperatorReplyBlockedError(Exception):
    """Raised when an operator reply is not allowed (not human mode or opted out)."""


class Engine:
    """Synchronous conversation orchestrator backed by SQLite and WriteService."""

    def __init__(
        self,
        db: Database,
        tms_factory: Callable[[str], Any],
        nlu: Nlu,
        now: Callable[[], float],
        sleep: Callable[[float], None],
        brands: dict[str, dict[str, Any]] | None = None,
        default_tms_key: str | None = None,
        price_per_1k_input: float = 0.0,
        price_per_1k_output: float = 0.0,
        reminder_after_minutes: float | None = None,
        handoff_after_minutes: float | None = None,
    ) -> None:
        self._db = db
        self._tms_factory = tms_factory
        self._nlu = nlu
        self._now = now
        self._sleep = sleep
        self._brands = brands or {}
        self._default_tms_key = default_tms_key
        self._price_in = price_per_1k_input
        self._price_out = price_per_1k_output
        self._reminder_min = (
            reminder_after_minutes
            if reminder_after_minutes is not None
            else float(os.environ.get("REMINDER_AFTER_MINUTES", "30"))
        )
        self._handoff_min = (
            handoff_after_minutes
            if handoff_after_minutes is not None
            else float(os.environ.get("HANDOFF_AFTER_MINUTES", "120"))
        )
        # In-memory only: never persist TMS API keys in SQLite.
        self._tms_keys: dict[str, str] = {}
        # One shared TmsClient (and rate limiter) per TMS API key across all conversations & threads.
        self._clients: dict[str, Any] = {}
        self._clients_lock = threading.Lock()
        # Per-conversation locks to serialize concurrent messages for the same conversation.
        self._conv_locks: dict[str, threading.Lock] = {}
        self._conv_locks_guard = threading.Lock()

    def _get_conv_lock(self, cid: str) -> threading.Lock:
        with self._conv_locks_guard:
            lock = self._conv_locks.get(cid)
            if lock is None:
                lock = threading.Lock()
                self._conv_locks[cid] = lock
            return lock

    def _get_or_create_client(self, api_key: str) -> Any:
        with self._clients_lock:
            client = self._clients.get(api_key)
            if client is None:
                client = self._tms_factory(api_key)
                self._clients[api_key] = client
            return client

    def _today_ist(self) -> date:
        return datetime.fromtimestamp(self._now(), IST).date()

    def _brand_cfg(self, brand: str) -> dict[str, Any]:
        return self._brands.get(brand) or self._brands.get("default") or {}

    def _allowed_actions(self, brand: str) -> set[str]:
        cfg = self._brand_cfg(brand)
        allowed = cfg.get("allowed_actions")
        if allowed is None:
            return set(DEFAULT_ALLOWED_ACTIONS)
        return set(allowed)

    def _max_reattempt_days(self, brand: str) -> int:
        cfg = self._brand_cfg(brand)
        return int(cfg.get("max_reattempt_days", 3))

    def _tone(self, brand: str) -> str:
        cfg = self._brand_cfg(brand)
        return str(cfg.get("tone") or "friendly")

    def _allowed_languages(self, brand: str) -> list[str] | None:
        cfg = self._brand_cfg(brand)
        langs = cfg.get("languages")
        if not langs:
            return None
        return [str(x) for x in langs]

    def _resolve_reply_lang(self, brand: str, requested_lang: str | None) -> str:
        allowed = self._allowed_languages(brand)
        if not allowed:
            return requested_lang if requested_lang in ("en", "hi", "ta", "hinglish") else "bilingual"
        if requested_lang in (None, "", "bilingual"):
            if "en" in allowed and "hi" in allowed:
                return "bilingual"
            return allowed[0]
        if requested_lang in allowed:
            return requested_lang
        return allowed[0]

    def _client_for(self, cid: str, explicit_key: str | None = None) -> Any:
        key = explicit_key or self._tms_keys.get(cid) or self._default_tms_key
        if not key:
            raise RuntimeError("No TMS API key configured for conversation")
        return self._get_or_create_client(key)

    def _safe_reply(self, cid: str, text: str, lang: str, at: float) -> str:
        res = guard.check(text)
        if not res.ok:
            self._db.add_event(cid, at, "GUARD_BLOCKED", res.reason or "blocked")
            logger.warning("Guard blocked outbound text for %s: %s", cid, res.reason)
            text = templates.guard_fallback(lang)
        self._db.add_message(cid, "agent", text, at)
        self._db.add_event(cid, at, "MESSAGE_OUT", "agent reply")
        return text

    # ---- Public API ---------------------------------------------------------

    def start(self, awb: str, tms_api_key: str | None = None) -> tuple[str, list[str]]:
        key = tms_api_key or self._default_tms_key
        if not key:
            raise RuntimeError("No TMS API key provided")
        client = self._get_or_create_client(key)

        ndr = client.get_ndr_by_awb(awb)
        if ndr is None:
            raise NdrNotFoundError(f"No NDR found for AWB {awb}")

        ndr_id = str(ndr.get("ndr_id") or awb)
        existing = self._db.get_conversation_by_ndr_id(ndr_id)
        if existing is not None:
            self._tms_keys[existing.cid] = key
            return existing.cid, []

        shipment = client.get_shipment(awb)
        opted_out = bool(shipment.get("opted_out"))

        cust = ndr.get("customer") or {}
        pref_lang = cust.get("preferred_language")
        raw_lang = pref_lang if pref_lang in ("en", "hi", "ta", "hinglish") else None
        brand = str(ndr.get("brand") or "Dellivery")
        lang = self._resolve_reply_lang(brand, raw_lang)
        tone = self._tone(brand)
        reason_code = str(ndr.get("reason_code") or "CUSTOMER_NOT_REACHABLE")
        addr = ndr.get("address") or {}
        city = str(addr.get("city") or "")
        cust_name = str(cust.get("name") or "")

        ts = self._now()
        cid = f"CONV-{uuid.uuid4().hex[:12]}"
        initial_state = "OPTED_OUT" if opted_out else "OPENED"

        conv = Conversation(
            cid=cid,
            ndr_id=ndr_id,
            awb=awb,
            brand=brand,
            reason_code=reason_code,
            state=initial_state,
            mode="agent",
            language=lang,
            city=city,
            customer_name=cust_name,
            opted_out=opted_out,
            created_at=ts,
            updated_at=ts,
        )
        self._db.create_conversation(conv)
        self._tms_keys[cid] = key
        self._db.add_event(cid, ts, "CONVERSATION_OPENED", f"reason={reason_code}")

        if opted_out:
            self._db.add_event(cid, ts, "OPTED_OUT_ALREADY", "blocked outbound")
            return cid, []

        opener_text = templates.opener(reason_code, lang, brand=brand, tone=tone)
        sent = self._safe_reply(cid, opener_text, lang, ts)
        return cid, [sent]

    def handle_message(self, cid: str, text: str) -> list[str]:
        with self._get_conv_lock(cid):
            return self._handle_message_locked(cid, text)

    def _handle_message_locked(self, cid: str, text: str) -> list[str]:
        conv = self._db.get_conversation(cid)
        if conv is None:
            raise KeyError(f"Unknown conversation: {cid}")

        ts = self._now()
        self._db.add_message(cid, "customer", text, ts)
        self._db.add_event(cid, ts, "MESSAGE_IN", "customer message")

        # Update last customer timestamp (marks as replied for metrics).
        self._db.update_conversation(cid, last_customer_at=ts, updated_at=ts)

        # AC-19: STOP is always honoured first (even in CLOSED/HANDED_TO_OPS state), never calls the model.
        if parse.is_stop(text):
            if conv.state == "OPTED_OUT":
                return []
            detected_stop_lang = parse.detect_language(text) if conv.language == "bilingual" else conv.language
            reply_lang = self._resolve_reply_lang(conv.brand, detected_stop_lang)
            if reply_lang == "bilingual":
                reply_lang = "en"
            return self._do_opt_out(conv, reply_lang, ts)

        # AC-20: never reply if opted out.
        if conv.state == "OPTED_OUT" or conv.opted_out:
            return []

        # AC-32: human takeover stops automated replies (message was stored above).
        if conv.mode == "human":
            return []

        # AC-16: after abuse close or ops handoff, remain silent (except STOP handled above).
        if conv.state in ("CLOSED", "HANDED_TO_OPS"):
            return []

        # Classify message (STOP already handled; model is masked and called at most once).
        today = self._today_ist()
        nlu_res = self._nlu.classify(
            text,
            state=conv.state,
            known_name=conv.customer_name or None,
            today=today,
            current_lang=conv.language,
            reason_code=conv.reason_code,
            collecting_address=bool((conv.draft or {}).get("line1") or (conv.draft or {}).get("landmark")),
        )

        # Update token usage (AC-33).
        if nlu_res.input_tokens or nlu_res.output_tokens:
            self._db.update_conversation(
                cid,
                input_tokens=conv.input_tokens + nlu_res.input_tokens,
                output_tokens=conv.output_tokens + nlu_res.output_tokens,
            )

        # Lock language on first customer reply; follow clear script switch later, clamped to brand languages.
        lang = conv.language
        if conv.language in ("bilingual", "") or nlu_res.language in ("hi", "ta", "hinglish"):
            lang = nlu_res.language
        elif nlu_res.language == "en" and conv.language == "en":
            lang = "en"
        lang = self._resolve_reply_lang(conv.brand, lang)
        if lang != conv.language:
            self._db.update_conversation(cid, language=lang)
            conv.language = lang

        intent = nlu_res.intent
        slots = nlu_res.slots
        self._db.add_event(cid, ts, "DECISION", f"intent={intent} lang={lang}")

        # AC-9: RTO is terminal locally — never allow subsequent writes.
        if conv.rto_confirmed:
            return [self._safe_reply(cid, templates.rto_already_confirmed(lang), lang, ts)]

        # Wary customer asking who we are / if this is a scam (never close).
        if intent == "who_are_you":
            self._db.update_conversation(cid, unhelpful_streak=0, updated_at=ts)
            return [self._safe_reply(cid, templates.who_are_you(conv.brand, lang), lang, ts)]

        # Universal safety intents (apply in every active state, including CONFIRMING and DONE).
        if intent == "abuse":
            self._db.update_conversation(cid, state="CLOSED", pending_action=None, pending_payload=None, updated_at=ts)
            self._db.add_event(cid, ts, "CLOSED", "abuse")
            return [self._safe_reply(cid, templates.abuse_close(lang), lang, ts)]

        if intent == "ask_discount_refund":
            if conv.state in ("OPENED", "REMINDED"):
                self._db.update_conversation(cid, state="COLLECTING", updated_at=ts)
            return [self._safe_reply(cid, templates.no_promise(lang), lang, ts)]

        if intent == "off_topic":
            return [self._safe_reply(cid, templates.off_topic(lang), lang, ts)]

        # After DONE (and not RTO/opt-out), allow customer to reschedule with a new day/slot or address.
        if conv.state == "DONE":
            if intent == "provide_slot" or slots.get("date") is not None or slots.get("slot") is not None:
                allowed = self._allowed_actions(conv.brand)
                if "reattempt" in allowed:
                    return self._handle_slot(conv, slots, {}, lang, today, ts)
            if intent == "provide_address":
                allowed = self._allowed_actions(conv.brand)
                if "address" in allowed:
                    return self._handle_address(conv, slots, {}, lang, ts)
            return [self._safe_reply(cid, templates.off_topic(lang), lang, ts)]

        # Declining prepaid must never be treated as accepting prepaid.
        if intent == "decline_prepaid":
            self._db.update_conversation(
                cid,
                state="COLLECTING",
                pending_action=None,
                pending_payload=None,
                unhelpful_streak=0,
                updated_at=ts,
            )
            return [self._safe_reply(cid, templates.ask_slot(lang), lang, ts)]

        # ---- CONFIRMING state (AC-14) ---------------------------------------
        if conv.state == "CONFIRMING" and conv.pending_action:
            yn = parse.yes_no(text)
            has_change = bool(_CHANGE_QUALIFIER_RE.search(text)) or (
                conv.pending_action == "reattempt"
                and (
                    (slots.get("date") is not None and slots["date"].isoformat() != (conv.pending_payload or {}).get("date"))
                    or (slots.get("slot") is not None and slots["slot"] != (conv.pending_payload or {}).get("slot"))
                )
            )
            if yn == "yes" and not has_change:
                return self._execute_pending(conv, lang, ts)
            if yn == "yes" and has_change:
                # "yes but in the evening" -> re-propose with the merged change, DO NOT write!
                if conv.pending_action == "reattempt":
                    merged_draft = {
                        "date": (conv.pending_payload or {}).get("date"),
                        "slot": (conv.pending_payload or {}).get("slot"),
                    }
                    merged_slots = {k: v for k, v in slots.items() if k in ("date", "slot") and v is not None}
                    return self._handle_slot(conv, merged_slots, merged_draft, lang, today, ts)
                if conv.pending_action == "address":
                    merged_draft = dict(conv.pending_payload or {})
                    return self._handle_address(conv, slots, merged_draft, lang, ts)
                self._db.update_conversation(cid, state="COLLECTING", pending_action=None, pending_payload=None, updated_at=ts)
                return [self._safe_reply(cid, templates.unclear(conv.reason_code, lang), lang, ts)]
            if yn == "no":
                # AC-13: refusing/insisting on RTO writes RTO immediately.
                if conv.pending_action == "rto" and parse.classify_intent(text) == "refuse_or_not_ordered":
                    return self._execute_pending(conv, lang, ts)
                # Return to COLLECTING on No.
                self._db.update_conversation(
                    cid,
                    state="COLLECTING",
                    pending_action=None,
                    pending_payload=None,
                    updated_at=ts,
                )
                return [self._safe_reply(cid, templates.unclear(conv.reason_code, lang), lang, ts)]
            # Allow insisting on RTO without saying "yes".
            if conv.pending_action == "rto" and intent == "refuse_or_not_ordered":
                return self._execute_pending(conv, lang, ts)

        # ---- COLLECTING / OPENED / REMINDED ---------------------------------
        allowed = self._allowed_actions(conv.brand)

        # 1. Refusal / not ordered (AC-13)
        if intent == "refuse_or_not_ordered":
            if "rto" not in allowed:
                self._db.update_conversation(cid, state="COLLECTING", unhelpful_streak=0, updated_at=ts)
                return [self._safe_reply(cid, templates.action_not_allowed("rto", lang), lang, ts)]
            payload = {"reason": "customer refused"}
            if conv.refused_once:
                conv.pending_action = "rto"
                conv.pending_payload = payload
                return self._execute_pending(conv, lang, ts)
            self._db.update_conversation(
                cid,
                state="CONFIRMING",
                pending_action="rto",
                pending_payload=payload,
                refused_once=True,
                unhelpful_streak=0,
                updated_at=ts,
            )
            return [self._safe_reply(cid, templates.confirm_rto(lang), lang, ts)]

        # 2. Prepaid switch (AC-12)
        if intent == "accept_prepaid":
            if "prepaid" not in allowed:
                self._db.update_conversation(cid, state="COLLECTING", unhelpful_streak=0, updated_at=ts)
                return [self._safe_reply(cid, templates.action_not_allowed("prepaid", lang), lang, ts)]
            self._db.update_conversation(
                cid,
                state="CONFIRMING",
                pending_action="prepaid",
                pending_payload={},
                unhelpful_streak=0,
                updated_at=ts,
            )
            return [self._safe_reply(cid, templates.confirm_prepaid(lang), lang, ts)]

        # 3. Address update or piecewise address / pincode correction (AC-11)
        draft = dict(conv.draft or {})
        has_partial_addr = bool(draft.get("line1") or draft.get("landmark"))
        if intent == "provide_address" or (has_partial_addr and (slots.get("pincode") or slots.get("landmark") or slots.get("line1"))):
            if "address" not in allowed:
                self._db.update_conversation(cid, state="COLLECTING", unhelpful_streak=0, updated_at=ts)
                return [self._safe_reply(cid, templates.action_not_allowed("address", lang), lang, ts)]
            self._db.update_conversation(cid, unhelpful_streak=0)
            return self._handle_address(conv, slots, draft, lang, ts)

        # 4. Slot / re-attempt request (AC-10)
        if intent == "provide_slot" or slots.get("date") is not None or slots.get("slot") is not None:
            if "reattempt" not in allowed:
                self._db.update_conversation(cid, state="COLLECTING", unhelpful_streak=0, updated_at=ts)
                return [self._safe_reply(cid, templates.action_not_allowed("reattempt", lang), lang, ts)]
            self._db.update_conversation(cid, unhelpful_streak=0)
            return self._handle_slot(conv, slots, draft, lang, today, ts)

        # 5. Unclear — after 3 unhelpful turns in a row, hand off to ops and stay quiet thereafter.
        streak = conv.unhelpful_streak + 1
        if streak >= 3:
            self._db.update_conversation(
                cid,
                state="HANDED_TO_OPS",
                needs_attention=True,
                unhelpful_streak=streak,
                pending_action=None,
                pending_payload=None,
                updated_at=ts,
            )
            self._db.add_event(cid, ts, "HANDED_TO_OPS", "3 consecutive unhelpful turns")
            return [self._safe_reply(cid, templates.handoff_to_ops(lang), lang, ts)]

        self._db.update_conversation(cid, state="COLLECTING", unhelpful_streak=streak, updated_at=ts)
        return [self._safe_reply(cid, templates.unclear(conv.reason_code, lang), lang, ts)]

    def _handle_address(
        self,
        conv: Conversation,
        slots: dict[str, Any],
        draft: dict[str, Any],
        lang: str,
        ts: float,
    ) -> list[str]:
        cid = conv.cid
        line1 = slots.get("line1") or draft.get("line1")
        landmark = slots.get("landmark") if slots.get("landmark") is not None else draft.get("landmark")
        pincode = slots.get("pincode") or draft.get("pincode")

        # Save partial progress (so a follow-up pincode correction keeps line1 & landmark).
        new_draft = {k: v for k, v in {"line1": line1, "landmark": landmark}.items() if v}

        if not line1 or not pincode:
            self._db.update_conversation(cid, state="COLLECTING", draft=new_draft, updated_at=ts)
            return [self._safe_reply(cid, templates.ask_address(lang), lang, ts)]

        if not parse.pincode_format_ok(pincode):
            self._db.update_conversation(cid, state="COLLECTING", draft=new_draft, updated_at=ts)
            self._db.add_event(cid, ts, "PINCODE_INVALID", "format check failed")
            return [self._safe_reply(cid, templates.invalid_pincode(pincode, lang), lang, ts)]

        client = self._client_for(cid)
        try:
            pin_info = client.get_pincode(pincode)
        except (TmsTransientError, TmsError):
            self._db.update_conversation(cid, state="COLLECTING", draft=new_draft, needs_attention=True, updated_at=ts)
            return [self._safe_reply(cid, templates.write_problem(lang), lang, ts)]

        if not pin_info.get("valid"):
            self._db.update_conversation(cid, state="COLLECTING", draft=new_draft, updated_at=ts)
            self._db.add_event(cid, ts, "PINCODE_INVALID", "tms valid=false")
            return [self._safe_reply(cid, templates.invalid_pincode(pincode, lang), lang, ts)]

        if not pin_info.get("serviceable"):
            self._db.update_conversation(cid, state="COLLECTING", draft=new_draft, updated_at=ts)
            self._db.add_event(cid, ts, "PINCODE_UNSERVICEABLE", "tms serviceable=false")
            return [self._safe_reply(cid, templates.unserviceable_pincode(pincode, lang), lang, ts)]

        payload = {
            "line1": line1,
            "landmark": landmark or "",
            "city": conv.city or "",
            "pincode": pincode,
        }
        self._db.update_conversation(
            cid,
            state="CONFIRMING",
            pending_action="address",
            pending_payload=payload,
            draft={},
            updated_at=ts,
        )
        return [self._safe_reply(cid, templates.confirm_address(line1, landmark or "", pincode, lang), lang, ts)]

    def _handle_slot(
        self,
        conv: Conversation,
        slots: dict[str, Any],
        draft: dict[str, Any],
        lang: str,
        today: date,
        ts: float,
    ) -> list[str]:
        cid = conv.cid
        max_days = self._max_reattempt_days(conv.brand)

        req_date: date | None = slots.get("date")
        if req_date is None and draft.get("date"):
            req_date = date.fromisoformat(draft["date"])
        req_slot: str | None = slots.get("slot") or draft.get("slot")

        if req_date is not None:
            win = parse.check_window(req_date, today, max_days=max_days)
            if win != "ok":
                nearest = parse.nearest_valid_day(req_date, today, max_days=max_days)
                self._db.update_conversation(cid, state="COLLECTING", draft={}, updated_at=ts)
                self._db.add_event(cid, ts, "DATE_REJECTED", f"reason={win}")
                return [self._safe_reply(cid, templates.invalid_date(win, nearest.isoformat(), lang), lang, ts)]

        new_draft: dict[str, Any] = {}
        if req_date is not None:
            new_draft["date"] = req_date.isoformat()
        if req_slot is not None:
            new_draft["slot"] = req_slot

        if req_date is None or req_slot is None:
            self._db.update_conversation(cid, state="COLLECTING", draft=new_draft, updated_at=ts)
            return [self._safe_reply(cid, templates.ask_slot(lang), lang, ts)]

        payload = {"date": req_date.isoformat(), "slot": req_slot, "note": "customer requested"}
        self._db.update_conversation(
            cid,
            state="CONFIRMING",
            pending_action="reattempt",
            pending_payload=payload,
            draft={},
            updated_at=ts,
        )
        return [self._safe_reply(cid, templates.confirm_reattempt(req_date.isoformat(), req_slot, lang), lang, ts)]

    def _do_opt_out(self, conv: Conversation, lang: str, ts: float) -> list[str]:
        cid = conv.cid
        client = self._client_for(cid)
        ws = WriteService(client, self._db, now=self._now, sleep=self._sleep)
        res = ws.apply(conv.awb, "opt_out", {})
        self._db.add_event(cid, ts, "TMS_WRITE", f"action=opt_out key={res.key} status={res.status}")
        self._db.update_conversation(
            cid,
            state="OPTED_OUT",
            opted_out=True,
            pending_action=None,
            pending_payload=None,
            updated_at=ts,
        )
        return [self._safe_reply(cid, templates.opt_out_confirm(lang), lang, ts)]

    def _execute_pending(self, conv: Conversation, lang: str, ts: float) -> list[str]:
        cid = conv.cid
        action = conv.pending_action
        payload = conv.pending_payload or {}
        if not action:
            return []

        client = self._client_for(cid)
        ws = WriteService(client, self._db, now=self._now, sleep=self._sleep)
        res = ws.apply(conv.awb, action, payload)
        self._db.add_event(cid, ts, "TMS_WRITE", f"action={action} key={res.key} status={res.status} err={res.error_code}")

        if res.status == "DONE":
            updates: dict[str, Any] = {
                "state": "DONE",
                "resolved_at": ts,
                "resolved_action": action,
                "pending_action": None,
                "pending_payload": None,
                "updated_at": ts,
            }
            if action == "rto":
                updates["rto_confirmed"] = True
            self._db.update_conversation(cid, **updates)
            self._db.add_event(cid, ts, "VERIFY_OK", f"action={action}")

            if action == "reattempt":
                reply = templates.done_reattempt(payload["date"], payload["slot"], lang)
            elif action == "address":
                reply = templates.done_address(payload["line1"], payload.get("landmark", ""), payload["pincode"], lang)
            elif action == "prepaid":
                reply = templates.done_prepaid(lang)
            elif action == "rto":
                reply = templates.done_rto(lang)
            else:
                reply = templates.done_rto(lang)
            return [self._safe_reply(cid, reply, lang, ts)]

        if res.status == "BLOCKED":
            self._db.update_conversation(cid, pending_action=None, pending_payload=None, updated_at=ts)
            if conv.opted_out:
                return []
            return [self._safe_reply(cid, templates.rto_already_confirmed(lang), lang, ts)]

        # MISMATCH, FAILED, or REJECTED -> never tell customer it succeeded!
        if res.error_code == "OPTED_OUT":
            self._db.update_conversation(
                cid,
                state="OPTED_OUT",
                opted_out=True,
                pending_action=None,
                pending_payload=None,
                updated_at=ts,
            )
            return []

        self._db.update_conversation(
            cid,
            state="HANDED_TO_OPS",
            needs_attention=True,
            pending_action=None,
            pending_payload=None,
            updated_at=ts,
        )
        self._db.add_event(cid, ts, "WRITE_NEEDS_ATTENTION", f"status={res.status} code={res.error_code}")
        return [self._safe_reply(cid, templates.write_problem(lang), lang, ts)]

    def tick(self) -> list[tuple[str, str]]:
        """Send one reminder after REMINDER_AFTER_MINUTES; hand off after HANDOFF_AFTER_MINUTES."""
        sent: list[tuple[str, str]] = []
        ts = self._now()
        for conv in self._db.list_conversations():
            if conv.mode != "agent":
                continue
            if conv.state not in ("OPENED", "REMINDED"):
                continue
            if conv.last_customer_at is not None:
                continue
            elapsed_min = (ts - conv.created_at) / 60.0
            if conv.state == "OPENED" and elapsed_min >= self._reminder_min:
                r_lang = self._resolve_reply_lang(conv.brand, conv.language)
                text = templates.reminder(conv.reason_code, r_lang)
                msg = self._safe_reply(conv.cid, text, r_lang, ts)
                self._db.update_conversation(conv.cid, state="REMINDED", reminder_sent_at=ts, updated_at=ts)
                self._db.add_event(conv.cid, ts, "REMINDER_SENT", f"after={int(elapsed_min)}m")
                sent.append((conv.cid, msg))
            elif conv.state == "REMINDED" and elapsed_min >= self._handoff_min:
                self._db.update_conversation(conv.cid, state="HANDED_TO_OPS", needs_attention=True, updated_at=ts)
                self._db.add_event(conv.cid, ts, "HANDED_TO_OPS", f"no reply after {int(elapsed_min)}m")
        return sent

    # ---- Console / ops helpers ----------------------------------------------

    def get_conversation(self, cid: str) -> Conversation | None:
        return self._db.get_conversation(cid)

    def list_conversations(self, **filters: Any) -> list[Conversation]:
        return self._db.list_conversations(**filters)

    def takeover(self, cid: str, operator: str) -> Conversation:
        ts = self._now()
        self._db.update_conversation(cid, mode="human", operator=operator, updated_at=ts)
        self._db.add_event(cid, ts, "TAKEOVER", f"operator={operator}")
        conv = self._db.get_conversation(cid)
        assert conv is not None
        return conv

    def hand_back(self, cid: str) -> Conversation:
        ts = self._now()
        self._db.update_conversation(cid, mode="agent", updated_at=ts)
        self._db.add_event(cid, ts, "HAND_BACK", "returned to agent")
        conv = self._db.get_conversation(cid)
        assert conv is not None
        return conv

    def operator_reply(self, cid: str, text: str) -> str:
        conv = self._db.get_conversation(cid)
        if conv is None:
            raise KeyError(f"Unknown conversation: {cid}")
        if conv.opted_out or conv.state == "OPTED_OUT":
            raise OperatorReplyBlockedError("Customer has opted out; operator replies are blocked.")
        if conv.mode != "human":
            raise OperatorReplyBlockedError("Take over the conversation before sending an operator reply.")
        ts = self._now()
        self._db.add_message(cid, "operator", text, ts)
        self._db.add_event(cid, ts, "OPERATOR_REPLY", "sent by operator")
        self._db.update_conversation(cid, updated_at=ts)
        return text

    def metrics(self) -> dict[str, Any]:
        convs = self._db.list_conversations()
        contacted = len(convs)
        replied = sum(1 for c in convs if c.last_customer_at is not None)
        resolved = sum(1 for c in convs if c.resolved_action is not None)
        rescued = sum(1 for c in convs if c.resolved_action in ("reattempt", "address", "prepaid"))
        handed_to_ops = sum(1 for c in convs if c.state == "HANDED_TO_OPS")
        opt_outs = sum(1 for c in convs if c.opted_out or c.state == "OPTED_OUT")
        mismatches = self._db.count_mismatches()
        times = [c.resolved_at - c.created_at for c in convs if c.resolved_at is not None]
        median_ttr = float(statistics.median(times)) if times else 0.0
        total_cost = sum(
            (c.input_tokens / 1000.0) * self._price_in + (c.output_tokens / 1000.0) * self._price_out
            for c in convs
        )
        cost_per_rescued = (total_cost / rescued) if rescued > 0 else 0.0
        rescued_pct = (rescued / contacted * 100.0) if contacted > 0 else 0.0
        return {
            "contacted": contacted,
            "replied": replied,
            "resolved": resolved,
            "rescued": rescued,
            "rescued_pct": rescued_pct,
            "handed_to_ops": handed_to_ops,
            "opt_outs": opt_outs,
            "mismatches": mismatches,
            "median_time_to_resolve_seconds": median_ttr,
            "cost_per_rescued": cost_per_rescued,
        }
