"""Made-up situations for the review place (server/review.py): keeping, suggestions, the rule for the figures. No model, no server, no real pictures.   python tools/review_cases.py"""
import json, os, sys, tempfile, time
from pathlib import Path
from types import SimpleNamespace as N
os.environ["SPOTTER_TOKEN"] = "x"; sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import review as r
r.FOLDER = Path(tempfile.mkdtemp()) / "review"; r.USED = r.FOLDER.parent / "used.json"
ok = []
def check(name, good, more=""): ok.append(bool(good)); print("ok  " if good else "BAD ", name, "" if good else more)
car = lambda x, i=1, label="car", y=.5, w=.2, h=.15: {"id": i, "kind": "vehicle", "label": label, "conf": .8, "box": [x, y, w, h]}
clip = lambda shown, n=20, **more: [{"s": k / 5, "shown": shown(k), **{a: f(k) for a, f in more.items()}} for k in range(n)]
head = {"still": False, "notes": []}
thing = lambda a=0, b=19, label="car", i="h1", x=.1, step=.02, **m: {"id": i, "label": label, "from": a, "to": b, "keys": {str(a): [x + a * step, .5, .2, .15], str(b): [x + b * step, .5, .2, .15]}, "by": "hand", **m}
marks = lambda *o, checked=(), **m: {"objects": list(o), "checked": list(checked), "full": True, **m}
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
# the second look
frames = v.load(rid)[1]; hd = v.load(rid)[0]; seen = lambda **k: [d["kind"] for d in r.doubts({**hd, **k.pop("head", {})}, k.pop("frames", frames), marks(*k.pop("things", [])))]
check("finished is not released: nothing for the training yet", v.heads[rid]["ok"] == 0 and "material" not in v.marks(rid) and v.info()["check"] == 1)
check("only a person saw it: please look again", "alone" in [d["kind"] for d in m["doubts"]], m["doubts"])
back = v.save(rid, {"objects": mine, "done": False, "back": "Hinten fehlt ein Auto"}); check("given back with a note, open again", back["back"] == "Hinten fehlt ein Auto" and not back["done"] and v.info()["check"] == 0 and not back["doubts"])
check("no release without being finished", v.save(rid, {"objects": mine, "ok": True})["ok"] == 0)
m = v.save(rid, {"objects": mine, "done": True, "ok": True, "full": True}); mat = v.marks(rid)["material"]
check("released: one picture a second, the material stays on the server", m["ok"] and "material" not in m and "material" not in v.open(rid)["marks"] and 18 <= len(mat) <= 20 and v.stats()["released"]["learn"] == [1, len(mat)], len(mat))
check("changed afterwards: the release is gone", v.save(rid, {"objects": mine, "done": True})["ok"] == 0 and "material" not in v.marks(rid)); v.save(rid, {"objects": mine, "done": True, "ok": True})
whole = thing(0, 39)
c40 = clip(lambda k: [car(at(k))], 40)
check("nothing to say when everything fits", r.doubts(head, c40, marks(whole)) == [], r.doubts(head, c40, marks(whole)))
c40b = [{**f, "big": [["truck", .9, [.7, .6, .1, .1]]] if k in (5, 10, 15) else None} for k, f in enumerate(c40)]
d = r.doubts(head, c40b, marks(whole)); check("the big model saw a thing that nobody marked", [x["kind"] for x in d] == ["left"] and d[0]["at"] == 10 and "Lkw" in d[0]["text"], d)
weak = [{**f, "big": [["car", .4, [.7, .6, .1, .1]]] if k in (5, 15, 25)[:n] else None} for n in (2, 3) for k, f in enumerate(c40)]
check("not sure, but again and again: a hint; only twice: nothing", r.doubts(head, weak[:40], marks(whole)) == [] and [x["kind"] for x in r.doubts(head, weak[40:], marks(whole))] == ["maybe"])
check("... marked as not counting: fine", r.doubts(head, c40b, marks(whole, {"id": "h9", "label": "truck", "from": 0, "to": 39, "keys": {"0": [.7, .6, .1, .1]}, "skip": True})) == [])
c40c = [{**f, "big": [["truck", .9, f["shown"][0]["box"]]] if k in (5, 10, 15) else None} for k, f in enumerate(c40)]
d = r.doubts(head, c40c, marks(whole)); check("the big model calls it something else", [x["kind"] for x in d] == ["name"], d)
gun = clip(lambda k: [car(at(k))] + ([{"id": None, "kind": "arm", "label": "KNIFE", "box": [.5, .5, .05, .05]}] if 5 < k < 12 else []), 40)
d = r.doubts(head, gun, marks(whole)); check("a possible weapon that was none is always looked at", [x["kind"] for x in d] == ["weapon"], d)
hop = {**whole, "keys": {"0": [.1, .1, .1, .1], "10": [.1, .1, .1, .1], "11": [.6, .6, .1, .1], "39": [.6, .6, .1, .1]}}
check("a frame that jumps", "jump" in [x["kind"] for x in r.doubts(head, c40, marks(hop))])
check("two frames on one thing", "double" in [x["kind"] for x in r.doubts(head, c40, marks(whole, {**whole, "id": "h2"}))])

# what the training gets
mk = lambda fr, *things, use="learn", src="phone", **m: r.material({**head, "use": use, "src": src, "size": [540, 960]}, [{**f, "at": 0, "len": 1} for f in fr], (lambda q: {**q, "score": r.score(head, fr, q)})(marks(*things, **m)))
g = mk(gun, whole); check("the alarm that was none becomes a warning example", any(x["alarms"] for x in g) and all(x["items"][0][0] == "car" for x in g), g[0])
check("... but not if there was a weapon", not any(x["alarms"] for x in mk(gun, whole, {"id": "h5", "label": "weapon", "from": 0, "to": 39, "keys": {"0": [.8, .1, .05, .05]}})))
walk = {"id": "h3", "label": "person", "from": 0, "to": 39, "keys": {"0": [.5, .2, .1, .4]}}
a, b = mk(c40, walk)[0], mk(c40, walk, src="london")[0]; check("people of the phone are learned, blocks of pixels in street pictures are painted over", a["items"][0][0] == "person" and not a["hide"] and not b["items"] and b["hide"], (a, b))
b = mk(c40, {**walk, "skip": True})[0]; check("what does not count is painted over", not b["items"] and b["hide"] == [[.5, .2, .1, .4]], b)
b = mk(gun, whole, {"id": "h5", "label": "weapon", "from": 0, "to": 39, "keys": {"0": [.1, .5, .2, .1]}, "skip": True}); check("a weapon nobody is sure of: no warning example, and nothing is painted over", b and not any(x["alarms"] or x["hide"] for x in b) and all(x["items"] for x in b), b[:1])
late = clip(lambda k: [car(.1 + .002 * k)] if k > 20 else [], 200); f = [x["k"] for x in mk(late, thing(0, 199, step=.002))]
check("to learn from: those with a mistake first, a second apart, not more than twenty", len(f) == 20 and {0, 5, 10, 15, 20} <= set(f) and min(b - a for a, b in zip(f, f[1:])) >= 5, f)

# only the frames were judged, or it was filmed from a screen
both = clip(lambda k: [car(at(k)), car(.7, 2, y=.1)], 40)
g = mk(both, whole, full=False); check("only the frames judged: the right one and the wrong one are shown, the rest is covered", all(len(x["keep"]) == 2 and len(x["items"]) == 1 for x in g) and g[0]["keep"][1] == [.69, .0925, .22, .165], g[0])
check("... nothing judged in it: no picture", mk(clip(lambda k: [], 40), full=False) == [] and len(mk(clip(lambda k: [], 40))) > 5)
check("... and never as a yardstick", mk(both, whole, use="test", full=False) == [] and mk(both, whole, use="test"))
check("filmed from a screen: never learned from, but a sample stays a sample", mk(both, whole, film=True) == [] and mk(both, whole, use="test", film=True))
s1 = r.score(head, both, marks(whole)); p = r.part([s1, s1], [s1])
check("how much was found is told by the complete ones, how many frames were right by all", (p["recordings"], p["whole"], p["vehicle"]["n"], p["vehicle"]["frames"], p["vehicle"]["false"]) == (2, 1, 1, 4, 2), p["vehicle"])
p = r.part([s1], []); check("no complete one: nothing about what was found", p["per15"] is None and p["vehicle"]["n"] == 0 and p["vehicle"]["likely"] is None and p["vehicle"]["frames"] == 2)
s2 = r.score(head, both, marks(whole, thing(0, 39, i="h7", skip=True, x=.7, step=0) | {"keys": {"0": [.7, .1, .2, .15]}})); check("a frame on something that does not count is not counted as right", s2["sums"]["vehicle"]["frames"] == 1)

# film cuts, with pictures of our own
import io
import numpy as np
from PIL import Image, ImageDraw
import scenes
def view(seed, x=.4, man=True, move=0):
    """A wall that stays, a screen in the middle with a scene of its own, and somebody in it."""
    wall, inside = np.random.default_rng(1).integers(60, 200, (48, 27), np.uint8), np.random.default_rng(seed).integers(20, 235, (12, 20), np.uint8)
    im = Image.fromarray(wall).resize((540, 960), Image.BICUBIC); im.paste(Image.fromarray(inside).resize((460, 400), Image.BICUBIC), (40, 300))
    if man: im.paste(Image.fromarray(np.random.default_rng(99).integers(0, 255, (6, 4), np.uint8)).resize((90, 200), Image.BICUBIC), (int(x * 540), 400))
    im = im.transform(im.size, Image.AFFINE, (1, 0, move, 0, 1, move)); b = io.BytesIO(); im.save(b, "JPEG", quality=80); return b.getvalue()
MAN, WALL = [.4, 400 / 960, 90 / 540, 200 / 960], [.1, .05, .2, .1]
calm = [view(5, x=.4 + .002 * k, move=2 * (k % 3)) for k in range(20)]; film_ = [view(5 + k // 7, move=2 * (k % 3), man=k < 7) for k in range(28)]
c = scenes.cuts(film_); check("a film on a screen: the cuts are found, on the screen only", [k for k in c if scenes.cut(c, int(k), MAN)] == ["7", "14", "21"] and not any(scenes.cut(c, int(k), WALL) for k in c), c)
check("somebody walks and the phone shakes a little: no cut", not scenes.cuts(calm), scenes.cuts(calm))
q, box = scenes.again(calm[0], MAN, calm[6]); q2, _ = scenes.again(film_[0], MAN, film_[8]); check("the same again a moment later, something else after the cut", q > .8 > q2 and abs(box[0] - .412) < .02, (q, q2, box))
him = lambda a, b, by="hand", i="h1": {"id": i, "label": "person", "from": a, "to": b, "keys": {str(a): MAN, str(b): MAN}, "by": by}
none = clip(lambda k: [], 28); kinds = lambda pics, *o, cuts=None, **m: [(d["kind"], d["at"]) for d in r.doubts(head, none[:len(pics)], marks(*o, **m), cuts, pics.__getitem__)]
check("a frame that ends although nothing changes: look again", ("gone", 14) in kinds(calm, him(0, 10)), kinds(calm, him(0, 10)))
check("... also one that begins too late", ("gone", 6) in kinds(calm, him(10, 19)), kinds(calm, him(10, 19)))
check("... not when somebody else has it, nor when only the frames were judged", not any(k == "gone" for k, _ in kinds(calm, him(0, 10), him(11, 19, i="h2"))) and not any(k == "gone" for k, _ in kinds(calm, him(0, 10), full=False)))
d = kinds(film_, him(0, 6), cuts=c); check("... nor at a cut", not any(k == "gone" for k, _ in d), d)
d = kinds(film_, him(0, 12), cuts=c); check("a drawn frame that runs on over a cut", ("cut", 7) in d, d)
check("many cuts: was it filmed from a screen? Not asked again once somebody has said so", ("film", 7) in d and not any(k == "film" for k, _ in kinds(film_, him(0, 12), cuts=c, film=True)))

m = v.save(rid, {"objects": mine, "done": True, "ok": True, "full": True, "film": True}); check("both are kept with the recording", v.heads[rid]["full"] and v.heads[rid]["film"] and v.heads[rid]["used"] == 0 and v.open(rid)["marks"]["film"])
v.save(rid, {"objects": mine, "done": True, "ok": True, "full": True})
st = v.stats(); check("a piece with a mistake is no sample", st["learn"]["recordings"] == 1 and st["test"]["recordings"] == 0 and st["test"]["per15"] is None)
again = r.Review(None, db); check("everything is there after a restart", again.heads.keys() == v.heads.keys() and again.where == v.where and again.stats() == st)
now[0] += 4 * 86400; again.cleanup(); check("after some days only what was worked on is left", list(again.heads) == [rid] and len(list(r.FOLDER.iterdir())) == 4)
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
