"""Small made-up cases for the street test (server/roads.py, server/roads_eyes.py), without models, network or key.   python tools/roads/cases.py"""
import json
import logging
import sys
import tempfile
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

missed = [{"label": "car", "box": [.1, .4, .2, .2]}]
check("found since the last look: not missed any more", eyes.still(missed, [{"label": "truck", "box": [.11, .4, .2, .2]}]), [])
check("found elsewhere: still missed", eyes.still(missed, [{"label": "car", "box": [.7, .4, .2, .2]}]), missed)


# the loop: a stand-in for the network and for the process with the models
class Net:
    code, text = 200, json.dumps([camera(), camera(), camera(), camera()])
    asked = []

    def __init__(self, **k): self.headers = {}
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def get(self, url, params=None):
        Net.asked.append((url, params))
        if Net.code == 0:
            raise httpx.ConnectError(f"cannot reach {url}?app_key={params['app_key']}")
        return httpx.Response(Net.code, text=Net.text)
    def stream(self, how, url):
        Net.asked.append((url, None))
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
ANSWER = {"frames": [{"jpeg": "", "missed": [], "shown": []}], "fps": 5, "size": [352, 288], "found": [FOUND], "sums": {"vehicle": [10, 7], "person": [0, 0]}, "light": .1, "ms": 5, "seconds": 9.}
roads.httpx = types.SimpleNamespace(Client=Net, HTTPError=httpx.HTTPError)
roads.model, roads.training = lambda: Path("yolo26s.pt"), lambda: False
roads.NIGHT = (24, 0)


def room(name):
    db = DB(config.DATA / f"{name}.db")
    hub = types.SimpleNamespace(watch=types.SimpleNamespace(possible="", on=False, last=0, loop=None, report=lambda: None), broadcast=lambda m: None)
    r = roads.Roads(hub, db)
    def start():
        r.proc = Proc()
        return True
    r.start, r.look = start, lambda video: json.loads(json.dumps(ANSWER))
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
check("the clip itself is not", b"jpeg" in (config.DATA / "a.db").read_bytes(), False)
check("the key goes to TfL's list only", [p for u, p in Net.asked if u != roads.LIST and p], [])
r.skip(); check("the next camera on demand", until(lambda: r.n == 2))
r.set(False); check("off is off, and the pictures are gone", until(lambda: not r.thread.is_alive()) and r.clip is None)
check("the report has a part of its own", "70 % von 20" in r.report(0, 9e9) and "nicht zum Trainieren" in r.report(0, 9e9))
db.judge_mistake(db.mistakes(0, 9e9, road=True)[0]["id"], "wrong")
check("answers here do not change the watchdog of the phone", (db.verdicts(), db.verdicts(road=True)), ([], [("missed", 0, 1)]))

Net.code = 401; r, _ = room("b"); r.set_key(SECRET); r.set(True)
check("a refused key stops it with a clear word", until(lambda: r.state == "error") and "Schlüssel" in r.error and not r.on and not r.info()["ready"])
Net.code = 0; r, _ = room("c"); r.set_key(SECRET); r.set(True)
check("no network: it waits", until(lambda: r.state == "offline") and r.on); r.set(False)
Net.code = 200; roads.training = lambda: True; Net.asked.clear(); r, _ = room("d"); r.set_key(SECRET); r.set(True)
check("it rests while a training runs", until(lambda: r.state == "rest") and Net.asked == [] and "Training" in r.why); r.set(False)
roads.training = lambda: False; roads.NIGHT = (0, 24); r, _ = room("e"); r.set_key(SECRET); r.set(True)
check("it rests at night", until(lambda: r.state == "rest") and "Nachtruhe" in r.why)
r.set(False)
check("the key is in no line of the log and in no state", [x for x in lines + [json.dumps(r.info()), roads.STATE.read_text(encoding="utf-8")] if SECRET in x], [])

print("all cases right" if not bad else f"{len(bad)} cases wrong")
sys.exit(bool(bad))
