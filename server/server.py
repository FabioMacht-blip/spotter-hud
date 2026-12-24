"""Spotter HUD server: receives live tracking data from the iPhone app, enriches it and stores it.

Run:  python server.py --open     (opens the control room in the browser)
      python monitor.py           (optional: text view in a second terminal)
"""
import asyncio
import base64
import json
import logging
import re
import secrets
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, Query, WebSocket, WebSocketDisconnect

import config
import console
from db import DB
from enrich import Vision
from environment import EnvService, haversine_m
from sky import SkyService

log = logging.getLogger("spotter")
db = DB(config.DB_PATH)
vision = Vision(db)
sky = SkyService()
hub = console.Hub(db)
hub.vision_state = lambda: {"vision": vision.enabled, "vision_calls": db.vision_calls_today(),
                            "vision_max": config.MAX_CALLS_PER_DAY, "model": config.MODEL}


@asynccontextmanager
async def lifespan(_app):
    task = asyncio.create_task(hub.background())
    yield
    task.cancel()


app = FastAPI(title="Spotter HUD server", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(console.make_router(hub))

MAX_JPEG = 3 * 1024 * 1024
HOST_LOCK_CONF = 0.9
SKY_INTERVAL = 10
APP_EVENTS = {"EMERG", "CROSS", "ZONE", "LOITER", "UNATTENDED", "FALL", "WEAPON", "TAMPER", "UFO"}
# Tail detection: the same make/model/colour seen as separate tracks this often, over this long,
# while you drove at least this far and turned at least this often.
TAIL_SIGHTINGS, TAIL_MIN_S, TAIL_MIN_M, TAIL_TURNS = 3, 240, 1500, 2


def safe_name(text, length: int = 64) -> str:
    """Only letters, digits, - and _: these texts become folder and file names."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", str(text))[:length] or "x"


class Conn:
    def __init__(self, ws: WebSocket):
        self.ws = ws
        self.lock = asyncio.Lock()
        self.session: str | None = None
        self.tz = "UTC"
        self.pos = None
        self.alt: float | None = None
        self.env = EnvService()
        self.env_busy = False
        self.env_at = 0.0
        self.tel_at = 0.0
        self.host_busy = False
        self.searching: set[int] = set()
        self.sky_on = False
        self.sky_task: asyncio.Task | None = None
        self.iss_logged = 0.0
        self.path: list[tuple[float, float, float, float | None]] = []   # t, lat, lon, course (this session only)
        self.sightings: dict[str, list[tuple[float, int, tuple | None]]] = {}
        self.tail_alerted: dict[str, float] = {}
        self.host_evidence: list[dict] = []
        self.host_best: dict = {}
        self.tasks: set[asyncio.Task] = set()
        # control room
        self.unit = "01"
        self.build = ""                         # version of the app, if it says so
        self.device = ""
        self.connected_at = self.seen_at = time.time()
        self.last_tel: dict = {}
        self.env_data: dict = {}
        self.live_allowed = False
        self.live_on = False
        self.view: dict | None = None           # boxes that belong to the next picture (newer apps)
        self.views = False                      # this app sends them
        self.boxes: tuple[float, list] = (0.0, [])

    async def send(self, obj: dict):
        try:
            async with self.lock:
                await self.ws.send_text(json.dumps(obj))
        except Exception:  # connection already gone
            pass

    def spawn(self, coro):
        t = asyncio.create_task(coro)
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)
        return t

    def event(self, kind: str, text: str):
        if self.session:
            db.event(self.session, kind, text)
            hub.event(self.session, kind, text, self.pos)
        log.info("%-6s %s", kind, text)


@app.get("/health")
def health():
    return {"ok": True, "vision": vision.enabled, "calls_today": db.vision_calls_today()}


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket, token: str = Query("")):
    if not secrets.compare_digest(token.encode(), config.TOKEN.encode()):
        log.warning("rejected connection with wrong token from %s", ws.client)
        await ws.close(code=4401)
        return
    await ws.accept()
    c = Conn(ws)
    uid = hub.add_unit(c)
    log.info("phone connected from %s", ws.client)
    try:
        while True:
            packet = await ws.receive()
            if packet["type"] == "websocket.disconnect":
                break
            c.seen_at = time.time()
            if packet.get("bytes"):
                if c.live_on:
                    hub.frame(uid, packet["bytes"])     # masked live picture, memory only (short pieces are kept if the review place is on)
                    check_live(uid, c, packet["bytes"])
                continue
            try:
                msg = json.loads(packet.get("text") or "")
            except json.JSONDecodeError:
                continue
            try:
                await handle(c, msg)
                if msg.get("type") == "tracks" and c.session:
                    hub.tracks(uid, msg)
            except Exception:
                log.exception("error while handling %s", msg.get("type"))
    except WebSocketDisconnect:
        pass
    finally:
        c.sky_on = False
        for t in list(c.tasks):
            t.cancel()
        await c.env.close()
        c.event("LINK", "phone disconnected")
        await hub.remove_unit(uid)


def check_live(uid: int, c: Conn, jpeg: bytes):
    """Hands the live picture to the watchdog and the review place together with what the phone showed. Newer apps send the boxes right
    before each picture; for older ones the last list has to do (it comes twice a second, and not at all when there is nothing to show)."""
    if not c.session or not (hub.watch.on or hub.review.phone):
        return
    if c.views:
        view, c.view = c.view, None
        if view and view.get("mode") == 0:      # the night, heat and edge looks change the picture too much to compare anything
            items = console.clean_items(view.get("items"))
            arms = [{"label": str(a.get("label", ""))[:24], "box": a["box"]} for a in console.clean_items([{**a, "kind": "arm"} for a in view.get("arms") or [] if isinstance(a, dict)])]
            hub.keep(c, jpeg, items, arms)
            hub.check(uid, c, jpeg, items, arms, True)
    else:
        t, items = c.boxes
        hub.check(uid, c, jpeg, items if time.time() - t < 1.2 else [], [], False)


async def handle(c: Conn, m: dict):
    kind = m.get("type")
    if kind == "ping":
        await c.send({"type": "pong", "t": m.get("t")})
        return
    if kind == "hello":
        c.session = safe_name(m.get("session"))
        c.tz = str(m.get("tz") or "UTC")
        c.unit = str(m.get("unit") or "01")[:4]
        c.device = str(m.get("device", ""))[:40]
        c.live_allowed = m.get("live") is True
        c.build = safe_name(m.get("build") or "", 12) if m.get("build") else ""
        db.session(c.session, str(m.get("device", "")), c.tz)
        c.event("LINK", f"session {c.session[:8]} from {m.get('device', '?')}")
        await c.send({"type": "welcome", "vision": vision.enabled, "vision_reason": vision.disabled_reason,
                      "model": config.MODEL, "lookups": config.ONLINE_LOOKUPS})
        set_sky(c, bool(m.get("sky", False)))
        await hub.sync_unit(c)
        return
    if not c.session:
        return  # ignore everything until hello

    if kind == "telemetry":
        lat, lon = m.get("lat"), m.get("lon")
        if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
            c.pos = (float(lat), float(lon))
        if isinstance(m.get("alt"), (int, float)):
            c.alt = float(m["alt"])
        c.last_tel = m
        now = time.time()
        if now - c.tel_at >= 2:
            c.tel_at = now
            db.telemetry(c.session, m)
            db.touch(c.session)
            if c.pos and isinstance(m.get("speed"), (int, float)) and m["speed"] > 3:
                course = m.get("course") if isinstance(m.get("course"), (int, float)) else None
                c.path.append((now, c.pos[0], c.pos[1], course))
                c.path = c.path[-3000:]
        if c.pos and not c.env_busy and now - c.env_at >= 10:
            c.env_busy, c.env_at = True, now
            c.spawn(refresh_env(c))

    elif kind == "tracks":
        for it in m.get("items", []):
            if "id" not in it:
                continue
            person = it.get("kind") == "person"
            # People are only counted: no place and no distance is stored for them.
            if db.upsert_track(c.session, {**it, "dist": None} if person else it, None if person else c.pos):
                if it.get("kind") == "vehicle":
                    dist = it.get("dist")
                    d = f" @ {dist:.0f} m" if isinstance(dist, (int, float)) else ""
                    c.event("NEW", f"{it.get('code')} {it.get('label', '')}{d}")

        c.boxes = (time.time(), console.clean_items(m.get("items")))

    elif kind == "view":
        c.view, c.views = m, True               # memory only, until the picture that follows

    elif kind == "crop":
        tid = int(m.get("track", -1))
        if db.track_kind(c.session, tid) not in (None, "vehicle"):
            return  # crops are only accepted for vehicles, never for people
        jpeg = base64.b64decode(m.get("jpeg", ""), validate=False)
        if not jpeg or len(jpeg) > MAX_JPEG:
            return
        folder = config.CROPS / c.session
        folder.mkdir(exist_ok=True)
        path = folder / f"{safe_name(m.get('code', tid), 24)}_{int(time.time())}.jpg"
        path.write_bytes(jpeg)
        db.set_crop(c.session, tid, str(path.relative_to(config.DATA)))
        c.spawn(identify(c, tid, str(m.get("code", "")), str(m.get("label", "vehicle")), jpeg))

    elif kind == "settings":
        set_sky(c, bool(m.get("sky", False)))
        if "live" in m:
            c.live_allowed = m["live"] is True
            await hub.sync_unit(c)

    elif kind == "event":
        k = str(m.get("kind", "")).upper()
        if k in APP_EVENTS:
            c.event(k, str(m.get("text", ""))[:120])

    elif kind == "search":
        tid = int(m.get("track", -1))
        row = db.track_row(c.session, tid)
        obj_kind = row["kind"] if row else str(m.get("kind", "object"))
        if obj_kind == "person" or m.get("kind") == "person":
            await c.send({"type": "search_result", "track": tid,
                          "data": {"status": "not_allowed", "text": "Personen werden nicht gesucht."}})
            return
        if tid in c.searching:
            return
        jpeg = None
        if row and row["crop"]:
            p = config.DATA / row["crop"]
            if p.is_file():
                jpeg = p.read_bytes()
        if jpeg is None and m.get("jpeg") and obj_kind == "object":
            raw = base64.b64decode(m.get("jpeg", ""), validate=False)
            jpeg = raw if 0 < len(raw) <= MAX_JPEG else None
        info = json.loads(row["info"]) if row and row["info"] else None
        label = (row["label"] if row else None) or str(m.get("label", "object"))
        code = (row["code"] if row else None) or str(m.get("code", tid))
        c.searching.add(tid)
        c.spawn(run_search(c, tid, code, obj_kind, label, info, jpeg))

    elif kind == "host_frame":
        if c.host_busy or c.host_best.get("locked"):
            return
        jpeg = base64.b64decode(m.get("jpeg", ""), validate=False)
        if jpeg and len(jpeg) <= MAX_JPEG:
            c.host_busy = True
            c.spawn(identify_host(c, jpeg))

    elif kind == "host_reset":
        c.host_evidence, c.host_best = [], {}
        await c.send({"type": "host", "data": {"status": "idle", "evidence": [], "locked": False}})


async def refresh_env(c: Conn):
    try:
        data = await c.env.refresh(c.pos, c.tz)
        c.env_data = data if isinstance(data, dict) else {}
        db.environment(c.session, data)
        await c.send({"type": "environment", "data": data})
    finally:
        c.env_busy = False


async def identify(c: Conn, tid: int, code: str, label: str, jpeg: bytes):
    await c.send({"type": "enrichment", "track": tid, "data": {"status": "pending"}})
    data = await vision.identify_vehicle(jpeg, label)
    status = data.get("status", "error")
    db.set_info(c.session, tid, status, data if status == "done" else None)
    if status == "done":
        c.event("ID", f"{code} -> {data.get('make')} {data.get('model')} ({data.get('color')}, "
                      f"{data.get('id_confidence')})")
        await check_tail(c, tid, data)
    await c.send({"type": "enrichment", "track": tid, "data": data})


def _turns(path, t0: float, t1: float) -> int:
    """Course changes of more than 60° between t0 and t1."""
    ref, turns = None, 0
    for t, _, _, course in path:
        if t < t0 or t > t1 or course is None:
            continue
        if ref is None:
            ref = course
            continue
        diff = abs((course - ref + 180) % 360 - 180)
        if diff > 60:
            turns += 1
            ref = course
    return turns


async def check_tail(c: Conn, tid: int, d: dict):
    """Same-looking vehicle seen again and again while you drive and turn: possible tail.
    Kept in memory for this session only; no plates, no identities."""
    if d.get("id_confidence") not in ("high", "probable"):
        return
    parts = [str(d.get(k) or "").strip().lower() for k in ("make", "model", "color")]
    if any(p in ("", "unknown") for p in parts):
        return
    key = "|".join(parts)
    now = time.time()
    seen = c.sightings.setdefault(key, [])
    if any(s[1] == tid for s in seen):
        return
    seen.append((now, tid, c.pos))
    seen[:] = [s for s in seen if now - s[0] < 3600]
    if len(seen) < TAIL_SIGHTINGS or now - c.tail_alerted.get(key, 0) < 600:
        return
    t0 = seen[0][0]
    span = now - t0
    moved = 0.0
    prev = None
    for t, lat, lon, _ in c.path:
        if t >= t0:
            if prev:
                moved += haversine_m(prev, (lat, lon))
            prev = (lat, lon)
    turns = _turns(c.path, t0, now)
    if span >= TAIL_MIN_S and moved >= TAIL_MIN_M and turns >= TAIL_TURNS:
        c.tail_alerted[key] = now
        name = f"{d.get('make')} {d.get('model')} {d.get('color')}".upper()
        text = f"POSSIBLE TAIL // {name} // {len(seen)}x IN {int(span // 60)} MIN // {turns} TURNS"
        c.event("TAIL", text)
        await c.send({"type": "alert", "kind": "tail", "track": tid, "text": text})


def set_sky(c: Conn, on: bool):
    c.sky_on = on and config.ONLINE_LOOKUPS
    if c.sky_on and (c.sky_task is None or c.sky_task.done()):
        c.sky_task = c.spawn(sky_loop(c))


async def sky_loop(c: Conn):
    """Aircraft and satellites around the phone every 10 s while the sky view is on."""
    while c.sky_on:
        if c.pos:
            lat, lon = c.pos
            planes, sats = await asyncio.gather(sky.aircraft(lat, lon), sky.satellites(lat, lon, c.alt or 0),
                                                return_exceptions=True)
            if isinstance(planes, list):
                await c.send({"type": "aircraft", "data": planes})
            elif isinstance(planes, Exception):
                log.warning("aircraft lookup failed: %s", planes)
            if isinstance(sats, list):
                await c.send({"type": "satellites", "data": sats})
                iss = next((x for x in sats if x["norad"] == 25544), None)
                if iss and time.time() - c.iss_logged > 1800:
                    c.iss_logged = time.time()
                    c.event("SKY", f"ISS ABOVE YOU // EL {iss['samples'][0][2]:.0f}° // {iss['samples'][0][3]:.0f} KM")
            elif isinstance(sats, Exception):
                log.warning("satellite calculation failed: %s", sats)
        await asyncio.sleep(SKY_INTERVAL)


async def run_search(c: Conn, tid: int, code: str, kind: str, label: str, info: dict | None, jpeg: bytes | None):
    try:
        await c.send({"type": "search_result", "track": tid, "data": {"status": "pending"}})
        data = await vision.search(kind, label, info, jpeg)
        if data.get("status") == "done":
            db.search(c.session, tid, data.get("subject", ""), data.get("text", ""), data.get("sources", []))
            c.event("SEARCH", f"{code} -> {data.get('subject') or label}")
        elif data.get("status") == "disabled":
            data["text"] = "Websuche ist aus (keine Claude-Zugangsdaten oder SPOTTER_SEARCH=0)."
        elif data.get("status") == "budget":
            data["text"] = "Tageslimit für Suchen erreicht."
        await c.send({"type": "search_result", "track": tid, "data": data})
    finally:
        c.searching.discard(tid)


async def identify_host(c: Conn, jpeg: bytes):
    try:
        data = await vision.identify_host(jpeg, c.host_evidence)
        if data.get("status") != "done":
            await c.send({"type": "host", "data": {**c.host_best, "status": data.get("status")}})
            return
        known = {e["label"].upper() for e in c.host_evidence}
        for e in data.get("new_evidence", []):
            label = e.get("label", "").upper().strip()
            if label and label not in known:
                known.add(label)
                c.host_evidence.append({"label": label, "detail": e.get("detail", "").upper(), "t": time.time()})
                c.event("HOST", f"{label}: {e.get('detail', '')}")
        conf = float(data.get("confidence") or 0)
        c.host_best = {
            "status": "done", "make": data.get("make"), "model": data.get("model"),
            "generation": data.get("generation"), "confidence": conf,
            "locked": conf >= HOST_LOCK_CONF, "evidence": c.host_evidence,
        }
        db.host(c.session, c.host_best)
        if c.host_best["locked"]:
            c.event("HOST", f"LOCKED {data.get('make')} {data.get('model')} ({conf:.2f})")
        await c.send({"type": "host", "data": c.host_best})
    finally:
        c.host_busy = False


def local_addresses() -> list[str]:
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    return sorted(ip for ip in ips if not ip.startswith("127."))


def already_running() -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{config.PORT}/health", timeout=1) as res:
            return json.load(res).get("ok") is True
    except (OSError, ValueError):
        return False


if __name__ == "__main__":
    console_url = f"http://127.0.0.1:{config.PORT}/"
    if already_running():
        print("Der Spotter-Server läuft schon. Ich öffne nur die Leitstelle.")
        webbrowser.open(console_url)
        sys.exit()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    print("=" * 60)
    print(" SPOTTER HUD SERVER")
    print(f" Port   : {config.PORT}")
    for ip in local_addresses():
        tag = "  (Tailscale)" if ip.startswith("100.") else ""
        print(f" Adresse: {ip}:{config.PORT}{tag}")
    print(f" Token  : {config.TOKEN}")
    print(f" Vision : {'an, Modell ' + config.MODEL if vision.enabled else 'aus'}"
          f"  (max {config.MAX_CALLS_PER_DAY} Aufrufe/Tag, heute {db.vision_calls_today()})")
    print(f" Online-Abfragen (Wetter/Ort/Tempolimit/Himmel): {'an' if config.ONLINE_LOOKUPS else 'aus'}")
    print(f" Websuche: {'an' if config.SEARCH and vision.enabled else 'aus'}")
    print(f" Leitstelle: {console_url}  (Anmeldung mit dem Token)")
    print("=" * 60)
    if "--open" in sys.argv:
        # The one-time code logs this browser window in, so the token stays out of the address bar.
        threading.Timer(1.5, webbrowser.open, (f"{console_url}#k={hub.new_code()}",)).start()
    uvicorn.run(app, host=config.HOST, port=config.PORT, log_level="warning")
