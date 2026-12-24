"""Starts the watchdog (watchdog.py) and feeds it: picture and boxes of the same moment go in, mistakes come out and into the database.

It is off until somebody switches it on in the control room. While it is on, a phone sends its masked live picture even if no window is
open, but only if that is allowed on the phone. Only the newest picture is kept, in memory. Pictures of mistakes are only stored if that
is switched on separately; they are masked once more, stay on this PC and are deleted after PICTURE_DAYS.
"""
import base64
import json
import logging
import os
import struct
import subprocess
import sys
import threading
import time
from collections import Counter, deque
from datetime import datetime
from pathlib import Path

import config
import quality
from quality import light

log = logging.getLogger("spotter")
HERE = Path(__file__).resolve().parent
PICTURES = config.DATA / "mistakes"
STATE = config.DATA / "watch.json"          # for tools/agents.py
REPORT = config.DATA / "fehlerbericht.md"   # the short version for whoever improves the models
PICTURE_DAYS, PICTURES_MAX, IDLE = 7, 200, 180
MIN_GAP = .4                                # seconds between two checked pictures

WORDS = {"missed": "Übersehen", "false": "Falscher Treffer", "mixup": "Verwechselt", "shifted": "Rahmen sitzt falsch", "double": "Doppelt markiert",
         "weapon": "Waffe gemeldet, wohl harmlos", "plate": "Kennzeichen noch lesbar"}
NAMES = {"person": "Person", "car": "Pkw", "truck": "Lkw", "bus": "Bus", "motorcycle": "Motorrad", "bicycle": "Fahrrad", "train": "Zug", "plate": "Kennzeichen",
         "cell phone": "Handy", "remote": "Fernbedienung", "bottle": "Flasche", "cup": "Tasse", "book": "Buch", "umbrella": "Regenschirm", "hair drier": "Föhn",
         "toothbrush": "Zahnbürste", "mouse": "Maus", "keyboard": "Tastatur", "laptop": "Laptop", "handbag": "Tasche", "backpack": "Rucksack", "teddy bear": "Teddybär",
         "tv": "Bildschirm", "chair": "Stuhl", "couch": "Sofa", "bed": "Bett", "dog": "Hund", "cat": "Katze", "potted plant": "Pflanze", "tie": "Krawatte", "bench": "Bank"}
name = lambda x: NAMES.get(x, x)


def python() -> Path | None:
    """The Python that has PyTorch: named in SPOTTER_WATCH_PYTHON, or the one of the night training beside this folder."""
    given = os.environ.get("SPOTTER_WATCH_PYTHON")
    p = Path(given) if given else HERE.parent / "training/venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return p if p.is_file() else None


def models() -> Path:
    return Path(os.environ.get("SPOTTER_WATCH_MODELS") or HERE.parent / "training/watch/models")


def sentence(m: dict) -> str:
    was = name(m["was"]) if m.get("was") else ""
    if m["kind"] == "missed":
        return f"{name(m['label'])} nicht erkannt"
    if m["kind"] == "false":
        return f"{name(m['label'])} gemeldet, dort ist aber " + (f"wohl: {was}" if was else "nichts zu sehen")
    if m["kind"] == "mixup":
        return f"{was} gemeldet, es ist aber wohl: {name(m['label'])}"
    if m["kind"] == "weapon":
        return f"Mögliche Waffe gemeldet, sieht aber nach {was} aus"
    if m["kind"] == "plate":
        return "Kennzeichen wurde nicht oder zu wenig verpixelt"
    return f"{name(m['label'])}: {WORDS[m['kind']].lower()}"


def strict(verdicts) -> dict:
    """Learns from the answers of people: every "wrong" makes it a little stricter for this sort of mistake, "right" takes that back."""
    return {kind: round(min(.3, max(0., .04 * (wrong - right / 3))), 3) for kind, right, wrong in verdicts}


class Watch:
    def __init__(self, hub, db):
        self.hub, self.db = hub, db
        self.on = db.setting("watch", "0") == "1"
        self.pictures = db.setting("watch_pictures", "0") == "1"
        self.jobs: dict[int, tuple] = {}
        self.wake, self.lock = threading.Event(), threading.Lock()
        self.proc: subprocess.Popen | None = None
        self.state, self.error = "wait", ""
        self.checked, self.ms, self.last, self.card = 0, 0, 0.0, False
        self.loop = None
        self.saved_at = 0.0
        self.thread: threading.Thread | None = None
        self.counted = 0                    # minutes put into the database, so that an open page knows when to look again
        self.minute: dict | None = None     # the hit rate of the running minute, until it goes into the database
        self.recent: deque = deque()        # the same for every picture of the last minute, to be seen while filming
        self.view: dict | None = None       # the newest checked picture for the page "Agents", in memory only

    # state -------------------------------------------------------------------------
    @property
    def possible(self) -> str:
        """Empty if it can run, otherwise what is missing."""
        if not python():
            return "Auf diesem PC fehlt das Paket für das Training (PyTorch)."
        if not (models() / "yolo26x.pt").is_file():
            return "Das große Prüfmodell yolo26x.pt fehlt."
        return ""

    def info(self) -> dict:
        return {"on": self.on, "pictures": self.pictures, "possible": self.possible, "state": self.state if self.on or self.state == "error" else "off", "error": self.error,
                "checked": self.checked, "ms": self.ms, "last": self.last, "card": self.card, "t": time.time(), "picture_days": PICTURE_DAYS, "now": self.now(), "counted": self.counted}

    def now(self) -> dict | None:
        rows = [x for t, x in list(self.recent) if time.time() - t < 60]
        return quality.part(rows) if rows else None

    def note(self, force=False):
        """The state for the display in the terminal, at most every two seconds."""
        if force or time.time() - self.saved_at > 2:
            self.saved_at = time.time()
            try:
                STATE.write_text(json.dumps(self.info()), encoding="utf-8")
            except OSError:
                pass

    def set(self, on: bool | None = None, pictures: bool | None = None):
        if on is not None:
            self.on = on
            self.db.set_setting("watch", "1" if on else "0")
            self.state, self.error = "wait", ""
            if not on:
                self.stop()
        if pictures is not None:
            self.pictures = pictures
            self.db.set_setting("watch_pictures", "1" if pictures else "0")
        self.note(force=True)

    # work ----------------------------------------------------------------------------
    def offer(self, uid: int, session: str, jpeg: bytes, items: list, arms: list, exact: bool, how: dict | None = None):
        """Newest picture of a phone with the boxes it showed at that moment. Older ones that were not looked at yet are dropped.
        how: {eco: does it save energy, build: version of the app}, for the hit rate."""
        if not self.on or self.possible:
            return
        with self.lock:
            self.jobs[uid] = (time.time(), session, jpeg, items, arms, exact, how or {})
        if self.thread is None or not self.thread.is_alive():
            self.thread = threading.Thread(target=self.run, name="watch", daemon=True)
            self.thread.start()
        self.wake.set()

    def start(self) -> bool:
        self.state = "load"
        self.note(force=True)
        with open(config.DATA / "watch.log", "w", encoding="utf-8") as err:
            self.proc = subprocess.Popen([str(python()), str(HERE / "watchdog.py"), str(models())], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err,
                                         cwd=config.DATA, env={**os.environ, "PYTHONUTF8": "1", "YOLO_VERBOSE": "False", "YOLO_OFFLINE": "True"},
                                         creationflags=getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0))
        first = json.loads(self.proc.stdout.readline() or b"{}")
        self.card = first.get("card", False)
        return bool(first.get("ready"))

    def stop(self):
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            p.kill()

    def run(self):
        fails, idle = 0, 0
        while self.on:
            if not self.wake.wait(15):
                self.save()                 # nothing more comes for this minute
                idle += 15
                if idle >= IDLE:
                    break                   # nobody sends anything: free the graphics card
                continue
            idle = 0
            self.wake.clear()
            with self.lock:
                jobs, self.jobs = self.jobs, {}
            for uid, (t, session, jpeg, items, arms, exact, how) in jobs.items():
                try:
                    if self.proc is None and not self.start():
                        raise RuntimeError("Der Wächter ist beim Start abgebrochen")
                    self.state = "watch"
                    if time.time() - t > 3:
                        continue            # it took long to load; a newer picture is on its way
                    head = json.dumps({"uid": uid, "t": t, "items": items, "arms": arms, "exact": exact, "strict": strict(self.db.verdicts()), "picture": self.pictures}).encode()
                    self.proc.stdin.write(struct.pack(">I", len(head)) + head + struct.pack(">I", len(jpeg)) + jpeg)
                    self.proc.stdin.flush()
                    answer = json.loads(self.proc.stdout.readline())
                    self.checked, self.ms, self.last, fails = self.checked + 1, answer["ms"], time.time(), 0
                    self.count(session, t, answer, how)
                    self.hub.review.second(session, t, answer.get("big") or [])
                    if answer.get("size"):
                        self.view = {"t": t, "jpeg": jpeg, "w": answer["size"][0], "h": answer["size"][1], "items": items, "big": answer["big"], "found": [{k: v for k, v in f.items() if k != "jpeg"} for f in answer["found"]]}
                    for f in answer["found"]:
                        self.keep(uid, session, t, f)
                except (OSError, ValueError, RuntimeError, AttributeError) as e:
                    self.stop()
                    if not self.on:
                        break
                    fails += 1
                    log.warning("watchdog stopped (%s), see data/watch.log", e)
                    if fails >= 3:
                        self.on, self.state, self.error = False, "error", "Der Wächter ist dreimal abgestürzt. Einzelheiten stehen in server/data/watch.log."
                self.note()
            time.sleep(MIN_GAP)
        self.stop()
        self.save()
        self.view = None
        if self.state != "error":
            self.state = "wait"
        self.note(force=True)

    def count(self, session: str, t: float, answer: dict, how: dict):
        """Adds one picture to the hit rate of this minute."""
        if not answer.get("count"):
            return
        key = {"t": t // 60 * 60, "session": session, "eco": bool(how.get("eco")), "build": str(how.get("build") or "")[:12]}
        if self.minute is None or any(self.minute[k] != v for k, v in key.items()):
            self.save()
            self.minute = {**key, "n": 0, "light": 0., "sums": quality.empty()}
        m = self.minute
        m["light"], m["n"] = (m["light"] * m["n"] + answer["light"]) / (m["n"] + 1), m["n"] + 1
        quality.add(m["sums"], answer["count"])
        self.recent.append((time.time(), {"n": 1, "sums": answer["count"]}))
        while self.recent and time.time() - self.recent[0][0] > 60:
            self.recent.popleft()

    def save(self):
        m, self.minute = self.minute, None
        if m:
            self.counted += 1
            self.db.add_quality(m.pop("t"), m.pop("session"), {**m, "light": round(m["light"], 2)})
            self.report()

    def keep(self, uid: int, session: str, t: float, f: dict):
        picture, jpeg = None, f.pop("jpeg", None)
        if jpeg and self.pictures:
            PICTURES.mkdir(exist_ok=True)
            picture = f"{datetime.fromtimestamp(t):%Y%m%d-%H%M%S}-{f['kind']}-{int(t * 1000) % 1000:03d}.jpg"
            (PICTURES / picture).write_bytes(base64.b64decode(jpeg))
        row = self.db.add_mistake(session, t, f, picture)
        self.hub.review.note(session, "mistake", noted(row), t)
        text = sentence(f)
        log.info("FEHLER %s: %s (%s %%)", WORDS[f["kind"]], text, round(f["conf"] * 100))
        if self.loop:
            self.loop.call_soon_threadsafe(self.hub.broadcast, {"type": "mistake", "uid": uid, "mistake": describe(row)})
        self.report()

    def cleanup(self) -> int:
        """Pictures of mistakes stay for a few days only, and never more than PICTURES_MAX."""
        files = sorted(PICTURES.glob("*.jpg"), key=lambda p: p.stat().st_mtime) if PICTURES.is_dir() else []
        old = [p for k, p in enumerate(files) if time.time() - p.stat().st_mtime > PICTURE_DAYS * 86400 or k < len(files) - PICTURES_MAX]
        for p in old:
            p.unlink(missing_ok=True)
            self.db.forget_picture(p.name)
        return len(old)

    def report(self):
        a, b = time.time() - 7 * 86400, time.time() + 1
        try:
            REPORT.write_text(report(self.db.mistakes(a, b, 5000)) + quality.report(self.db.quality(a, b)) + self.hub.roads.report(a, b), encoding="utf-8")
        except OSError:
            pass


def noted(row: dict) -> dict:
    """One mistake as a mark in a recording (review.py)."""
    return {"mid": row["id"], "kind": row["kind"], "label": row["label"], "box": row.get("box"), "text": sentence(row)}


def describe(row: dict) -> dict:
    """One mistake for the control room."""
    return {**row, "title": WORDS.get(row["kind"], row["kind"]), "text": sentence(row)}


def size(m) -> str:
    h = m["px"][1]
    return "klein (weit weg)" if h < 80 else "mittel" if h < 220 else "groß (nah)"


def report(rows: list[dict]) -> str:
    """The short version in German: what goes wrong most, and under which conditions."""
    wrong = [m for m in rows if m["verdict"] == "wrong"]
    rows = [m for m in rows if m["verdict"] != "wrong"]
    out = [f"# Fehlerbericht des Wächters, Stand {datetime.now():%d.%m.%Y %H:%M}", "",
           f"Letzte 7 Tage: {len(rows)} Fehler, davon {sum(m['verdict'] == 'right' for m in rows)} von dir bestätigt. {len(wrong)} Meldungen hast du als falsch markiert, sie zählen nicht mit.",
           "Der Wächter ist eine zweite Meinung größerer Modelle und kann sich irren.", "",
           "| Was | Anzahl | Größe | Licht | Personen im Bild | Dauer (Mitte) |", "|---|---|---|---|---|---|"]
    groups = {}
    for m in rows:
        groups.setdefault((m["kind"], m["label"], m["was"]), []).append(m)
    top = lambda c: ", ".join(f"{k} {n}" for k, n in c.most_common(3))
    for (kind, *_), g in sorted(groups.items(), key=lambda x: -len(x[1])):
        crowd = Counter("viele (5+)" if m["people"] >= 5 else "wenige" for m in g)
        out.append(f"| {sentence(g[0])} | {len(g)} | {top(Counter(map(size, g)))} | {top(Counter(map(light, g)))} | {top(crowd)} | {sorted(m['seconds'] for m in g)[len(g) // 2]:.1f} s |")
    out += ["", "## Die letzten 40", ""]
    for m in rows[:40]:
        out.append(f"- {datetime.fromtimestamp(m['t']):%d.%m. %H:%M:%S} {sentence(m)} ({m['conf'] * 100:.0f} % sicher, {m['px'][0]}×{m['px'][1]} Punkte, {light(m)}"
                   + (", bestätigt" if m["verdict"] == "right" else "") + (f", Bild: mistakes/{m['picture']}" if m["picture"] else "") + ")")
    return "\n".join(out) + "\n"
