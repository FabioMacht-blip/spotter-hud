"""Made-up situations for the page "Agents" (server/crew.py), without any model, server or training.   python tools/agents_cases.py"""
import json, os, sys, tempfile, time
from pathlib import Path
from types import SimpleNamespace as N
os.environ["SPOTTER_TOKEN"] = "x"; sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import crew, roads
T = Path(tempfile.mkdtemp()); crew.NIGHTS, crew.SHOW = T, T / "show"
lock = [False]; roads.training = lambda: lock[0]
crew.next_training = lambda: "24.12.2026 10:00"
hub = N(watch=N(info=lambda: W, view=None), roads=N(info=lambda: R, clips={}))
W = {"on": False, "last": 0, "error": "", "possible": "", "state": "off", "ms": 0, "checked": 0}
R = {"on": False, "state": "off", "error": "", "possible": "", "why": "", "place": "", "n": 0}
ok = []
def check(name, good): ok.append(bool(good)); print("ok  " if good else "BAD ", name)
v = crew.view(hub); a = {x["id"]: x for x in v["agents"]}
check("nothing there yet", all(x["state"] == "sleep" for x in a.values()) and a["weapons"]["text"] is None and not crew.SHOW.exists())
(crew.SHOW / "weapons").mkdir(parents=True)
def put(**d):
    f = crew.SHOW / "weapons.json"; f.write_text(json.dumps({"t": time.time(), "step": "learn", "text": "Lernt", "n": 1, "of": 2, "seen": 5.5, "views": [{"jpeg": "abc"}], **d}))
    os.utime(f, (time.time() + len(ok), time.time() + len(ok))); crew._cache.pop("lock", None)
    return crew.learner("weapons")["state"]
check("works", put() == "work")
check("rests for a game", put(rests="Pause") == "rest")
check("done", put(step="done") == "sleep")
check("failed", put(step="failed") == "failed")
check("silent for ten minutes, training still runs", (lock.__setitem__(0, True), put(t=time.time() - 600))[1] == "work")
check("silent for ten minutes, window closed", (lock.__setitem__(0, False), put(t=time.time() - 600))[1] == "failed")
check("silent for two hours although another one trains", (lock.__setitem__(0, True), put(t=time.time() - 7200))[1] == "failed")
crew.view(hub); check("tells the training that somebody watches", (crew.SHOW / "watched").exists())
check("status carries no pictures", "jpeg" not in json.dumps(crew.view(hub)))
(crew.SHOW / "weapons/123.json").write_text('{"seen": 123, "views": [], "text": "x", "step": "learn"}'); (crew.SHOW / "weapons/124.new").write_text("{")
check("kept moments", crew.learner("weapons")["kept"] == [123] and crew.moment(hub, "weapons", 123)["seen"] == 123)
check("unknown names and moments give nothing", crew.moment(hub, "../weapons") is None and crew.moment(hub, "weapons", 999) is None and crew.moment(hub, "watch") is None and crew.moment(hub, "roads") is None)
(crew.SHOW / "faces.json").write_text("{half"); check("a half-written file does no harm", crew.learner("faces")["state"] == "sleep")
hub.watch.view = {"t": 9., "jpeg": b"\xff\xd8", "w": 540, "h": 960, "items": [{"label": "person", "conf": .8, "box": [0, 0, .1, .2]}], "big": [["car", .9, .1, .1, .2, .2]],
                  "found": [{"kind": "missed", "label": "car", "was": "", "conf": .9, "box": [.1, .1, .2, .2]}]}
(crew.SHOW / "faces.json").write_text(json.dumps({"seen": 5, "step": "learn", "text": "B", "views": [], "part": ["search", "A"]})); m = crew.moment(hub, "faces")
check("a picture keeps the part of the work it comes from", (m["step"], m["text"]) == ("search", "A"))
m = crew.moment(hub, "watch"); check("watchdog", [b[0] for b in m["views"][0]["boxes"]] == ["mark", "right", "missed"] and m["views"][0]["boxes"][2][1] == "Pkw nicht erkannt" and json.dumps(m))
W.update(on=True, last=time.time(), state="watch", ms=90); check("watchdog works", crew.guard(hub)["state"] == "work")
W.update(last=0, state="wait"); check("watchdog waits", crew.guard(hub)["state"] == "sleep" and "Wartet" in crew.guard(hub)["text"])
f = {"jpeg": "x", "shown": [{"id": 1, "kind": "vehicle", "label": "car", "conf": .5, "box": [0, 0, 1, 1]}], "missed": [{"label": "bus", "sure": True, "box": [0, 0, 1, 1]}, {"label": "bus", "sure": False, "box": [0, 0, 1, 1]}]}
hub.roads.clips = {"london": {"n": 3, "t": 1, "src": "london", "size": [352, 288], "place": "A Street", "frames": [f, f]}, "finland": {"n": 4, "t": 2, "src": "finland", "size": [1280, 720], "place": "20 Kameras", "frames": [{**f, "size": [1280, 720], "place": "Road 4"}]}}
m = crew.moment(hub, "roads"); check("street test, the newest one", m["views"][0]["title"] == "Road 4" and [b[0] for b in m["views"][0]["boxes"]] == ["right", "missed", "extra"] and m["seen"] == "finland4-0")
h = [{"each": {"person": [50, 60]}, "taken": True}, {"each": {"person": [60, 55]}, "taken": False}]
check("levels", crew.levels(h, ["person"]) == {"person": [50, 60, 60]} and crew.levels([], ["person"]) == {})
print(sum(ok), "of", len(ok)); sys.exit(not all(ok))
