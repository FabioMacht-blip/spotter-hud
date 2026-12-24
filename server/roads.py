"""The street test ("Teststraßen"): a lasting test on public traffic cameras. Every minute one short clip or some single pictures go
through the phone's fast model and, as a second opinion, through the two big models of the watchdog (roads_eyes.py); the differences are noted.

- Two sources of open data take turns, no other webcams:
  London, the traffic cameras ("JamCams") of Transport for London: moving, but only 352x288 points. TfL wants everybody to register and to
  send their own key, so nothing is fetched there before the user has entered one and agreed to the terms.
  Finland, the road cameras of Fintraffic / digitraffic.fi (CC BY 4.0, no key): 1280x720 points, but a single picture every ten minutes.
- They are counted apart: what the phone's model misses in London is often the camera's fault, in Finland hardly ever.
- Clips and pictures are only looked at: the newest ones stay in memory until the next, with people and plates masked; what is kept are
  numbers and text. Only if the review place (review.py) is switched on for it, a masked one is kept now and then so that a person can say
  what is really there. Nobody is followed from one camera to another.
- Nobody has counted what is really there. What the big models suspect counts with the chance that it is real (roads_eyes.py, CHANCE); what
  they overlook, too, counts for nobody, so the shares are still a little too good, most of all in fog.
- It is a test, no training: nobody has marked what is really in these pictures, and a model must not learn from its own opinion. The one
  exception are pictures a person has finished in the review place, and there only those of the pile "learn".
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
STATIONS = "https://tie.digitraffic.fi/api/weathercam/v1/stations"
VIEWS = "https://weathercam.digitraffic.fi/"
NAMED = {"Digitraffic-User": "Spotter/street-test 1.0"}                  # Digitraffic wants to know the program, and no personal data
BATCH = 20                                  # single pictures at a time, each from another camera: many roads are empty
KEY = config.DATA / "tfl_key.txt"
STATE = config.DATA / "roads.json"          # for tools/agents.py
RUNNING = watch.HERE.parent / "training/nights/running"
SESSION = "road:"                           # marks the mistakes that come from here
EVERY = 60                                  # seconds from one clip to the next: the graphics card rests most of the time
LIST_AGE, OLD = 3600, 30 * 60               # the list is fetched once an hour; older clips are not "now"
BIGGEST = 6_000_000
NIGHT = (22, 7)                             # the PC stands in a home
HOW = 2                                     # the way of counting; rows of an older way would spoil the shares, so they are left out of them
NAMES = {"london": "London", "finland": "Finnland"}
SOURCE = {"london": {"text": "Powered by TfL Open Data. Contains OS data © Crown copyright and database rights 2016 and Geomni UK Map data © and database rights 2019.",
                     "url": "https://tfl.gov.uk/corporate/terms-and-conditions/transport-data-service"},
          "finland": {"text": "Quelle: Fintraffic / digitraffic.fi, Lizenz CC BY 4.0. Verändert: Personen und Kennzeichen verpixelt, Rahmen eingezeichnet.",
                      "url": "https://creativecommons.org/licenses/by/4.0/"}}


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


def clean_stations(raw) -> list[dict]:
    """Every view of the Finnish road cameras that delivers pictures: {id, place}. The address is built here, not taken from the list."""
    out = []
    for f in raw.get("features") if isinstance(raw, dict) and isinstance(raw.get("features"), list) else []:
        p = f.get("properties") if isinstance(f, dict) else None
        if not isinstance(p, dict) or p.get("collectionStatus") != "GATHERING" or not isinstance(p.get("presets"), list):
            continue
        name = re.sub(r"[^\w .-]", "", str(p.get("name", "")))[:60]            # "vt4_Oulu_Kello": main road 4, place
        road = re.fullmatch(r"[^\W\d_]*(\d+)_(.+)", name)
        place = f"Straße {road[1]}, {road[2]}" if road else name
        out += [{"id": v["id"], "place": place.replace("_", " ")} for v in p["presets"]
                if isinstance(v, dict) and v.get("inCollection") is True and re.fullmatch(r"C\d{7}", str(v.get("id", "")))]
    return out


class Roads:
    def __init__(self, hub, db):
        self.hub, self.db = hub, db
        self.agreed = db.setting("roads_terms", "")
        self.on = db.setting("roads", "0") == "1"
        self.use = set(db.setting("roads_use", "london finland").split()) & set(NAMES)
        self.state, self.error, self.why = "wait", "", ""
        self.cameras: dict[str, list[dict]] = {k: [] for k in NAMES}
        self.listed = {k: 0. for k in NAMES}
        self.turn = 0
        self.clips: dict[str, dict] = {}    # the newest one of each source, masked, in memory only
        self.place, self.want = "", None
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

    @property
    def active(self) -> list[str]:
        """The sources that take turns: London only with the user's own key and consent."""
        return [k for k in NAMES if k in self.use and (k != "london" or self.agreed and self.key)]

    def info(self) -> dict:
        return {"on": self.on, "possible": self.possible, "key": bool(self.agreed and self.key), "use": sorted(self.use), "active": self.active,
                "state": self.state if self.on or self.state == "error" else "off", "error": self.error,
                "why": self.why, "n": self.n, "ms": self.ms, "last": self.last, "t": time.time(), "every": EVERY, "place": self.place,
                "clips": {k: c["n"] for k, c in list(self.clips.items())}}

    def note(self):
        try:
            STATE.write_text(json.dumps(self.info()), encoding="utf-8")
        except OSError:
            pass

    def set_key(self, key: str):
        KEY.write_text(key, encoding="utf-8")
        self.agreed = f"{datetime.now():%Y-%m-%d}"
        self.db.set_setting("roads_terms", self.agreed)
        self.listed["london"], self.error = 0., ""

    def choose(self, src: str, on: bool):
        self.use = self.use | {src} if on else self.use - {src}
        if not on:
            self.clips.pop(src, None)
        self.db.set_setting("roads_use", " ".join(sorted(self.use)))
        self.note()

    def set(self, on: bool):
        self.on = on
        self.db.set_setting("roads", "1" if on else "0")
        self.state, self.error, self.why = "wait", "", ""
        self.begin() if on else self.wake.set()
        self.note()

    def begin(self):
        if self.on and (self.thread is None or not self.thread.is_alive()) and self.active and not self.possible:
            self.wake.clear()
            self.thread = threading.Thread(target=self.run, name="roads", daemon=True)
            self.thread.start()

    def skip(self, src: str | None = None):
        """The next camera, now; on request one of this source."""
        self.want = src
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

    def fetch(self, net: httpx.Client, src: str) -> tuple[list[dict], bytes | list[bytes]] | None:
        """What the next turn looks at: (cameras, a clip) or (cameras, their single pictures)."""
        if not self.cameras[src] or time.time() - self.listed[src] > LIST_AGE:
            self.cameras[src], self.listed[src] = self.listing(net, src), time.time()
            random.shuffle(self.cameras[src])
            if not self.cameras[src]:
                raise OSError(f"{NAMES[src]}: keine Kamera hat gerade ein Bild")
        if src == "london":
            cam = self.cameras[src].pop()
            clip = self.load(net, cam["url"])
            return ([cam], clip) if clip else None
        cams, self.cameras[src] = self.cameras[src][-BATCH:], self.cameras[src][:-BATCH]
        got = [(c, p) for c in cams if self.on and (p := self.load(net, f"{VIEWS}{c['id']}.jpg", NAMED))]
        return ([c for c, _ in got], [p for _, p in got]) if got else None

    def listing(self, net: httpx.Client, src: str) -> list[dict]:
        """The key goes to TfL's own address only and never into an error text."""
        r = net.get(LIST, params={"app_key": self.key}) if src == "london" else net.get(STATIONS, headers=NAMED)
        if src == "london" and r.status_code in (401, 403):
            raise Refused
        if r.status_code != 200:
            raise OSError(f"{NAMES[src]}: Liste der Kameras, Antwort {r.status_code}")
        return clean_list(r.json()) if src == "london" else clean_stations(r.json())

    def load(self, net: httpx.Client, url: str, headers=None) -> bytes | None:
        """One clip or picture, if it is there, fresh and not oversized."""
        body = b""
        with net.stream("GET", url, headers=headers) as r:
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
        return body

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

    def look(self, what: bytes | list[bytes]) -> dict:
        head = {"t": time.time(), "strict": watch.strict(self.db.verdicts(road=True))}
        if isinstance(what, list):
            head = json.dumps({**head, "stills": [len(p) for p in what]}).encode()
            self.proc.stdin.write(struct.pack(">I", len(head)) + head + b"".join(what))
        else:
            head = json.dumps(head).encode()
            self.proc.stdin.write(struct.pack(">I", len(head)) + head + struct.pack(">I", len(what)) + what)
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
                active = self.active
                if not active:
                    break
                src, self.want = self.want if self.want in active else active[self.turn % len(active)], None
                try:
                    got = self.fetch(net, src)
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
                            self.keep(src, got[0], answer)
                            self.turn = active.index(src) + 1
                except Refused:
                    self.error = "TfL nimmt den Schlüssel nicht an. Bitte prüfe ihn und gib ihn neu ein."
                    forget()                            # the control room asks for a new one
                    self.clips.pop("london", None)
                    pause = 2
                    if not self.active:                 # without London, Finland goes on alone
                        self.on, self.state = False, "error"
                        self.db.set_setting("roads", "0")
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
                        self.turn = active.index(src) + 1                   # the other source may be there
                        self.why = f"{NAMES[src]} ist gerade nicht erreichbar" if isinstance(e, httpx.HTTPError) else text
                        self.state, pause = ("offline", 120) if len(active) == 1 else (self.state, EVERY)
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
        self.clips.clear()
        self.place = ""
        self.note()

    def keep(self, src: str, cams: list[dict], a: dict):
        """Numbers and text go into the database, the masked pictures stay in memory until the next ones."""
        t, still, frames = time.time(), src == "finland", a["frames"]
        cam = lambda f: cams[frames[f["at"]]["n"]] if still else cams[0]
        rows = [self.db.add_mistake(SESSION + cam(f)["id"], t, {**f, "place": cam(f)["place"], "src": src}, None) for f in a["found"]]
        self.hub.review.guarded(self.hub.review.road, src, cams, a, rows)
        for r in rows:
            log.info("TESTSTRASSE %s: %s", r["place"], watch.sentence(r))
        row = lambda sums, big, light, n, found: {"src": src, "how": HOW, "n": n, "sums": sums, "big": big, "light": light, "found": found, "model": model().name}
        if still:
            by, at = {}, [f["at"] for f in a["found"]]
            for k, f in enumerate(frames):
                by.setdefault(watch.light(f), []).append((f, at.count(k)))
            for group in by.values():           # one row for each sort of light, not for each picture
                self.db.add_road(t, src, "", row(add(f["sums"] for f, _ in group), add(f["big"] for f, _ in group), round(sum(f["light"] for f, _ in group) / len(group), 2),
                                                 len(group), sum(n for _, n in group)))
            shows = [k for k, f in enumerate(frames) if f["shown"] or f["missed"]] or [0]                # empty roads are counted, but not shown
            clip = {"place": f"{len(frames)} Kameras in Finnland", "fps": 0, "size": frames[0]["size"], "sums": add(f["sums"] for f in frames), "big": add(f["big"] for f in frames),
                    "light": None, "pics": len(frames), "frames": [{**{x: frames[k][x] for x in ("jpeg", "shown", "missed", "size")}, "place": cams[frames[k]["n"]]["place"]} for k in shows]}
        else:
            self.db.add_road(t, cams[0]["id"], cams[0]["place"], row(a["sums"], a["big"], a["light"], 1, len(rows)))
            shows, clip = range(len(frames)), {"place": cams[0]["place"], **{x: a[x] for x in ("fps", "size", "frames", "sums", "big", "light")}, "pics": 1}
        shows = list(shows)
        self.n, self.ms, self.last = self.n + 1, a["ms"], t
        self.place = clip["place"]
        self.clips[src] = {"n": self.n, "t": t, "src": src, **clip, "found": [{**watch.describe(r), "at": shows.index(f["at"]) if f["at"] in shows else 0} for r, f in zip(rows, a["found"])]}
        if self.hub.watch.loop:
            self.hub.watch.loop.call_soon_threadsafe(self.hub.broadcast, {"type": "road", "n": self.n})
        self.hub.watch.report()


    def report(self, a: float, b: float) -> str:
        return report(self.db.roads(a, b), self.db.mistakes(a, b, 5000, road=True))


def forget():
    """Deletes the key. Windows refuses that for a moment while somebody reads the file, and the control room reads it every second."""
    for _ in range(40):
        try:
            return KEY.unlink(missing_ok=True)
        except PermissionError:
            time.sleep(.05)
    log.warning("street test: the key could not be deleted")


def add(sums) -> dict:
    """[was there, the phone had it] of several pictures together."""
    sums = list(sums)
    return {k: [round(sum(s[k][i] for s in sums), 2) for i in (0, 1)] for k in ("vehicle", "person")}


def share(rows: list[dict], kind: str, field="sums") -> list[int]:
    """[found by the phone's model, probably there]."""
    return add(r[field] for r in rows)[kind][::-1]


def summary(rows: list[dict]) -> dict:
    """What the control room draws: today, and for each source the last days, by size and by light."""
    day = lambda r: f"{datetime.fromtimestamp(r['t']):%Y-%m-%d}"
    today = f"{datetime.now():%Y-%m-%d}"

    def part(rs):
        new = [r for r in rs if r.get("how") == HOW]
        big, every = share(new, "vehicle", "big"), share(new, "vehicle")
        return {"vehicle": every, "person": share(new, "person"), "large": big, "small": [round(a - b, 2) for a, b in zip(every, big)],
                "clips": sum(r.get("n", 1) for r in rs), "found": sum(r["found"] for r in rs)}

    out = {"today": part([r for r in rows if day(r) == today]), "sources": []}
    for src, name in NAMES.items():
        mine, days, lights = [r for r in rows if r.get("src", "london") == src], {}, {}
        for r in mine:
            days.setdefault(day(r), []).append(r)
            lights.setdefault(watch.light(r), []).append(r)
        if any(r.get("how") == HOW for r in mine):
            out["sources"].append({"src": src, "name": name, "today": part(days.get(today, [])), "all": part(mine),
                                   "days": [{"day": d, **part(rs)} for d, rs in sorted(days.items())][-14:],
                                   "light": [{"light": k, **part(lights[k])} for k in ("hell", "dämmrig", "dunkel") if k in lights]})
    return out


def report(rows: list[dict], mistakes: list[dict]) -> str:
    """The part of the street test in the report on mistakes."""
    if not rows:
        return ""
    p = lambda v: f"{100 * v[0] / v[1]:.0f} % von {v[1]:.0f}" if v[1] >= .5 else "-"
    line = lambda name, d: f"| {name} | {d['clips']} | {p(d['large'])} | {p(d['small'])} | {p(d['vehicle'])} | {p(d['person'])} | {d['found']} |"
    out = ["", "# Teststraßen (öffentliche Verkehrskameras), letzte 7 Tage", "",
           "Geschätzter Anteil der Fahrzeuge und Personen, die das schnelle Modell des iPhones gefunden hat. Was die beiden großen Modelle vermuten, zählt mit der Wahrscheinlichkeit, dass es stimmt.",
           "Was auch sie übersehen, fehlt in der Rechnung: In Wirklichkeit ist der Anteil eher noch kleiner, vor allem bei Nebel und Bewegung.",
           "Große Fahrzeuge sind im Kamerabild mindestens 40 Punkte hoch: Was dort fehlt, liegt eher am Modell, bei den kleinen in London eher an der Kamera.",
           "Nur ein Test: nicht zum Trainieren verwenden, niemand hat eingetragen, was wirklich zu sehen ist."]
    for s in summary(rows)["sources"]:
        what = "Clips" if s["src"] == "london" else "Bilder"
        out += ["", f"## {s['name']} ({'Clips mit 352 × 288 Punkten' if s['src'] == 'london' else 'Einzelbilder mit 1280 × 720 Punkten'})", "",
                f"| Wann | {what} | große Fahrzeuge | kleine Fahrzeuge | alle Fahrzeuge | Personen | notierte Fehler |", "|---|---|---|---|---|---|---|"]
        out += [line(f"{d['day'][8:]}.{d['day'][5:7]}.", d) for d in s["days"]] + [line(f"Licht: {d['light']}", d) for d in s["light"]]
    kinds = {}
    for m in mistakes:
        if m["verdict"] != "wrong":
            kinds.setdefault((watch.sentence(m), NAMES[m.get("src", "london")]), []).append(m)
    out += ["", "## Was notiert wurde", "", "| Notiert | Wo | Anzahl | Größe | Licht |", "|---|---|---|---|---|"]
    for (text, where), g in sorted(kinds.items(), key=lambda x: -len(x[1]))[:12]:
        heights = sorted(m["px"][1] for m in g)
        lights = {k: sum(watch.light(m) == k for m in g) for k in ("hell", "dämmrig", "dunkel")}
        out.append(f"| {text} | {where} | {len(g)} | Mitte {heights[len(g) // 2]} Punkte hoch | {', '.join(f'{k} {n}' for k, n in lights.items() if n)} |")
    return "\n".join(out) + "\n"
