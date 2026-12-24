"""Made-up situations for the review place (server/review.py): keeping, suggestions, the rule for the figures. No model, no server, no real pictures.   python tools/review_cases.py"""
import json, os, sys, tempfile, time
from pathlib import Path
from types import SimpleNamespace as N
os.environ["SPOTTER_TOKEN"] = "x"; sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import review as r
r.FOLDER = Path(tempfile.mkdtemp()) / "review"
ok = []
def check(name, good, more=""): ok.append(bool(good)); print("ok  " if good else "BAD ", name, "" if good else more)
car = lambda x, i=1, label="car", y=.5, w=.2, h=.15: {"id": i, "kind": "vehicle", "label": label, "conf": .8, "box": [x, y, w, h]}
clip = lambda shown, n=20, **more: [{"s": k / 5, "shown": shown(k), **{a: f(k) for a, f in more.items()}} for k in range(n)]
head = {"still": False, "notes": []}
thing = lambda a=0, b=19, label="car", i="h1", x=.1, step=.02, **m: {"id": i, "label": label, "from": a, "to": b, "keys": {str(a): [x + a * step, .5, .2, .15], str(b): [x + b * step, .5, .2, .15]}, "by": "hand", **m}
marks = lambda *o, checked=(): {"objects": list(o), "checked": list(checked)}
at = lambda k: .1 + .02 * k
def one(shown, *o, h=head, **m): s = r.score(h, clip(shown), marks(*o, **m)); return s, next(iter(s["objects"].values()), None)

# the rule
s, o = one(lambda k: [car(at(k))], thing()); check("framed from the start: recognised", o["state"] == "hit" and o["after"] == 0 and o["cover"] == [15, 15] and not s["bad"], s)
s, o = one(lambda k: [car(at(k))] if k >= 5 else [], thing()); check("framed exactly 1.0 s later: still recognised", o["state"] == "hit" and o["after"] == 1.0, o)
s, o = one(lambda k: [car(at(k))] if k >= 7 else [], thing()); check("framed 1.4 s later: too late, with the seconds", o["state"] == "late" and o["after"] == 1.4 and s["sums"]["vehicle"]["delays"] == [1.4] and s["sums"]["vehicle"]["hit"] == 0, o)
s, o = one(lambda k: [], thing()); check("never framed: overlooked", o["state"] == "missed" and s["sums"]["vehicle"]["missed"] == 1)
s, o = one(lambda k: [car(at(k))] if k >= 13 else [], thing(10)); check("the second starts when it comes into view", o["state"] == "hit" and o["after"] == .6, o)
s, o = one(lambda k: [], thing(0, 3)); check("in view for 0.6 s only: does not count", o["state"] == "short" and s["sums"]["vehicle"]["n"] == 0)
s, o = one(lambda k: [car(at(k)), car(.7, 2)]); check("frames where nothing is: two wrong ones", len(s["bad"]) == 2 and s["sums"]["vehicle"]["false"] == 2 and s["wrong"]["0"] == [0, 1])
s, o = one(lambda k: [car(.7, 2)] if k < 5 or k > 14 else []); check("the same number twice with a gap: two wrong ones, not one long one", [b["seconds"] for b in s["bad"]] == [.8, .8], s["bad"])
s, o = one(lambda k: [car(at(k)), car(at(k) + .01, 2)], thing()); check("two frames on one car: double, not wrong", s["sums"]["vehicle"]["double"] == 1 and s["sums"]["vehicle"]["false"] == 0)
s, o = one(lambda k: [car(.7, 2)] if k == 4 else [], ); check("a wrong frame for a blink does not count", not s["bad"])
s, o = one(lambda k: [car(at(k), label="truck")], thing()); check("found under a wrong name", o["state"] == "hit" and o["misnamed"] and o["called"] == "truck" and s["sums"]["vehicle"]["misnamed"] == 1)
s, o = one(lambda k: [car(at(k))], thing(skip=True)); check("'does not count': neither found nor wrong", not s["objects"] and not s["bad"])
s, o = one(lambda k: [car(at(k))], thing(ask=True)); check("an open question counts neither way", not s["objects"] and not s["bad"])
s, o = one(lambda k: [car(at(k))] if k == 1 else [], thing()); check("a frame for a blink recognises nothing", o["state"] == "missed", o)
s, o = one(lambda k: [car(at(k))] if k == 1 or k >= 8 else [], thing()); check("... only the one that stays counts", o["state"] == "late" and o["after"] == 1.6, o)
s, o = one(lambda k: [car(at(k))] if k >= 18 else [], thing(16)); check("framed until it was gone: recognised", o["state"] == "hit", o)
s, o = one(lambda k: [car(at(k) + .12)], thing()); check("a frame far off is no hit", o["state"] == "missed" and len(s["bad"]) == 1)
s, o = one(lambda k: [{"id": None, "kind": "arm", "label": "KNIFE", "conf": .6, "box": [.4, .4, .1, .1]}]); check("a weapon that is none: one wrong alarm", s["sums"]["weapon"]["false"] == 1, s["sums"]["weapon"])
still = {"still": True, "notes": []}; pics = [{"s": 0, "shown": [car(.1)]}, {"s": 0, "shown": []}, {"s": 0, "shown": [car(.6)]}]
s = r.score(still, pics, marks(thing(0, 0), thing(1, 1, i="h2"), checked=[0, 1])); check("single pictures: only finished ones count", s["pictures"] == 2 and s["sums"]["vehicle"]["hit"] == 1 and s["sums"]["vehicle"]["missed"] == 1 and s["sums"]["vehicle"]["false"] == 0, s["sums"]["vehicle"])
s = r.score(still, pics, marks(thing(0, 0))); check("... but the colours are right before that, too", s["objects"]["h1"]["state"] == "hit" and "2" in s["wrong"] and s["sums"]["vehicle"]["n"] == 0 and s["sums"]["vehicle"]["false"] == 0)

# in between
o = {"from": 0, "to": 10, "keys": {"0": [0, 0, .1, .1], "10": [1, 0, .1, .3]}}
check("straight in between", r.box_at(o, 5) == [.5, 0, .1, .2] and r.box_at(o, 11) is None)
check("thin leaves out what lies on the way", list(r.thin({k: [k / 100, .5, .2, .2] for k in range(50)})) == ["0", "49"] and "10" in r.thin({k: [min(k, 10) / 20, .5, .2, .2] for k in range(21)}))

# suggestions
f = clip(lambda k: [car(at(k))] if k >= 8 else [], missed=lambda k: [{"label": "car", "sure": True, "box": [at(k), .5, .2, .15]}] if k < 8 else [])
o = r.suggest(head, f); check("first overlooked, then framed: one thing", len(o) == 1 and (o[0]["from"], o[0]["to"]) == (0, 19) and not o[0].get("ask"), o)
s = r.score(head, f, marks(*o)); check("... and counted as 1.6 s late", s["objects"]["s0"]["state"] == "late" and s["objects"]["s0"]["after"] == 1.6)
f = clip(lambda k: [car(.7, 3)], big=lambda k: [["car", .9, [.1, .5, .2, .15]]] if k % 4 == 0 else None); o = r.suggest(head, f)
check("nobody else saw it: ask; only the big model saw it: suggested", len(o) == 2 and [x.get("ask", False) for x in sorted(o, key=lambda x: x["by"])] == [False, True], o)
f = clip(lambda k: [{"id": None, "kind": "arm", "label": "KNIFE", "conf": .5, "box": [.4, .4, .1, .1]}]); o = r.suggest(head, f); check("a possible weapon is always asked", len(o) == 1 and o[0]["ask"] and o[0]["label"] == "weapon")
o = r.suggest(still, pics); check("single pictures have nothing to do with each other", [(x["from"], x["to"]) for x in o] == [(0, 0), (2, 2)])
h = {"still": False, "notes": [{"mid": 5, "kind": "false", "label": "car", "at": 4, "box": [at(4), .5, .2, .15]}]}; o = r.suggest(h, clip(lambda k: [car(at(k))])); check("noted as wrong: ask", o[0]["ask"])
fr = clip(lambda k: [car(at(k))])
check("the watchdog was right", r.verdicts(h, fr, marks()) == {5: "right"}); check("the watchdog was wrong", r.verdicts(h, fr, marks(thing())) == {5: "wrong"})

o = r.suggest(head, clip(lambda k: [car(.1)] if k < 5 or k > 30 else [], 40)); check("the same number after a long gap is another thing", [(x["from"], x["to"]) for x in o] == [(0, 4), (31, 39)], o)

# figures
check("the range gets smaller with more counted things", r.likely(6, 10) == [31, 83] and r.likely(600, 1000) == [57, 63] and r.likely(0, 0) is None, (r.likely(6, 10), r.likely(600, 1000)))
s1 = r.score(head, clip(lambda k: [car(at(k)), car(.75, 2)], 46), marks({**thing(0, 45, step=.002), "keys": {"0": [.1, .1, .2, .15]}}))
p = r.part([s1]); check("mistakes in 15 minutes", s1["seconds"] == 9 and p["faults"] == 3 and p["per15"] == 300, p)

# keeping: a clock of our own
JPEG = b"\xff\xd8\xff\xc0\x00\x11\x08\x03\xc0\x02\x1c" + bytes(200)
now = [1.8e9]; r.time = N(time=lambda: now[0]); r.threading.Thread = lambda target, args, daemon: N(start=lambda: target(*args))
r.random = N(uniform=lambda a, b: b)
store = {}; judged = {}; db = N(setting=lambda k, d: store.get(k, d), set_setting=store.__setitem__, mistake=lambda m: {"id": m}, judge_mistake=judged.__setitem__)
v = r.Review(None, db)
def film(seconds, shown=lambda: [car(.3)], arms=()):
    for _ in range(int(seconds * 5)):
        now[0] += .2; v.frame("a", JPEG, shown(), list(arms), {"eco": False, "build": "x"}); v.tick()
film(30); check("off: nothing is held or kept", not v.tapes and not r.FOLDER.exists() and not v.note("a", "hand", {"text": ""}))
v.set(phone=True); film(30); check("on: only the last ten seconds, in memory", 50 <= len(v.tapes["a"]["frames"]) <= 52 and not v.heads, len(v.tapes["a"]["frames"]))
v.note("a", "mistake", {"mid": 7, "kind": "missed", "label": "car", "text": "Pkw nicht erkannt", "box": [.6, .5, .2, .2]}, now[0]); film(11)
h = next(iter(v.heads.values())); check("a mistake: ten seconds before and after", len(v.heads) == 1 and 19.5 <= h["seconds"] <= 20.2 and h["use"] == "learn" and h["notes"][0]["at"] == 50 and h["size"] == [540, 960] and v.where["m7"] == h["id"], h)
check("the next mistake a moment later gets no piece of its own", v.note("a", "mistake", {"mid": 8, "text": ""}) is False)
v.note("a", "alarm", {"aid": 3, "label": "WEAPON", "kind": "alarm", "text": "THREAT // POSSIBLE KNIFE"}); film(3, arms=[{"label": "KNIFE", "box": [.4, .4, .1, .1]}]); v.note("a", "alarm", {"aid": 3, "label": "WEAPON", "kind": "alarm", "text": "x"}); film(12)
h = v.heads[v.where["a3"]]; check("an alarm always does, and the frame it is about is found", len(h["notes"]) == 1 and h["notes"][0].get("box") == [.4, .4, .1, .1], h["notes"])
n = len(v.heads); film(400); t = [h for h in v.heads.values() if h["use"] == "test"]; check("random pieces go to the other pile", len(v.heads) == n + len(t) and len(t) == 2 and all(h["why"] == "random" for h in t), (n, len(v.heads), len(t)))
v.tapes["a"]["next"] = now[0]; film(1); v.note("a", "hand", {"kind": "hand", "label": "", "text": "Von dir aufgehoben"}); film(30); h = max(v.heads.values(), key=lambda h: h["t"])
check("a button press during a random piece does not make it longer", h["why"] == "random" and h["seconds"] <= 20.2 and len(h["notes"]) == 1, h)
v.note("a", "hand", {"text": ""}); film(4); now[0] += 5; v.tick(); check("the phone stops: the piece is written, the memory cleared", not v.tapes and max(v.heads.values(), key=lambda h: h["t"])["why"] == "hand")

# working on it
rid = v.where["m7"]; o = v.open(rid); check("opened with suggestions, nothing saved yet", o["marks"]["objects"] and not v.marks(rid) and len(o["frames"]) == o["pictures"])
raw = (r.FOLDER / f"{rid}.bin").read_bytes(); check("the pictures are cut out right", all(raw[f["at"]:f["at"] + f["len"]] == JPEG for f in o["frames"]))
mine = o["marks"]["objects"] + [{"id": "h1", "label": "car", "from": 0, "to": 90, "keys": {"0": [.6, .5, .2, .2]}, "by": "hand"}]
check("not finished while a question is open", v.save(rid, {"objects": [{**mine[-1], "ask": True}], "done": True})["done"] == 0 and not judged)
m = v.save(rid, {"objects": mine, "done": True}); check("saved, counted, and the watchdog learns from it", m["score"]["objects"]["h1"]["state"] == "missed" and v.heads[rid]["done"] and judged == {7: "right"}, judged)
def bad(o): 
    try: v.save(rid, {"objects": o}); return False
    except ValueError: return True
check("nonsense is refused", all(map(bad, ["x", [{"id": "h1"}], [{**mine[-1], "to": 5000}], [{**mine[-1], "label": "<b>"}], [{**mine[-1], "keys": {"0": [0, 0, float("nan"), 1]}}], [mine[-1], mine[-1]], [{**mine[-1], "keys": {"../x": [0, 0, 1, 1]}}]])))
st = v.stats(); check("a piece with a mistake is no sample", st["learn"]["recordings"] == 1 and st["test"]["recordings"] == 0 and st["test"]["per15"] is None)
again = r.Review(None, db); check("everything is there after a restart", again.heads.keys() == v.heads.keys() and again.where == v.where and again.stats() == st)
now[0] += 4 * 86400; again.cleanup(); check("after some days only what was worked on is left", list(again.heads) == [rid] and len(list(r.FOLDER.iterdir())) == 3)
again.delete(rid); check("deleted means deleted", not list(r.FOLDER.iterdir()) and not again.where)

# street test
import base64
B = base64.b64encode(JPEG).decode(); cams = [{"id": f"c{i}", "place": f"P{i}"} for i in range(8)]
fr = [{"n": i, "jpeg": B, "shown": [], "missed": [{"label": "car", "sure": True, "box": [.1, .1, .1, .1]}] if i < 6 else [], "sums": {"vehicle": [2, 1]}, "size": [1280, 720]} for i in range(8)]
a = {"frames": fr, "found": [{"at": i} for i in range(8)][:5]}; rows = [{"id": 100 + i, "kind": "missed", "label": "car", "box": [.1, .1, .1, .1]} for i in range(5)]
again.road("finland", cams, a, rows); check("off: no street picture is kept", not again.heads)
again.set(roads=True); again.road("finland", cams, a, rows); hs = {h["use"]: h for h in again.heads.values()}
places = {u: {f["place"] for f in again.load(h["id"])[1]} for u, h in hs.items()}
check("one camera never lands in both piles", set(hs) == {"test", "learn"} and not places["test"] & places["learn"] and all(r.pile("c" + p[1:]) == u for u, ps in places.items() for p in ps), places)
check("notes point to the right picture", all(again.load(h["id"])[1][n["at"]]["place"] == f"P{n['mid'] - 100}" for h in hs.values() for n in h["notes"]))
again.road("finland", cams, a, rows); check("not more than one every twenty minutes", len(again.heads) == 2)
print(sum(ok), "of", len(ok)); sys.exit(not all(ok))
