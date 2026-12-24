"""Control room ("Leitstelle") in the browser: live view, alarm handling, search, statistics, system state.

Privacy rules built in here:
- Live pictures are already masked by the phone, are kept in memory only (the newest one) and never stored.
  The phone only sends them while somebody has the live view open (or one of the two below is on) and only if it is allowed in the app.
- The watchdog (watch.py) is off until it is switched on here. It looks at the same masked picture and notes the phone's mistakes as
  text. Pictures of mistakes are only kept if that is switched on, too: masked again, a few days, on this PC.
- The review place (review.py) is off until it is switched on here, too. Only then short masked pieces are kept on this PC so that a person
  can wind back and correct them: a few days, or until they are deleted if somebody has worked on them.
- The street test (roads.py) looks at public traffic cameras, needs the user's own key for London and keeps numbers only, no pictures.
- The page "Agents" (crew.py) shows what the trainings, the watchdog and the street test look at; it only passes on what they show.
- The search covers vehicles and objects of one single day. People are only counted.
- Every access that matters (login, live view, alarm handling, export, deletion) goes into a hash-chained log.
"""
import asyncio
import csv
import io
import json
import re
import secrets
import shutil
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response

import config
import crew
import quality
import review
import roads
import watch

STATIC = Path(__file__).resolve().parent / "web"
COOKIE = "spotter_console"
LOGIN_TTL = 12 * 3600
CODE_TTL = 180
ONLINE_S = 6            # no data for longer than this: unit counts as offline
MAX_FRAME = 400 * 1024

# Events from the phone/server that become alarms: kind -> severity (3 = critical, 2 = high, 1 = notice)
ALARMS = {"WEAPON": 3, "FALL": 3, "TAMPER": 3, "EMERG": 2, "UNATTENDED": 2, "TAIL": 2,
          "ZONE": 2, "LOITER": 1, "UFO": 1}
STATES = ("new", "progress", "hold", "closed")
RESULTS = ("", "real", "false", "test")
WORDS = {"new": "Neu", "progress": "In Bearbeitung", "hold": "Zurückgestellt", "closed": "Geschlossen",
         "": "ohne Ergebnis", "real": "Echter Alarm", "false": "Fehlalarm", "test": "Test"}
RETENTION_CHOICES = (0, 24, 72, 168, 720)   # hours, 0 = never delete automatically

HEADERS = {
    "Cache-Control": "no-cache",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob: data:; "
                               "connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
}


def _num(v, lo: float, hi: float):
    if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and lo <= v <= hi:
        return float(v)
    return None


def clean_zones(raw) -> list[dict]:
    """Zones as drawn on the phone; anything malformed is dropped."""
    out = []
    for z in raw if isinstance(raw, list) else []:
        if not isinstance(z, dict) or z.get("shape") not in ("line", "area"):
            continue
        pts = [_num(z.get(k), 0, 1) for k in ("ax", "ay", "bx", "by")]
        if None not in pts:
            out.append({"id": str(z.get("id", ""))[:2], "shape": z["shape"],
                        **dict(zip(("ax", "ay", "bx", "by"), pts))})
    return out[:10]


def clean_items(raw) -> list[dict]:
    """Tracks for the live overlay: boxes and basic data only."""
    out = []
    for it in raw if isinstance(raw, list) else []:
        if not isinstance(it, dict):
            continue
        box = it.get("box")
        if not isinstance(box, list) or len(box) != 4:
            continue
        box = [_num(v, -1, 2) for v in box]
        if None in box:
            continue
        out.append({"id": it.get("id"), "code": str(it.get("code", ""))[:12], "kind": str(it.get("kind", ""))[:8],
                    "label": str(it.get("label", ""))[:24], "motion": str(it.get("motion", ""))[:12],
                    "conf": _num(it.get("conf"), 0, 1), "dist": _num(it.get("dist"), 0, 5000),
                    "kmh": _num(it.get("speed_kmh"), 0, 500), "box": box, "az": _num(it.get("az"), 0, 360),
                    "sd": _num(it.get("sd"), 0, 500), "q": _num(it.get("q"), 0, 15), "sure": it.get("sure") is True})
    return out[:40]


class Viewer:
    """One open console window. Slow browsers only ever get the newest picture."""

    def __init__(self, ws: WebSocket):
        self.ws = ws
        self.watching = False
        self.frames: dict[int, bytes] = {}
        self.messages: list[str] = []
        self.wake = asyncio.Event()

    def push(self, text: str):
        self.messages.append(text)
        del self.messages[:-200]
        self.wake.set()

    def push_frame(self, uid: int, jpeg: bytes):
        self.frames[uid] = jpeg
        self.wake.set()

    async def pump(self):
        while True:
            await self.wake.wait()
            self.wake.clear()
            msgs, self.messages = self.messages, []
            frames, self.frames = self.frames, {}
            for m in msgs:
                await self.ws.send_text(m)
            for uid, jpeg in frames.items():
                await self.ws.send_bytes(uid.to_bytes(4, "big") + jpeg)


class Hub:
    """Connects the phones (units) with the open console windows."""

    def __init__(self, db):
        self.db = db
        self.units: dict[int, object] = {}
        self.viewers: set[Viewer] = set()
        self.codes: dict[str, float] = {}
        self.logins: dict[str, float] = {}
        self.next_uid = 1
        self.started = time.time()
        self.vision_state = lambda: {}
        self.watch = watch.Watch(self, db)
        self.review = review.Review(self, db)
        self.roads = roads.Roads(self, db)

    # login --------------------------------------------------------------------
    def new_code(self) -> str:
        """One-time code for the browser window the server opens itself."""
        code = secrets.token_urlsafe(18)
        self.codes[code] = time.time() + CODE_TTL
        return code

    def check_secret(self, value: str) -> bool:
        until = self.codes.pop(value, 0)
        return until > time.time() or secrets.compare_digest(value.encode(), config.TOKEN.encode())

    def new_login(self) -> str:
        now = time.time()
        self.logins = {k: v for k, v in self.logins.items() if v > now}
        sid = secrets.token_urlsafe(24)
        self.logins[sid] = now + LOGIN_TTL
        return sid

    def logged_in(self, sid: str | None) -> bool:
        return bool(sid) and self.logins.get(sid, 0) > time.time()

    # units --------------------------------------------------------------------
    def add_unit(self, conn) -> int:
        uid, self.next_uid = self.next_uid, self.next_uid + 1
        self.units[uid] = conn
        return uid

    async def remove_unit(self, uid: int):
        self.units.pop(uid, None)
        self.broadcast(self.state())

    def unit_info(self, uid: int, c) -> dict:
        now = time.time()
        tel = c.last_tel
        return {"uid": uid, "name": f"Einheit {c.unit}", "session": c.session, "device": c.device,
                "live": c.live_allowed, "online": now - c.seen_at < ONLINE_S, "age": round(now - c.seen_at, 1),
                "since": c.connected_at, "battery": _num(tel.get("battery"), 0, 1),
                "thermal": str(tel.get("thermal") or "")[:12], "speed": _num(tel.get("speed"), 0, 200),
                "acc": _num(tel.get("acc"), 0, 100000), "armed": tel.get("armed") is True,
                "night": tel.get("night") is True, "power": str(tel.get("power") or "")[:10],
                "fps": _num(tel.get("fps"), 0, 240), "zones": clean_zones(tel.get("zones")),
                "place": {k: c.env_data.get(k) for k in ("road", "place", "weather", "temp_c")}}

    def state(self) -> dict:
        return {"type": "state", "t": time.time(), "watch": self.watch.info(), "roads": self.roads.info(), "review": self.review.info(),
                "units": [self.unit_info(u, c) for u, c in self.units.items() if c.session],
                "open": self.db.open_alarms()}

    def broadcast(self, obj: dict):
        if self.viewers:
            text = json.dumps(obj)
            for v in self.viewers:
                v.push(text)

    def tracks(self, uid: int, msg: dict):
        """Boxes and places for the live view: passed on, never stored."""
        if self.viewers:
            self.broadcast({"type": "tracks", "uid": uid, "items": clean_items(msg.get("items")),
                            "heading": _num(msg.get("heading"), 0, 360), "north": msg.get("north") is True,
                            "fov": _num(msg.get("fov"), 1, 179)})

    def frame(self, uid: int, jpeg: bytes):
        """Newest masked live picture: passed on, not stored."""
        if len(jpeg) > MAX_FRAME or not jpeg.startswith(b"\xff\xd8"):
            return
        for v in self.viewers:
            if v.watching:
                v.push_frame(uid, jpeg)

    def keep(self, c, jpeg: bytes, items: list, arms: list):
        """The same picture for the review place, which forgets most of it after a few seconds."""
        if self.review.phone and len(jpeg) <= MAX_FRAME and jpeg.startswith(b"\xff\xd8"):
            self.review.guarded(self.review.frame, c.session, jpeg, items, arms, {"eco": c.last_tel.get("power") == "eco", "build": c.build})

    def check(self, uid: int, c, jpeg: bytes, items: list, arms: list, exact: bool):
        """The same picture for the watchdog, with the boxes the phone showed at that moment."""
        if self.watch.on and len(jpeg) <= MAX_FRAME and jpeg.startswith(b"\xff\xd8"):
            self.watch.offer(uid, c.session, jpeg, items, arms, exact, {"eco": c.last_tel.get("power") == "eco", "build": c.build})

    @property
    def watched(self) -> bool:
        return any(v.watching for v in self.viewers)

    async def sync_live(self):
        """Phones only send pictures while a live view is open."""
        for c in list(self.units.values()):
            await self.sync_unit(c)

    async def sync_unit(self, c):
        want = (self.watched or self.review.phone or self.watch.on and not self.watch.possible) and c.live_allowed
        if c.session and want != c.live_on:
            c.live_on = want
            await c.send({"type": "live", "on": want})

    # events and alarms ----------------------------------------------------------
    def event(self, session: str, kind: str, text: str, pos=None):
        self.broadcast({"type": "event", "t": time.time(), "kind": kind, "text": text})
        if kind in ALARMS:
            alarm = self.db.raise_alarm(session, kind, ALARMS[kind], text, pos)
            self.review.note(session, "alarm", {"aid": alarm["id"], "kind": "alarm", "label": kind, "text": text})
            self.broadcast({"type": "alarm", "alarm": alarm, "fresh": True})

    async def background(self):
        """Once a second the unit states, once an hour the automatic deletion."""
        last_cleanup = 0.0
        self.watch.loop = asyncio.get_running_loop()
        while True:
            try:
                self.roads.begin()
                self.review.tick()
                if self.viewers:
                    self.broadcast(self.state())
                if time.time() - last_cleanup > 3600:
                    last_cleanup = time.time()
                    self.cleanup()
            except Exception:
                import logging
                logging.getLogger("spotter").exception("console background task")
            await asyncio.sleep(1)

    def cleanup(self) -> int:
        self.watch.cleanup()
        hours = int(self.db.setting("retention_h", "0"))
        self.review.cleanup(hours)
        if hours <= 0:
            return 0
        n = self.db.delete_before(time.time() - hours * 3600, config.DATA)
        if n:
            self.db.audit("System", "Automatisch gelöscht", f"{n} Einträge älter als {hours} h")
        return n


def day_range(day: str | None) -> tuple[float, float]:
    try:
        start = datetime.strptime(day, "%Y-%m-%d") if day else datetime.now()
    except ValueError:
        raise HTTPException(400, "Ungültiges Datum")
    start = start.replace(hour=0, minute=0, second=0, microsecond=0)
    return start.timestamp(), (start + timedelta(days=1)).timestamp()


def csv_safe(v) -> str:
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in "=+-@\t\r" else s


def make_router(hub: Hub) -> APIRouter:
    r = APIRouter()
    db = hub.db

    def need(req: Request):
        if not hub.logged_in(req.cookies.get(COOKIE)):
            raise HTTPException(401, "Nicht angemeldet")

    def who(req_or_ws) -> str:
        return f"Leitstelle {req_or_ws.client.host if req_or_ws.client else '?'}"

    async def body(req: Request) -> dict:
        # JSON only: a foreign website cannot send this without the browser asking us first.
        if not req.headers.get("content-type", "").startswith("application/json"):
            raise HTTPException(415, "JSON erwartet")
        try:
            data = await req.json()
        except ValueError:
            raise HTTPException(400, "Ungültiges JSON")
        if not isinstance(data, dict):
            raise HTTPException(400, "Ungültiges JSON")
        return data

    # page ---------------------------------------------------------------------
    @r.get("/")
    async def page():
        return FileResponse(STATIC / "index.html", headers=HEADERS)

    @r.get("/console/{name}")
    async def asset(name: str):
        types = {"app.js": "text/javascript", "agents.js": "text/javascript", "review.js": "text/javascript", "app.css": "text/css", "icon.svg": "image/svg+xml"}
        if name not in types:
            raise HTTPException(404)
        return FileResponse(STATIC / name, media_type=types[name], headers=HEADERS)

    # login --------------------------------------------------------------------
    @r.post("/api/login")
    async def login(req: Request):
        data = await body(req)
        if not hub.check_secret(str(data.get("token", "")).strip()):
            db.audit(who(req), "Anmeldung abgelehnt", "")
            await asyncio.sleep(1)
            raise HTTPException(401, "Token stimmt nicht")
        db.audit(who(req), "Angemeldet", "")
        res = JSONResponse({"ok": True})
        res.set_cookie(COOKIE, hub.new_login(), max_age=LOGIN_TTL, httponly=True, samesite="strict")
        return res

    @r.post("/api/logout")
    async def logout(req: Request):
        need(req)
        hub.logins.pop(req.cookies.get(COOKIE), None)
        db.audit(who(req), "Abgemeldet", "")
        res = JSONResponse({"ok": True})
        res.delete_cookie(COOKIE)
        return res

    # live channel ---------------------------------------------------------------
    @r.websocket("/console-ws")
    async def console_ws(ws: WebSocket):
        origin = urlsplit(ws.headers.get("origin", "")).netloc
        if not hub.logged_in(ws.cookies.get(COOKIE)) or origin != ws.headers.get("host"):
            await ws.close(code=4401)
            return
        await ws.accept()
        v = Viewer(ws)
        hub.viewers.add(v)
        v.push(json.dumps(hub.state()))
        pump = asyncio.create_task(v.pump())
        try:
            while True:
                msg = json.loads(await ws.receive_text())
                if isinstance(msg, dict) and msg.get("type") == "watch":
                    on = msg.get("on") is True
                    if on != v.watching:
                        v.watching = on
                        db.audit(who(ws), "Livebild geöffnet" if on else "Livebild geschlossen", "")
                        await hub.sync_live()
        except (WebSocketDisconnect, ValueError, RuntimeError):
            pass
        finally:
            pump.cancel()
            hub.viewers.discard(v)
            if v.watching:
                db.audit(who(ws), "Livebild geschlossen", "")
            await hub.sync_live()

    # alarms -------------------------------------------------------------------
    @r.get("/api/alarms")
    async def alarms(req: Request, day: str | None = None):
        need(req)
        a, b = day_range(day)
        return {"alarms": [{**x, "rec": hub.review.where.get(f"a{x['id']}")} for x in db.alarms(a, b)], "new_days": db.new_alarm_days()}

    @r.post("/api/alarms/{aid}")
    async def alarm_update(aid: int, req: Request):
        need(req)
        data = await body(req)
        old = db.alarm(aid)
        if not old:
            raise HTTPException(404, "Alarm nicht gefunden")
        state = data.get("state", old["state"])
        result = data.get("result", old["result"])
        note = str(data.get("note", old["note"]))[:1000]
        if state not in STATES or result not in RESULTS:
            raise HTTPException(400, "Ungültiger Status")
        if state != "closed":
            result = ""
        new = db.update_alarm(aid, state, result, note)
        changes = [f"{WORDS[old[k]]} → {WORDS[new[k]]}" for k in ("state", "result") if old[k] != new[k]]
        if old["note"] != new["note"]:
            changes.append("Notiz geändert")
        if changes:
            db.audit(who(req), f"Alarm {aid} bearbeitet", "; ".join(changes))
            hub.broadcast({"type": "alarm", "alarm": new, "fresh": False})
        return new

    # day overview, search ---------------------------------------------------------
    @r.get("/api/day")
    async def day_view(req: Request, day: str | None = None):
        need(req)
        a, b = day_range(day)
        return {"start": a, "end": b, **db.day_stats(a, b), "alarms": db.alarms(a, b)}

    @r.get("/api/search")
    async def search(req: Request, day: str | None = None, kind: str = "vehicle", label: str = "",
                     color: str = "", motion: str = "", q: str = "", start: str = "", end: str = ""):
        need(req)
        if kind not in ("vehicle", "object"):
            raise HTTPException(400, "Nur Fahrzeuge und Objekte sind durchsuchbar")
        a, b = day_range(day)
        for raw, is_start in ((start, True), (end, False)):
            if raw:
                try:
                    t = datetime.strptime(raw, "%H:%M")
                except ValueError:
                    raise HTTPException(400, "Ungültige Uhrzeit")
                at = datetime.fromtimestamp(day_range(day)[0]).replace(hour=t.hour, minute=t.minute).timestamp()
                if is_start:
                    a = at
                else:
                    b = at + 60
        return db.find_tracks(a, b, kind, label, color.lower(), motion, q.lower()[:60])

    @r.get("/api/crop/{session}/{track}")
    async def crop(session: str, track: int, req: Request):
        need(req)
        row = db.track_row(session, track)
        if not row or not row["crop"] or row["kind"] != "vehicle":
            raise HTTPException(404)
        path = (config.DATA / row["crop"]).resolve()
        if not path.is_relative_to(config.CROPS.resolve()) or not path.is_file():
            raise HTTPException(404)
        return FileResponse(path, media_type="image/jpeg", headers={**HEADERS, "Cache-Control": "private, max-age=600"})

    # watchdog -------------------------------------------------------------------
    @r.get("/api/mistakes")
    async def mistakes(req: Request, day: str | None = None):
        need(req)
        a, b = day_range(day)
        rows = [{**watch.describe(m), "rec": hub.review.where.get(f"m{m['id']}")} for m in db.mistakes(a, b)]
        return {"mistakes": rows, "watch": hub.watch.info(), "words": watch.WORDS}

    @r.get("/api/quality")
    async def hit_rate(req: Request, day: str | None = None):
        """How much the phone found, on this day and in the 14 days up to it."""
        need(req)
        a, b = day_range(day)
        rows = db.quality(b - 14 * 86400, b)
        return {"day": quality.part([x for x in rows if x["t"] >= a]), **quality.summary(rows), "watch": hub.watch.info()}

    @r.post("/api/mistakes/{mid}")
    async def judge(mid: int, req: Request):
        need(req)
        verdict = (await body(req)).get("verdict")
        if verdict not in ("", "right", "wrong"):
            raise HTTPException(400, "Ungültige Antwort")
        if not db.mistake(mid):
            raise HTTPException(404, "Eintrag nicht gefunden")
        db.judge_mistake(mid, verdict)
        hub.watch.report()
        return watch.describe(db.mistake(mid))

    @r.get("/api/mistakes/{mid}/picture")
    async def mistake_picture(mid: int, req: Request):
        need(req)
        m = db.mistake(mid)
        path = watch.PICTURES / Path(m["picture"]).name if m and m["picture"] else None
        if not path or not path.is_file():
            raise HTTPException(404)
        return FileResponse(path, media_type="image/jpeg", headers={**HEADERS, "Cache-Control": "private, max-age=600"})

    @r.post("/api/watch")
    async def watch_switch(req: Request):
        need(req)
        data = await body(req)
        on, pictures = data.get("on"), data.get("pictures")
        if on is True and hub.watch.possible:
            raise HTTPException(409, hub.watch.possible)
        if isinstance(on, bool):
            hub.watch.set(on=on)
            db.audit(who(req), "Fehler-Wächter " + ("eingeschaltet" if on else "ausgeschaltet"), "")
        if isinstance(pictures, bool):
            hub.watch.set(pictures=pictures)
            db.audit(who(req), "Fehlerbilder " + ("werden behalten" if pictures else "werden nicht behalten"), f"{watch.PICTURE_DAYS} Tage" if pictures else "")
        await hub.sync_live()
        return hub.watch.info()

    # what the agents are doing ----------------------------------------------------
    opened = {"t": 0.}

    @r.get("/api/agents")
    def agents(req: Request):
        need(req)
        return crew.view(hub)

    @r.get("/api/agents/moment")
    def agent_moment(req: Request, agent: str, kept: int | None = None):
        need(req)
        m = crew.moment(hub, agent, kept)
        if not m:
            raise HTTPException(404, "Noch kein Bild")
        if agent == "watch":                # that is the live picture of the phone
            if time.time() - opened["t"] > 60:
                db.audit(who(req), "Livebild beim Wächter angesehen", "")
            opened["t"] = time.time()
        return m

    # review place -----------------------------------------------------------------
    @r.get("/api/review")
    async def review_list(req: Request):
        need(req)
        return {"info": hub.review.info(), "list": hub.review.overview(), "stats": hub.review.stats(), "source": roads.SOURCE}

    @r.post("/api/review")
    async def review_switch(req: Request):
        need(req)
        data, v = await body(req), hub.review
        for key, name in (("phone", "Livebild vom iPhone"), ("roads", "Teststraßen")):
            if isinstance(data.get(key), bool):
                v.set(**{key: data[key]})
                db.audit(who(req), f"Prüfplatz: {name} " + ("wird stückweise aufgehoben" if data[key] else "wird nicht mehr aufgehoben"), "")
        if data.get("keep") is True:            # the button beside the live picture
            session = next((c.session for u, c in hub.units.items() if u == data.get("uid")), None)
            if not session or not v.note(session, "hand", {"kind": "hand", "label": "", "text": "Von dir aufgehoben"}):
                raise HTTPException(409, "Gerade kommt kein Livebild an, oder das Aufheben ist aus")
            db.audit(who(req), "Prüfplatz: Moment aufgehoben", "")
        if data.get("clear") in ("open", "all"):
            gone = [h["id"] for h in list(v.heads.values()) if data["clear"] == "all" or not h["begun"]]
            for rid in gone:
                v.delete(rid)
            db.audit(who(req), "Prüfplatz: Aufnahmen gelöscht", f"{len(gone)} Stück")
        await hub.sync_live()
        return v.info()

    def recording(rid: str) -> str:
        if not review.ID.fullmatch(rid) or rid not in hub.review.heads:
            raise HTTPException(404, "Diese Aufnahme gibt es nicht mehr")
        return rid

    @r.get("/api/review/{rid}")
    def review_open(rid: str, req: Request):
        need(req)
        out = hub.review.open(recording(rid))
        if out["src"] == "phone":
            db.audit(who(req), "Prüfplatz: Aufnahme vom iPhone geöffnet", rid[:15])
        return out

    @r.get("/api/review/{rid}/pictures")
    def review_pictures(rid: str, req: Request):
        need(req)
        return FileResponse(review.FOLDER / f"{recording(rid)}.bin", media_type="application/octet-stream", headers={**HEADERS, "Cache-Control": "private, no-store"})

    @r.post("/api/review/{rid}")
    async def review_save(rid: str, req: Request):
        need(req)
        data = await body(req)
        if data.get("delete") is True:
            hub.review.delete(recording(rid))
            db.audit(who(req), "Prüfplatz: Aufnahme gelöscht", rid[:15])
            return {"ok": True}
        try:
            before, out = hub.review.heads[recording(rid)], await asyncio.to_thread(hub.review.save, rid, data)
            if out.get("ok") and not before["ok"]:
                db.audit(who(req), "Prüfplatz: Aufnahme freigegeben", rid[:15])
            elif before["done"] and not out["done"] and out["back"]:
                db.audit(who(req), "Prüfplatz: Aufnahme zurückgegeben", rid[:15])
            return out
        except ValueError as e:
            raise HTTPException(400, str(e))

    # street test ----------------------------------------------------------------
    @r.get("/api/roads")
    async def road_view(req: Request):
        need(req)
        a, b = time.time() - 14 * 86400, time.time() + 1
        today = day_range(None)[0]
        return {"info": hub.roads.info(), "source": roads.SOURCE, **roads.summary(db.roads(a, b)), "mistakes": [{**watch.describe(m), "rec": hub.review.where.get(f"m{m['id']}")} for m in db.mistakes(today, b, 60, road=True)]}

    @r.get("/api/roads/clip")
    async def road_clip(req: Request):
        need(req)
        clip = hub.roads.clips.get(req.query_params.get("src", ""))
        if not clip:
            raise HTTPException(404, "Noch kein Bild")
        return clip

    @r.post("/api/roads")
    async def road_switch(req: Request):
        need(req)
        data = await body(req)
        t, on, key = hub.roads, data.get("on"), data.get("key")
        if key is not None:
            if data.get("agreed") is not True:
                raise HTTPException(400, "Bitte stimme zuerst den Bedingungen von TfL zu")
            if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9]{16,64}", key.strip()):
                raise HTTPException(400, "Das sieht nicht wie ein Schlüssel von TfL aus")
            t.set_key(key.strip())
            db.audit(who(req), "Teststraßen: Schlüssel von TfL eingetragen", "")
        if on is True and t.possible:
            raise HTTPException(409, t.possible)
        use = data.get("use")
        if isinstance(use, dict):
            for src in roads.NAMES:
                if isinstance(use.get(src), bool):
                    if not use[src] and t.on and t.active == [src]:
                        raise HTTPException(409, "Eine Quelle muss an bleiben. Du kannst den Dauertest ganz ausschalten.")
                    t.choose(src, use[src])
                    db.audit(who(req), f"Teststraßen: {roads.NAMES[src]} " + ("dazugenommen" if use[src] else "weggelassen"), "")
        if on is True and not t.active:
            raise HTTPException(409, "Zuerst fehlt dein Schlüssel von TfL, oder nimm Finnland dazu")
        if isinstance(on, bool):
            t.set(on)
            db.audit(who(req), "Teststraßen " + ("eingeschaltet" if on else "ausgeschaltet"), "")
        if data.get("next") is True or data.get("next") in roads.NAMES:
            t.skip(data["next"] if data["next"] is not True else None)
        return t.info()

    # system ---------------------------------------------------------------------
    @r.get("/api/system")
    async def system(req: Request):
        need(req)
        crops = [f.stat().st_size for f in config.CROPS.rglob("*.jpg")]
        audit = db.audit_log(200)
        return {"started": hub.started, "db_bytes": config.DB_PATH.stat().st_size,
                "crops": len(crops), "crops_bytes": sum(crops), "disk_free": shutil.disk_usage(config.DATA).free,
                "retention_h": int(db.setting("retention_h", "0")), "retention_choices": RETENTION_CHOICES,
                "oldest": db.oldest(), "lookups": config.ONLINE_LOOKUPS, "audit": audit,
                "audit_ok": db.audit_ok(), **hub.vision_state()}

    @r.get("/api/retention")
    async def retention_preview(req: Request, hours: int):
        need(req)
        if hours not in RETENTION_CHOICES:
            raise HTTPException(400, "Ungültige Frist")
        return {"affected": db.count_before(time.time() - hours * 3600) if hours else 0}

    @r.post("/api/retention")
    async def retention(req: Request):
        need(req)
        hours = (await body(req)).get("hours")
        if hours not in RETENTION_CHOICES or isinstance(hours, bool):
            raise HTTPException(400, "Ungültige Frist")
        db.set_setting("retention_h", str(hours))
        db.audit(who(req), "Löschfrist geändert", f"{hours} h" if hours else "aus")
        return {"ok": True, "deleted": hub.cleanup()}

    @r.get("/api/export/alarms.csv")
    async def export(req: Request, day: str | None = None):
        need(req)
        a, b = day_range(day)
        rows = db.alarms(a, b)
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")
        w.writerow(["Nr", "Beginn", "Zuletzt", "Anzahl", "Art", "Stufe", "Meldung", "Status", "Ergebnis", "Notiz"])
        for x in rows:
            w.writerow([x["id"], datetime.fromtimestamp(x["t"]).isoformat(" ", "seconds"),
                        datetime.fromtimestamp(x["last_t"]).isoformat(" ", "seconds"), x["count"], x["kind"],
                        x["severity"], csv_safe(x["text"]), x["state"], x["result"], csv_safe(x["note"])])
        name = f"alarme_{datetime.fromtimestamp(a):%Y-%m-%d}.csv"
        db.audit(who(req), "Alarme exportiert", f"{name}, {len(rows)} Einträge")
        return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={**HEADERS, "Content-Disposition": f'attachment; filename="{name}"'})

    return r
