"""Small made-up cases for the street test (server/roads.py, server/roads_eyes.py), without models, network or key.   python tools/roads/cases.py"""
import json
import logging
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server"))
import config
folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
config.DATA = Path(folder.name)
import httpx
import roads
import roads_eyes as eyes
import watch
from db import DB

roads.KEY, roads.STATE, watch.REPORT = config.DATA / "key.txt", config.DATA / "roads.json", config.DATA / "report.md"
SECRET, GOOD = "s3cret" * 5, roads.CLIPS + "00001.01234.mp4"
bad = []


def check(name, got, want=True):
    if got != want:
        bad.append(name)
        print("WRONG", name, "- got", got, "instead of", want)


def camera(url=GOOD, cam="JamCams_00001.01234", available="true", name="A1 <b>Road</b>"):
    return {"id": cam, "commonName": name, "additionalProperties": [{"key": "available", "value": available}, {"key": "videoUrl", "value": url}]}


# the list of cameras
ids = lambda *c: [x["id"] for x in roads.clean_list(list(c))]
check("a camera is taken", ids(camera()), ["JamCams_00001.01234"])
check("clips from elsewhere are not", ids(camera("https://example.org/00001.mp4"), camera(GOOD.replace("https", "http")), camera(roads.CLIPS + "x.exe")), [])
check("nor cameras without a picture or with a strange name", ids(camera(available="false"), camera(cam="../../x")), [])
check("nonsense instead of a list", roads.clean_list({"message": "no"}) + roads.clean_list([None, {}, {"additionalProperties": 3}]), [])
check("no markup in names", roads.clean_list([camera()])[0]["place"], "A1 bRoad/b")
def station(cam="C0150301", status="GATHERING", on=True, name="vt4_Oulu_<b>Kello"):
    return {"properties": {"name": name, "collectionStatus": status, "presets": [{"id": cam, "inCollection": on}]}}


views = lambda *s: roads.clean_stations({"features": list(s)})
check("a Finnish view with a readable name", views(station()), [{"id": "C0150301", "place": "Straße 4, Oulu bKello"}])
check("no views that are off, and no strange ids", views(station(status="REMOVED"), station(on=False), station("../../x"), station("C015030")), [])
check("nonsense instead of stations", roads.clean_stations([1]) + roads.clean_stations({"features": [None, {}, {"properties": {"presets": 3, "collectionStatus": "GATHERING"}}]}), [])

# the phone in outline: shown after three finds, coasts for a moment, one frame per thing
car = lambda x, c=.6, l="car": (l, c, (x, .4, .2, .2))
def walk(*steps):
    p = eyes.Phone()
    return [[i["label"] for i in p.step(s, n / eyes.FPS)] for n, s in enumerate(steps)]
check("shown after three finds", walk(*[[car(.1 + .01 * n)] for n in range(4)]), [[], [], ["car"], ["car"]])
check("one miss does not matter", walk(*[[car(.1)]] * 3, [], [car(.1)])[2:], [["car"]] * 3)
check("gone after the coasting", walk(*[[car(.1)]] * 3, *[[]] * 5)[-1], [])
check("too unsure to be shown", walk(*[[car(.1, .32)]] * 6)[-1], [])
check("car and truck at the same place are one thing", walk(*[[car(.1), car(.1, .5, "truck")]] * 5)[-1], ["car"])
check("a frame that lost its car does not stay beside the new one", walk(*[[car(.1)]] * 3, *[[car(.19, .6)]] * 3)[-1], ["car"])
check("two cars are two", walk(*[[car(.1), car(.6)]] * 5)[-1], ["car", "car"])

# what counts as "there": both big models, sure enough, large enough
both = lambda a, b: len(eyes.there([[a], [b]], 352, 288))
check("both see it", both(car(.1), car(.12)), 1)
check("only one sees it", both(car(.1), car(.7)), 0)
check("one is unsure", both(car(.1), car(.1, .4)), 0)
check("too small", both(("car", .9, (.1, .1, .02, .02)), ("car", .9, (.1, .1, .02, .02))), 0)

check("a single picture: sure finds only, each once", [i["label"] for i in eyes.glance([car(.1), car(.11, .5), car(.6, .3), ("bench", .9, (.4, .4, .1, .1)), ("person", .7, (.8, .2, .1, .3))])], ["person", "car"])
sums, big = eyes.tally(), eyes.tally()
eyes.count(sums, big, "car", 30, True)
eyes.count(sums, big, "car", 90, False)
check("small and large are counted apart", (sums["vehicle"], big["vehicle"]), ([2, 1], [1, 0]))

# nobody knows the truth: what the big models suspect counts with its chance
eyes.CHANCE = {k: {s: (0., .5, .5) for s in ("car", "person")} for k in ("sharp", "small")}
sus = lambda *judges: [(s, round(p, 2)) for s, _, _, p in eyes.suspects(list(judges), 352, 288)]
check("both are sure: nearly a whole car", sus([car(.1, .95)], [car(.11, .95)]), [("car", .95)])
check("one is sure, the other sees nothing", sus([car(.1, .9)], []), [("car", .34)])
check("two cars are two, parts of one are not", len(sus([car(.1), car(.6), ("car", .5, (.12, .42, .08, .08))], [car(.1)])), 2)
check("too small or too unsure", sus([("car", .9, (.1, .1, .02, .02)), car(.1, .05)], []), [])
sums, big = eyes.tally(), eyes.tally()
check("the empty road is no vehicle and hides none", len(sus([("train", .9, (0., 0., .96, 1.)), car(.1, .8)], [("train", .9, (0., 0., .96, 1.))])), 1)
lost = eyes.judge([[car(.1, .95), car(.6, .9)], [car(.1, .95)]], [], 352, 288, sums, big)
check("counted with the chance, and nothing found", (sums["vehicle"], [m["sure"] for m in lost]), ([1.292, 0], [True, False]))
eyes.judge([[car(.1, .95)], [car(.1, .95)]], [{"label": "truck", "box": (.1, .4, .2, .2)}], 352, 288, sums, big)
check("found by the phone", sums["vehicle"], [2.242, .95])

m = lambda x, l="car": {"label": l, "box": [x, .4, .2, .2], "sure": True}
check("halfway between two looks", [i["box"][0] for i in eyes.between([m(.1)], [m(.2), m(.8)], .5)], [.15])
check("gone in the next look: no frame that stays behind", eyes.between([m(.1)], [m(.9)], .5) + eyes.between([m(.1)], [m(.1, "person")], .5), [])


class Seen:                             # a car drives to the right; the big models see it, the phone's model does not
    plates, n = None, -1
    def _run(self, *a): self.n += 1; return []
    def look(self, pic, size=None): return [[car(.1 + .02 * self.n, .95)]] * 2


import numpy as np
sys.modules.setdefault("cv2", types.SimpleNamespace(cvtColor=lambda p, how: p[..., 0], COLOR_BGR2GRAY=0, Laplacian=lambda g, how: g.astype(float), CV_32F=0,      # a stand-in, if it is not there
                                                    IMWRITE_JPEG_QUALITY=1, imencode=lambda kind, p, how: (True, np.zeros(4, np.uint8))))
film = eyes.study(Seen(), None, [np.full((288, 352, 3), 90, np.uint8)] * 20, 1000., {})
check("the first second is not shown, nothing can be framed there yet", len(film["frames"]), 20 - eyes.FPS)
check("the frame drives along with the car", [round(f["missed"][0]["box"][0], 2) for f in film["frames"][:4]], [.2, .22, .24, .26])
check("the mistake is written down once and leads to its picture", ([f["kind"] for f in film["found"]], 0 <= film["found"][0]["at"] < 15), (["missed"], True))

missed = [{"label": "car", "box": [.1, .4, .2, .2]}]
check("found since the last look: not missed any more", eyes.still(missed, [{"label": "truck", "box": [.11, .4, .2, .2]}]), [])
check("found elsewhere: still missed", eyes.still(missed, [{"label": "car", "box": [.7, .4, .2, .2]}]), missed)


# the loop: a stand-in for the network and for the process with the models
class Net:
    code, text = 200, json.dumps([camera(), camera(), camera(), camera()])
    asked, told = [], []

    def __init__(self, **k): self.headers = {}
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def get(self, url, params=None, headers=None):
        Net.asked.append((url, params))
        Net.told.append((url, headers))
        if url == roads.STATIONS:
            return httpx.Response(200, text=json.dumps({"features": [station(f"C01503{n:02d}") for n in range(50)]}))
        if Net.code == 0:
            raise httpx.ConnectError(f"cannot reach {url}?app_key={params['app_key']}")
        return httpx.Response(Net.code, text=Net.text)
    def stream(self, how, url, headers=None):
        Net.asked.append((url, None))
        Net.told.append((url, headers))
        r = httpx.Response(200, content=b"clip")
        return Stream(r)


class Stream:
    def __init__(self, r): self.r = r
    def __enter__(self): return self.r
    def __exit__(self, *a): return False


class Proc:
    def poll(self): return None
    def kill(self): pass
    def wait(self, t): pass


lines = []
class Keep(logging.Handler):
    def emit(self, r): lines.append(r.getMessage())
roads.log.addHandler(Keep()); roads.log.setLevel(logging.INFO); roads.log.propagate = False
FOUND = {"kind": "missed", "label": "car", "was": "", "box": [.1, .1, .2, .2], "conf": .8, "seconds": 1., "px": [70, 58], "light": .1, "sharp": 5, "people": 0, "cars": 1, "at": 9}
ANSWER = {"frames": [{"jpeg": "", "missed": [], "shown": []}], "fps": 5, "size": [352, 288], "found": [FOUND], "sums": {"vehicle": [10, 7], "person": [0, 0]}, "big": {"vehicle": [4, 4], "person": [0, 0]},
          "light": .1, "ms": 5, "seconds": 9.}
VIEW = {"jpeg": "", "size": [1280, 720], "big": {"vehicle": [1, 1], "person": [0, 0]}}
STILLS = {"ms": 5, "found": [{**FOUND, "seconds": None, "at": 1}],          # the second picture of three; the first and the last are empty roads
          "frames": [{**VIEW, "n": 0, "missed": [], "shown": [], "light": .1, "sums": {"vehicle": [0, 0], "person": [0, 0]}, "big": {"vehicle": [0, 0], "person": [0, 0]}},
                     {**VIEW, "n": 2, "missed": [{"label": "car", "box": [.1, .1, .2, .2]}], "shown": [], "light": .5, "sums": {"vehicle": [2, 1], "person": [0, 0]}},
                     {**VIEW, "n": 3, "missed": [], "shown": [], "light": .5, "sums": {"vehicle": [0, 0], "person": [0, 0]}, "big": {"vehicle": [0, 0], "person": [0, 0]}}]}
roads.httpx = types.SimpleNamespace(Client=Net, HTTPError=httpx.HTTPError)
roads.model, roads.training = lambda: Path("yolo26s.pt"), lambda: False
roads.NIGHT = (24, 0)


given = []          # what the review place was offered


def room(name, use="london"):
    db = DB(config.DATA / f"{name}.db")
    db.set_setting("roads_use", use)
    hub = types.SimpleNamespace(watch=types.SimpleNamespace(possible="", on=False, last=0, loop=None, report=lambda: None), broadcast=lambda m: None,
                                review=types.SimpleNamespace(road=lambda src, cams, a, rows: given.append((src, len(rows))), guarded=lambda what, *args: what(*args)))
    r = roads.Roads(hub, db)
    def start():
        r.proc = Proc()
        return True
    r.start, r.look = start, lambda what: json.loads(json.dumps(STILLS if isinstance(what, list) else ANSWER))
    return r, db


def until(ok, seconds=4):
    end = time.time() + seconds
    while not ok() and time.time() < end:
        time.sleep(.02)
    return ok()


r, db = room("a")
r.set(True); time.sleep(.2)
check("nothing is fetched without a key and consent", (Net.asked, r.thread), ([], None))
r.set(False); r.set_key(SECRET); r.set(True)
check("a clip is judged and kept", until(lambda: r.n == 1 and len(db.roads(0, 9e9)) == 1))
check("numbers in the database", (db.roads(0, 9e9)[0]["sums"]["vehicle"], len(db.mistakes(0, 9e9, road=True)), len(db.mistakes(0, 9e9))), ([10, 7], 1, 0))
check("the review place is offered the clip", [x[0] for x in given], ["london"])
check("the clip itself is not", b"jpeg" in (config.DATA / "a.db").read_bytes(), False)
check("the key goes to TfL's list only", [p for u, p in Net.asked if u != roads.LIST and p], [])
r.skip(); check("the next camera on demand", until(lambda: r.n == 2))
r.set(False); check("off is off, and the pictures are gone", until(lambda: not r.thread.is_alive()) and r.clips == {})
check("the report has a part of its own", "70 % von 20" in r.report(0, 9e9) and "100 % von 8" in r.report(0, 9e9) and "nicht zum Trainieren" in r.report(0, 9e9))
db.judge_mistake(db.mistakes(0, 9e9, road=True)[0]["id"], "wrong")
check("answers here do not change the watchdog of the phone", (db.verdicts(), db.verdicts(road=True)), ([], [("missed", 0, 1)]))

Net.code = 401; r, _ = room("b"); r.set_key(SECRET); r.set(True)
check("a refused key stops it with a clear word", until(lambda: r.state == "error") and "Schlüssel" in r.error and not r.on and not r.info()["key"])
roads.KEY.write_text(SECRET)
with open(roads.KEY) as f:                                                  # somebody is reading the file: Windows does not let it be deleted
    threading.Timer(.2, f.close).start()
    roads.forget()
check("the key can be deleted although somebody reads it", roads.KEY.exists(), False)
Net.code = 0; r, _ = room("c"); r.set_key(SECRET); r.set(True)
check("no network: it waits", until(lambda: r.state == "offline") and r.on); r.set(False)
Net.code = 200; roads.training = lambda: True; Net.asked.clear(); r, _ = room("d"); r.set_key(SECRET); r.set(True)
check("it rests while a training runs", until(lambda: r.state == "rest") and Net.asked == [] and "Training" in r.why); r.set(False)
roads.training = lambda: False; roads.NIGHT = (0, 24); r, _ = room("e"); r.set_key(SECRET); r.set(True)
check("it rests at night", until(lambda: r.state == "rest") and "Nachtruhe" in r.why)
r.set(False)
Net.code, roads.NIGHT = 200, (24, 0)
Net.asked.clear(); Net.told.clear(); r, db = room("f", "london finland"); roads.KEY.unlink(missing_ok=True); r.set(True)
check("Finland needs no key", until(lambda: r.n == 1) and r.info()["active"] == ["finland"] and not any(u == roads.LIST for u, _ in Net.asked))
check("twenty pictures from Finland's own address, with the program's name", (sum(u.startswith(roads.VIEWS + "C01503") for u, _ in Net.told), [h for u, h in Net.told if h != roads.NAMED]), (roads.BATCH, []))
rows = db.roads(0, 9e9)
check("one row for each sort of light", sorted((x["light"], x["n"], x["found"]) for x in rows), [(.1, 1, 0), (.5, 2, 1)])
check("only roads with something on them are shown, and the find leads to its picture", (lambda c: (len(c["frames"]), c["found"][0]["at"], c["found"][0]["place"], c["pics"]))(r.clips["finland"]), (1, 0, "Straße 4, Oulu bKello", 3))
r.set_key(SECRET)
check("with a key both take turns", until(lambda: "london" in r.clips or r.skip()) and "finland" in r.clips)
k = r.clips["finland"]["n"]
r.skip("finland")
check("the next camera of the source that was asked for", until(lambda: r.clips["finland"]["n"] > k) and r.n == r.clips["finland"]["n"])
r.set(False)
until(lambda: not r.thread.is_alive())
rows = db.roads(0, 9e9)
one = next(x for x in rows if x.get("src") == "london")
s = {x["src"]: x["all"] for x in roads.summary([x for x in rows if x["src"] == "finland"][:2] + [one])["sources"]}
check("counted apart, by source and by size", (s["london"]["vehicle"], s["london"]["large"], s["london"]["small"], s["finland"]["vehicle"], s["finland"]["clips"]), ([7, 10], [4, 4], [3, 6], [1, 2], 3))
old = {"t": time.time(), "sums": {"vehicle": [5, 4], "person": [0, 0]}, "light": .3, "found": 0}
check("rows of the first, too friendly way of counting do not spoil the shares", ([(x["all"]["vehicle"], x["all"]["clips"]) for x in roads.summary([old, one])["sources"]], roads.summary([old])["sources"], roads.summary([old])["today"]["clips"]),
      ([([7, 10], 2)], [], 1))
check("the key never goes to Finland", [u for u, p in Net.asked if p and u != roads.LIST] + [h for _, h in Net.told if h and SECRET in str(h)], [])
Net.code = 401; r, db = room("g", "london finland"); r.set_key(SECRET); r.set(True)
check("a refused key: Finland goes on alone", until(lambda: r.n == 0 and "Schlüssel" in r.error, 2) and (r.skip() or until(lambda: r.n >= 1)) and r.on and r.info()["active"] == ["finland"]); r.set(False)
Net.code = 0; r, db = room("h", "london finland"); r.set_key(SECRET); r.set(True)
check("London cannot be reached: Finland is next", until(lambda: "London" in r.why) and (r.skip() or until(lambda: r.n == 1)) and list(r.clips) == ["finland"]); r.set(False)
Net.code = 200
r.clips["london"] = {"n": 1}
r.choose("london", False)
check("a source can be left out, and stays out", (r.active, roads.Roads(r.hub, db).active, "london" in r.clips), (["finland"], ["finland"], False))
check("the key is in no line of the log and in no state", [x for x in lines + [json.dumps(r.info()), roads.STATE.read_text(encoding="utf-8")] if SECRET in x], [])

print("all cases right" if not bad else f"{len(bad)} cases wrong")
sys.exit(bool(bad))
