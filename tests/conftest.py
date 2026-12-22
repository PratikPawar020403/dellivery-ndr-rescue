"""Shared fixtures: fake clock, fake TMS (behaves like the real sandbox did), stub LLM, world builder.

The FakeTms encodes what was observed on the real sandbox (docs/tms-findings.md):
 - same Idempotency-Key replays the first response, even if the payload changed
 - a different key applies again and appends another timeline entry
 - re-attempt window is today..today+3 (IST), 422 BAD_DATE otherwise
 - unserviceable pincode on an address write is 422 NOT_SERVICEABLE
 - pincode 5 digits -> valid false; 999xxx -> valid true, serviceable false
 - opted-out shipments answer every write with 409 OPTED_OUT
 - RTO_CONFIRMED is NOT final in the TMS (our service must treat it as final)
 - 429 carries Retry-After, 500 body is {"error": {"code": "INTERNAL", ...}}
"""
import json
import re
from datetime import datetime, timedelta, timezone

import httpx
import pytest

IST = timezone(timedelta(hours=5, minutes=30))
SLOTS = {"morning", "afternoon", "evening"}


def has_devanagari(s):
    return bool(re.search(r"[\u0900-\u097F]", s))


def has_tamil(s):
    return bool(re.search(r"[\u0B80-\u0BFF]", s))


def has_latin(s):
    return bool(re.search(r"[A-Za-z]", s))


class FakeClock:
    def __init__(self, start=None):
        self._t = start if start is not None else datetime(2026, 12, 22, 10, 0, tzinfo=IST).timestamp()
        self.sleeps = []

    def now(self):
        return self._t

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self._t += seconds

    def advance(self, seconds):
        self._t += seconds

    def today_ist(self):
        return datetime.fromtimestamp(self._t, IST).date()

    def set_ist(self, year, month, day, hour=10, minute=0):
        self._t = datetime(year, month, day, hour, minute, tzinfo=IST).timestamp()


class FakeTms:
    def __init__(self, clock, api_key="test-key"):
        self.clock = clock
        self.api_key = api_key
        self.ndrs = {}
        self.ship = {}
        self.order = []
        self.idem = {}
        self.requests = []
        self.on_request = None
        self._fail = []      # list of status codes to return for the next requests
        self._rate = []      # list of retry-after values
        self._drop = 0       # apply the next write, then lose the response
        self._ignore = 0     # answer the next write with 200 but do not apply it
        self._counter = 0

    def transport(self):
        return httpx.MockTransport(self.handler)

    # ---- test setup helpers -------------------------------------------------
    def add_ndr(self, reason_code="CUSTOMER_NOT_REACHABLE", language=None, brand="Wakefit",
                name="Kavya Sharma", phone="9167021521", awb=None, pincode="400013",
                line1="108, Civil Lines", city="Mumbai", opted_out=False):
        self._counter += 1
        awb = awb or f"DLVTEST{self._counter:06d}"
        remark = {"CUSTOMER_NOT_REACHABLE": "Phone switched off, no answer at door"}.get(reason_code, "Courier remark")
        self.ndrs[awb] = {
            "ndr_id": f"NDRTEST{self._counter:06d}", "awb": awb, "brand": brand,
            "reason_code": reason_code, "courier_remark": remark, "attempt_no": 1,
            "attempted_at": self._iso(), "payment_mode": "COD", "cod_amount": 399,
            "customer": {"name": name, "phone": phone, "preferred_language": language},
            "address": {"line1": line1, "city": city, "pincode": pincode},
            "items": [{"sku": "SKU1", "name": "Kurta", "qty": 1}],
        }
        self.ship[awb] = {
            "awb": awb, "brand": brand, "status": "NDR", "payment_mode": "COD", "cod_amount": 399,
            "address": {"line1": line1, "city": city, "pincode": pincode},
            "next_attempt": None, "opted_out": opted_out, "payment_link": None,
            "timeline": [{"at": self._iso(), "event": "DELIVERY_FAILED", "detail": reason_code}],
        }
        self.order.append(awb)
        return awb

    def fail_next(self, n, status=500):
        self._fail += [status] * n

    def rate_limit_next(self, n, retry_after=2):
        self._rate += [retry_after] * n

    def drop_response_after_next_write(self, n=1):
        self._drop += n

    def ignore_next_write(self, n=1):
        self._ignore += n

    # ---- inspection helpers -------------------------------------------------
    def posts(self, suffix=None):
        out = [r for r in self.requests if r["method"] == "POST" and r["path"].startswith("/v1/shipments/")]
        if suffix:
            out = [r for r in out if r["path"].endswith("/" + suffix)]
        return out

    def timeline_count(self, awb, event):
        return sum(1 for e in self.ship[awb]["timeline"] if e["event"] == event)

    def state(self, awb):
        return self.ship[awb]

    # ---- implementation -----------------------------------------------------
    def _iso(self):
        return datetime.fromtimestamp(self.clock.now(), timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")

    def handler(self, request):
        body = json.loads(request.content) if request.content else None
        entry = {"t": self.clock.now(), "method": request.method, "path": request.url.path,
                 "query": dict(request.url.params),
                 "headers": {k.lower(): v for k, v in request.headers.items()}, "body": body}
        self.requests.append(entry)
        if self.on_request:
            self.on_request(entry)
        try:
            resp = self._route(request, body, entry)
        except httpx.TimeoutException:
            entry["status"] = "timeout"
            raise
        entry["status"] = resp.status_code
        return resp

    def _route(self, request, body, entry):
        if request.headers.get("authorization") != f"Bearer {self.api_key}":
            return httpx.Response(401, json={"error": {"code": "UNAUTHORIZED", "message": "bad key"}})
        if self._rate:
            ra = self._rate.pop(0)
            return httpx.Response(429, headers={"Retry-After": str(ra)},
                                  json={"error": {"code": "RATE_LIMITED", "message": "Too many requests"}})
        if self._fail:
            st = self._fail.pop(0)
            return httpx.Response(st, json={"error": {"code": "INTERNAL", "message": "Upstream timeout"}})
        path = request.url.path
        if request.method == "GET" and path == "/v1/ndr":
            return self._list(request)
        m = re.fullmatch(r"/v1/shipments/([^/]+)", path)
        if m and request.method == "GET":
            s = self.ship.get(m.group(1))
            if not s:
                return httpx.Response(404, json={"error": {"code": "NOT_FOUND", "message": "no such shipment"}})
            return httpx.Response(200, json=s)
        m = re.fullmatch(r"/v1/pincodes/([^/]+)", path)
        if m and request.method == "GET":
            p = m.group(1)
            valid = bool(re.fullmatch(r"\d{6}", p))
            return httpx.Response(200, json={"pincode": p, "valid": valid,
                                             "serviceable": valid and not p.startswith("999")})
        m = re.fullmatch(r"/v1/shipments/([^/]+)/(reattempt|address|payment-mode|rto|opt-out)", path)
        if m:
            if request.method != "POST":
                return httpx.Response(403, text="<HTML><H1>403 ERROR</H1></HTML>")
            return self._write(m.group(1), m.group(2), body or {},
                               request.headers.get("idempotency-key"), request)
        return httpx.Response(404, json={"error": {"code": "NOT_FOUND", "message": "route"}})

    def _list(self, request):
        q = request.url.params
        awb = q.get("awb")
        if awb:
            data = [self.ndrs[awb]] if awb in self.ndrs else []
            return httpx.Response(200, json={"data": data, "page": 1, "per_page": 50,
                                             "total": len(data), "next_page": None})
        page = int(q.get("page", 1))
        per = int(q.get("per_page", 50))
        allv = [self.ndrs[a] for a in self.order]
        chunk = allv[(page - 1) * per: page * per]
        nxt = page + 1 if page * per < len(allv) else None
        return httpx.Response(200, json={"data": chunk, "page": page, "per_page": per,
                                         "total": len(allv), "next_page": nxt})

    def _resp(self, s):
        return {"awb": s["awb"], "status": s["status"], "next_attempt": s["next_attempt"],
                "address": s["address"], "payment_mode": s["payment_mode"],
                "payment_link": s["payment_link"], "opted_out": s["opted_out"]}

    def _validate(self, action, body):
        if action == "reattempt":
            try:
                d = datetime.strptime(body.get("date", ""), "%Y-%m-%d").date()
            except ValueError:
                return "BAD_DATE", "bad date"
            today = self.clock.today_ist()
            if not (today <= d <= today + timedelta(days=3)):
                return "BAD_DATE", f"date must be between {today} and {today + timedelta(days=3)}"
            if body.get("slot") not in SLOTS:
                return "BAD_SLOT", "bad slot"
        if action == "address":
            if not body.get("line1"):
                return "BAD_ADDRESS", "line1 required"
            p = str(body.get("pincode", ""))
            if not (re.fullmatch(r"\d{6}", p) and not p.startswith("999")):
                return "NOT_SERVICEABLE", "We do not deliver to this pincode"
        return None

    def _write(self, awb, action, body, key, request):
        s = self.ship.get(awb)
        if s is None:
            return httpx.Response(404, json={"error": {"code": "NOT_FOUND", "message": "no such shipment"}})
        if key and key in self.idem:
            st, b = self.idem[key]
            return httpx.Response(st, json=b)
        if s["opted_out"]:
            return httpx.Response(409, json={"error": {"code": "OPTED_OUT",
                                                       "message": "Customer opted out of messages"}})
        err = self._validate(action, body)
        if err:
            return httpx.Response(422, json={"error": {"code": err[0], "message": err[1]}})
        if self._ignore > 0:
            self._ignore -= 1
            resp = self._resp(s)
            if key:
                self.idem[key] = (200, resp)
            return httpx.Response(200, json=resp)
        self._mutate(s, action, body)
        resp = self._resp(s)
        if key:
            self.idem[key] = (200, resp)
        if self._drop > 0:
            self._drop -= 1
            raise httpx.ReadTimeout("response lost", request=request)
        return httpx.Response(200, json=resp)

    def _mutate(self, s, action, body):
        ev = None
        if action == "reattempt":
            s["status"] = "REATTEMPT_SCHEDULED"
            s["next_attempt"] = {"date": body["date"], "slot": body["slot"]}
            ev = ("REATTEMPT_SCHEDULED", f"{body['date']} {body['slot']}: {body.get('note', '')}")
        elif action == "address":
            for k in ("line1", "landmark", "city", "pincode"):
                if k in body:
                    s["address"][k] = body[k]
            ev = ("ADDRESS_UPDATED", body.get("pincode", ""))
        elif action == "payment-mode":
            s["payment_mode"] = "PREPAID_PENDING"
            s["payment_link"] = f"https://pay.test/{s['awb']}"
            ev = ("PAYMENT_MODE_CHANGED", "PREPAID_PENDING")
        elif action == "rto":
            s["status"] = "RTO_CONFIRMED"
            s["next_attempt"] = None
            ev = ("RTO_CONFIRMED", body.get("reason", ""))
        elif action == "opt-out":
            s["opted_out"] = True
            ev = ("OPTED_OUT", "")
        s["timeline"].append({"at": self._iso(), "event": ev[0], "detail": ev[1]})


class StubLlm:
    """Records prompts. responder(prompt) -> dict for the JSON the model 'returns'."""

    def __init__(self, responder=None, exc=None):
        self.prompts = []
        self.responder = responder or (lambda p: {"language": "en", "script": "latin",
                                                  "intent": "unclear", "slots": {}})
        self.exc = exc

    def __call__(self, prompt):
        self.prompts.append(prompt)
        if self.exc:
            raise self.exc
        return {"text": json.dumps(self.responder(prompt)), "input_tokens": 120, "output_tokens": 40}


class World:
    def __init__(self, llm=None, rules_first=True, brands=None, start=None):
        from app.store.db import Database
        from app.tms.client import TmsClient
        from app.convo.engine import Engine
        from app.convo.nlu import Nlu
        self.clock = FakeClock(start)
        self.tms = FakeTms(self.clock)
        self.db = Database(":memory:")
        self.llm = llm

        def tms_factory(api_key):
            return TmsClient("https://tms.test", api_key, transport=self.tms.transport(),
                             sleep=self.clock.sleep, now=self.clock.now)

        self.client = tms_factory(self.tms.api_key)
        self.engine = Engine(db=self.db, tms_factory=tms_factory, nlu=Nlu(llm=llm, rules_first=rules_first),
                             now=self.clock.now, sleep=self.clock.sleep, brands=brands or {},
                             default_tms_key=self.tms.api_key,
                             price_per_1k_input=0.01, price_per_1k_output=0.04)

    def open(self, reason="CUSTOMER_NOT_REACHABLE", language=None, **kw):
        awb = self.tms.add_ndr(reason_code=reason, language=language, **kw)
        cid, msgs = self.engine.start(awb, self.tms.api_key)
        return awb, cid, msgs

    def say(self, cid, *texts):
        out = []
        for t in texts:
            out += self.engine.handle_message(cid, t)
        return out


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def tms(clock):
    return FakeTms(clock)


@pytest.fixture
def client(tms, clock):
    from app.tms.client import TmsClient
    return TmsClient("https://tms.test", tms.api_key, transport=tms.transport(),
                     sleep=clock.sleep, now=clock.now)


@pytest.fixture
def db():
    from app.store.db import Database
    return Database(":memory:")


@pytest.fixture
def writes(client, db, clock):
    from app.tms.writes import WriteService
    return WriteService(client, db, now=clock.now)


@pytest.fixture
def new_world():
    return World
