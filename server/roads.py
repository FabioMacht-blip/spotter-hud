"""The street test ("Teststraßen"): a lasting test on public traffic cameras. Every minute one short clip goes through the phone's fast
model and, as a second opinion, through the two big models of the watchdog (roads_eyes.py); the differences are noted.

- Source: the traffic cameras ("JamCams") that Transport for London publishes as open data. TfL wants everybody to register and to send
  their own key, so nothing is fetched before the user has entered one and agreed to the terms. No other webcams.
- Clips are only looked at, never collected: the newest one stays in memory until the next, with people and plates masked; what is kept
  are numbers and text. Nobody is followed from one camera to another.
- It is a test, no training: nobody has marked what is really in these clips, and a model must not learn from its own opinion.
- It rests while a training runs, while the watchdog looks at the phone's picture, and at night.
"""
import json
import logging
import os
import random
import re
import struct
import subprocess
import threading
import time
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

import httpx

import config
import watch

log = logging.getLogger("spotter")
LIST = "https://api.tfl.gov.uk/Place/Type/JamCam"
CLIPS = "https://s3-eu-west-1.amazonaws.com/jamcams.tfl.gov.uk/"        # clips from anywhere else are not opened
KEY = config.DATA / "tfl_key.txt"
STATE = config.DATA / "roads.json"          # for tools/agents.py
RUNNING = watch.HERE.parent / "training/nights/running"
SESSION = "road:"                           # marks the mistakes that come from here
EVERY = 60                                  # seconds from one clip to the next: the graphics card rests most of the time
LIST_AGE, OLD = 3600, 30 * 60               # the list is fetched once an hour; older clips are not "now"
BIGGEST = 6_000_000
NIGHT = (22, 7)                             # the PC stands in a home
SOURCE = "Powered by TfL Open Data. Contains OS data © Crown copyright and database rights 2016 and Geomni UK Map data © and database rights 2019."


class Refused(Exception):
    """TfL does not accept the key."""


def model() -> Path | None:
    """The phone's fast model: our own one as soon as it is in the app, until then the original."""
    own, original = watch.HERE.parent / "tools/models/objects.pt", watch.HERE.parent / "training/yolo26s.pt"
    given = os.environ.get("SPOTTER_ROADS_MODEL")
    return next((p for p in ([Path(given)] if given else [own, original]) if p.is_file()), None)


def training() -> bool:
    """tools/nightly/pc.py holds a lock on this file as long as it runs."""
    if os.name != "nt" or not RUNNING.exists():
        return False
    import msvcrt
    try:
        with open(RUNNING, "r+b") as f:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        return False
    except OSError:
        return True


def clean_list(raw) -> list[dict]:
    """The cameras that say they have a picture; anything malformed is dropped."""
    out = []
    for x in raw if isinstance(raw, list) else []:
        if not isinstance(x, dict) or not isinstance(x.get("additionalProperties"), list):
            continue
        p = {a.get("key"): a.get("value") for a in x["additionalProperties"] if isinstance(a, dict)}
        url, cam = str(p.get("videoUrl", "")), str(x.get("id", ""))
        if p.get("available") == "true" and url.startswith(CLIPS) and url.endswith(".mp4") and re.fullmatch(r"JamCams_[\d.]{4,20}", cam):
            out.append({"id": cam, "place": re.sub(r"[^\w .,'&/()+-]", "", str(x.get("commonName", "")))[:60] or cam, "url": url})
    return out


class Roads:
    def __init__(self, hub, db):
        self.hub, self.db = hub, db
        self.agreed = db.setting("roads_terms", "")
        self.on = db.setting("roads", "0") == "1"
        self.state, self.error, self.why = "wait", "", ""
        self.cameras: list[dict] = []
        self.listed = 0.
        self.clip: dict | None = None       # the newest one, masked, in memory only
        self.n, self.ms, self.last = 0, 0, 0.
        self.wake = threading.Event()
        self.proc: subprocess.Popen | None = None
        self.thread: threading.Thread | None = None

    # state -------------------------------------------------------------------------
    @property
    def key(self) -> str:
        return os.environ.get("SPOTTER_TFL_KEY") or (KEY.read_text(encoding="utf-8").strip() if KEY.is_file() else "")

    @property
    def possible(self) -> str:
        return self.hub.watch.possible or ("" if model() else "Das schnelle Modell yolo26s.pt fehlt.")

    def info(self) -> dict:
        return {"on": self.on, "possible": self.possible, "ready": bool(self.agreed and self.key), "state": self.state if self.on or self.state == "error" else "off", "error": self.error,
                "why": self.why, "n": self.n, "ms": self.ms, "last": self.last, "t": time.time(), "cameras": len(self.cameras), "every": EVERY,
                "place": self.clip["place"] if self.clip else ""}

    def note(self):
        try:
            STATE.write_text(json.dumps(self.info()), encoding="utf-8")
        except OSError:
            pass

    def set_key(self, key: str):
        KEY.write_text(key, encoding="utf-8")
        self.agreed = f"{datetime.now():%Y-%m-%d}"
        self.db.set_setting("roads_terms", self.agreed)
        self.listed = 0.

    def set(self, on: bool):
        self.on = on
        self.db.set_setting("roads", "1" if on else "0")
        self.state, self.error, self.why = "wait", "", ""
        self.begin() if on else self.wake.set()
        self.note()

    def begin(self):
        if self.on and (self.thread is None or not self.thread.is_alive()) and self.agreed and self.key and not self.possible:
            self.wake.clear()
            self.thread = threading.Thread(target=self.run, name="roads", daemon=True)
            self.thread.start()

    def skip(self):
        """The next camera, now."""
        self.wake.set()

    # work ----------------------------------------------------------------------------
    def resting(self) -> str:
        hour, w = datetime.now().hour, self.hub.watch
        if hour >= NIGHT[0] or hour < NIGHT[1]:
            return f"Nachtruhe bis {NIGHT[1]} Uhr"
        if training():
            return "Pause, solange das Training läuft"
        if w.on and time.time() - w.last < 60:
            return "Pause, solange der Wächter dein Livebild prüft"
        return ""

    def fetch(self, net: httpx.Client) -> tuple[dict, bytes] | None:
        """The next camera and its newest clip. The key goes to TfL's own address only and never into an error text."""
        if not self.cameras or time.time() - self.listed > LIST_AGE:
            r = net.get(LIST, params={"app_key": self.key})
            if r.status_code in (401, 403):
                raise Refused
            if r.status_code != 200:
                raise OSError(f"Liste der Kameras: Antwort {r.status_code}")
            self.cameras, self.listed = clean_list(r.json()), time.time()
            random.shuffle(self.cameras)
            if not self.cameras:
                raise OSError("keine Kamera hat gerade ein Bild")
        cam = self.cameras.pop()
        body = b""
        with net.stream("GET", cam["url"]) as r:
            if r.status_code != 200:
                return None
            try:
                age = time.time() - parsedate_to_datetime(r.headers["last-modified"]).timestamp()
            except (KeyError, ValueError):
                age = 0
            if age > OLD:
                return None
            for part in r.iter_bytes():
                body += part
                if len(body) > BIGGEST:
                    return None
        return cam, body

    def start(self) -> bool:
        self.state = "load"
        self.note()
        with open(config.DATA / "roads.log", "w", encoding="utf-8") as err:
            self.proc = subprocess.Popen([str(watch.python()), str(watch.HERE / "roads_eyes.py"), str(watch.models()), str(model())], stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=err, cwd=config.DATA, env={**os.environ, "PYTHONUTF8": "1", "YOLO_VERBOSE": "False", "YOLO_OFFLINE": "True"},
                                         creationflags=getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return bool(json.loads(self.proc.stdout.readline() or b"{}").get("ready"))

    def stop(self):
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            p.kill()
            p.wait(10)
        for f in config.DATA.glob("roads-*.mp4"):       # if it was in the middle of opening one
            f.unlink(missing_ok=True)

    def look(self, video: bytes) -> dict:
        head = json.dumps({"t": time.time(), "strict": watch.strict(self.db.verdicts(road=True))}).encode()
        self.proc.stdin.write(struct.pack(">I", len(head)) + head + struct.pack(">I", len(video)) + video)
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError("the program with the models has ended")
        return json.loads(line)

    def run(self):
        fails = 0
        with httpx.Client(timeout=20, headers={"User-Agent": "spotter-street-test/1.0"}) as net:
            while self.on:
                self.why, begun, pause = self.resting(), time.time(), EVERY
                if self.why:
                    self.state = "rest"
                    self.stop()             # frees the graphics card
                    self.note()
                    self.wake.wait(30)
                    self.wake.clear()
                    continue
                try:
                    got = self.fetch(net)
                    if got is None:
                        pause = 2
                    else:
                        if self.proc is None and not self.start():
                            raise RuntimeError("beim Start abgebrochen")
                        self.state = "watch"
                        answer = self.look(got[1])
                        fails = 0
                        if answer.get("skip"):
                            pause = 2
                        else:
                            self.keep(got[0], answer)
                except Refused:
                    self.on, self.state, self.error = False, "error", "TfL nimmt den Schlüssel nicht an. Bitte prüfe ihn und gib ihn neu ein."
                    self.db.set_setting("roads", "0")
                    KEY.unlink(missing_ok=True)         # the control room asks for a new one
                except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError, RuntimeError, AttributeError) as e:
                    if self.proc is not None and self.proc.poll() is None and isinstance(e, (httpx.HTTPError, OSError)):
                        fails = 0           # the network, not the models
                    dead = self.proc is not None and self.proc.poll() is not None
                    self.stop() if dead else None
                    if not self.on:
                        break
                    # An error of httpx may name the address together with the key: only its kind is written down.
                    text = type(e).__name__ if isinstance(e, httpx.HTTPError) else str(e)
                    log.warning("street test: %s", text)
                    if isinstance(e, httpx.HTTPError) or isinstance(e, OSError) and not dead:
                        self.state, self.why, pause = "offline", "TfL ist gerade nicht erreichbar" if isinstance(e, httpx.HTTPError) else text, 120
                    else:
                        fails += 1
                        self.stop()
                        pause = 5
                        if fails >= 3:
                            self.on, self.state, self.error = False, "error", "Der Test ist dreimal abgestürzt. Einzelheiten stehen in server/data/roads.log."
                self.note()
                if self.on:
                    self.wake.wait(max(1, pause - (time.time() - begun)))
                    self.wake.clear()
        self.stop()
        self.clip = None
        self.note()

    def keep(self, cam: dict, a: dict):
        """Numbers and text go into the database, the masked pictures stay in memory until the next clip."""
        t = time.time()
        rows = [self.db.add_mistake(SESSION + cam["id"], t, {**f, "place": cam["place"]}, None) for f in a["found"]]
        for r in rows:
            log.info("TESTSTRASSE %s: %s", cam["place"], watch.sentence(r))
        self.db.add_road(t, cam["id"], cam["place"], {"sums": a["sums"], "light": a["light"], "found": len(rows), "model": model().name})
        self.n, self.ms, self.last = self.n + 1, a["ms"], t
        self.clip = {"n": self.n, "t": t, "place": cam["place"], "fps": a["fps"], "size": a["size"], "frames": a["frames"], "sums": a["sums"], "light": a["light"],
                     "found": [{**watch.describe(r), "at": f["at"]} for r, f in zip(rows, a["found"])]}
        if self.hub.watch.loop:
            self.hub.watch.loop.call_soon_threadsafe(self.hub.broadcast, {"type": "road", "n": self.n})
        self.hub.watch.report()


    def report(self, a: float, b: float) -> str:
        return report(self.db.roads(a, b), self.db.mistakes(a, b, 5000, road=True))


def share(rows: list[dict], kind: str) -> tuple[int, int]:
    """(found by the phone's model, seen by both big models) over some clips."""
    return sum(r["sums"][kind][1] for r in rows), sum(r["sums"][kind][0] for r in rows)


def summary(rows: list[dict]) -> dict:
    """What the control room draws: today, the last days, and by light."""
    day = lambda r: f"{datetime.fromtimestamp(r['t']):%Y-%m-%d}"
    part = lambda rs: {k: share(rs, k) for k in ("vehicle", "person")} | {"clips": len(rs), "found": sum(r["found"] for r in rs)}
    days, lights = {}, {}
    for r in rows:
        days.setdefault(day(r), []).append(r)
        lights.setdefault(watch.light(r), []).append(r)
    return {"today": part(days.get(f"{datetime.now():%Y-%m-%d}", [])), "days": [{"day": d, **part(rs)} for d, rs in sorted(days.items())][-14:],
            "light": [{"light": k, **part(lights[k])} for k in ("hell", "dämmrig", "dunkel") if k in lights]}


def report(rows: list[dict], mistakes: list[dict]) -> str:
    """The part of the street test in the report on mistakes."""
    if not rows:
        return ""
    s = summary(rows)
    p = lambda v: f"{100 * v[0] / v[1]:.0f} % von {v[1]}" if v[1] else "-"
    out = ["", "# Teststraßen (Londoner Verkehrskameras), letzte 7 Tage", "",
           "Anteil der Fahrzeuge und Personen, die das schnelle Modell des iPhones gefunden hat, gemessen an dem, was beide großen Modelle sicher sahen.",
           "Nur ein Test: nicht zum Trainieren verwenden, niemand hat eingetragen, was wirklich zu sehen ist.", "",
           "| Wann | Clips | Fahrzeuge | Personen | notierte Fehler |", "|---|---|---|---|---|"]
    out += [f"| {d['day'][8:]}.{d['day'][5:7]}. | {d['clips']} | {p(d['vehicle'])} | {p(d['person'])} | {d['found']} |" for d in s["days"]]
    out += [f"| Licht: {d['light']} | {d['clips']} | {p(d['vehicle'])} | {p(d['person'])} | {d['found']} |" for d in s["light"]]
    kinds = {}
    for m in mistakes:
        if m["verdict"] != "wrong":
            kinds.setdefault(watch.sentence(m), []).append(m)
    out += ["", "| Notiert | Anzahl | Größe | Licht |", "|---|---|---|---|"]
    for text, g in sorted(kinds.items(), key=lambda x: -len(x[1]))[:12]:
        heights = sorted(m["px"][1] for m in g)
        lights = {k: sum(watch.light(m) == k for m in g) for k in ("hell", "dämmrig", "dunkel")}
        out.append(f"| {text} | {len(g)} | Mitte {heights[len(g) // 2]} Punkte hoch | {', '.join(f'{k} {n}' for k, n in lights.items() if n)} |")
    return "\n".join(out) + "\n"
