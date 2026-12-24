"""Made-up recordings for the training side of the review place (tools/nightly/own.py): from the page "Prüfplatz" (server/review.py) to the
pictures that are learned from or measured on. No model, no real pictures.   python tools/own_cases.py [folder that is filled and kept]"""
import io, json, os, sys, tempfile
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw
os.environ["SPOTTER_TOKEN"] = "x"
here = Path(__file__).resolve().parent
sys.path[:0] = [str(here), str(here.parent / "server"), str(here / "nightly"), str(here / "weapons")]
import review as r
import own

base = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(tempfile.mkdtemp()) / "review"
base.mkdir(parents=True, exist_ok=True); r.FOLDER, r.USED = base, base.parent / "review_used.json"
ok = []
def check(name, good, more=""): ok.append(bool(good)); print("ok  " if good else "BAD ", name, "" if good else more)
store = {}; db = type("DB", (), {"setting": lambda s, k, d: store.get(k, d), "set_setting": lambda s, k, v: store.__setitem__(k, v), "mistake": lambda s, m: None})()
v = r.Review(None, db)
NAMES = "person bicycle car motorcycle airplane bus train truck".split()
CAR, MAN, KNIFE, FAR = [.1, .6, .3, .1], [.55, .3, .2, .45], [.6, .5, .06, .04], [.8, .05, .15, .05]
dice = np.random.default_rng(0)

def scene(W, H):
    im = Image.fromarray(dice.integers(90, 130, (H, W, 3), dtype=np.uint8)); d = ImageDraw.Draw(im)
    for (x, y, w, h), c in ((CAR, (200, 30, 30)), (MAN, (30, 30, 160)), (FAR, (250, 250, 0))): d.rectangle((x * W, y * H, (x + w) * W, (y + h) * H), fill=c)
    b = io.BytesIO(); im.save(b, "JPEG", quality=80); return b.getvalue()

def record(t, src, use, ok=True, knife=False, n=50, **how):
    """One recording, marked by "a person" (car, somebody walking, something far away that does not count) and released."""
    size, still = {"phone": [540, 960], "london": [352, 288], "finland": [1280, 720]}[src], src == "finland"
    n = 4 if still else n
    shown = lambda k: ([{"id": 1, "kind": "vehicle", "label": "car", "conf": .8, "box": CAR}] if k % 2 or still else []) + ([{"id": None, "kind": "arm", "label": "KNIFE", "box": KNIFE}] if knife and 10 < k < 20 else [])
    rid = v.keep({"src": src, "still": still, "t": t, "place": "x", "why": "random" if use == "test" else "mistake", "use": use, "session": "", "size": size, "how": {}, "notes": []},
                 [{"s": 0. if still else k / 5, "jpeg": scene(*size), "shown": shown(k), "big": None, **({"size": size, "place": "x"} if still else {})} for k in range(n)])
    span = [(k, k) for k in range(n)] if still else [(0, n - 1)]
    objects = [{"id": f"h{i}{j}", "label": l, "from": a, "to": b, "keys": {str(a): box}, "by": "hand", **m} for i, (a, b) in enumerate(span, 1) for j, (l, box, m) in enumerate((("car", CAR, {}), ("person", MAN, {}), ("truck", FAR, {"skip": True})))]
    m = v.save(rid, {"objects": objects, "checked": list(range(n)) if still else [], "done": True, "ok": ok, "full": True, **how}); assert m["done"] and bool(m["ok"]) == ok
    return rid

T = 1.8e9
learn = record(T, "phone", "learn", knife=True); touching = record(T + 5000, "phone", "learn"); random_ = record(T + 5015, "phone", "test", ok=False)
waiting = record(T + 9000, "phone", "learn", ok=False); same_hour = record(T + 1800, "phone", "test"); later = record(T + 40000, "phone", "test")
street = record(T, "london", "learn"); tests = [record(T + i, s, "test") for i, s in enumerate(["london", "finland"] * 2 + ["london"])]
out = Path(tempfile.mkdtemp())

rows, u = own.gather(base, out / "a", "learn", "objects", NAMES)
check("learned from: only what was released, and nothing that touches a random piece", set(u["ids"]) == {learn, street} and u["left_out"] == 1, u)
check("one picture a second", 18 <= u["pictures"] == len(rows) <= 20, len(rows))
phone, road = ([x for x in rows if x["rec"] == i] for i in (learn, street))
check("the phone's people are learned, those of street pictures are not", {i[0] for i in phone[0]["items"]} == {0, 2} and {i[0] for i in road[0]["items"]} == {2})
def colour(row, box): im = np.asarray(Image.open(row["file"])).astype(int); H, W = im.shape[:2]; return im[int((box[1] + box[3] / 2) * H), int((box[0] + box[2] / 2) * W)]
check("painted over in the colour around it", abs(colour(road[0], MAN) - 110).max() < 25 and abs(colour(phone[0], FAR) - 110).max() < 25 and colour(phone[0], MAN)[2] > 130 and colour(road[0], CAR)[0] > 160, (colour(road[0], MAN), colour(phone[0], FAR)))
guns, g = own.gather(base, out / "b", "learn", "weapons", ["firearm", "knife"])
check("the weapon finder gets the false alarm as a warning, whole and cut out", g["ids"] == [learn] and all(x["neg"] and not x["items"] for x in guns) and {Image.open(x["file"]).size for x in guns} == {(540, 960), (448, 800)}, g)
rows, u = own.gather(base, out / "c", "test", "objects", NAMES)
check("measured on: random ones, and how many are from the hour of something learned", set(u["ids"]) == {same_hour, later, *tests} and (u["left_out"], u["near"]) == (0, 1), u)
check("faces and plates never get any", own.gather(base, out / "d", "learn", "faces", ["face"])[0] == [] == own.gather(base, out / "d", "learn", "plates", ["plate"])[0])
check("no folder, no pictures", own.gather(None, out / "e", "learn", "objects", NAMES)[0] == [] == own.gather(out / "nowhere", out / "e", "learn", "objects", NAMES)[0])

say = lambda q, w=0: [{"found": [("vehicle", q)] * len(x["items"]), "wrong": [("vehicle", .9)] * w} for x in rows]
a = own.against(say(.1, 1), say(.9), rows, .25)
check("two models against each other", a["found"] == [0, 100] and a["between"] == [100, 100] and a["wrong"] == [100, 0] and a["recordings"] == 7, a)
check("too few recordings: no range", own.against(say(.1)[:3], say(.9)[:3], [{**x, "rec": "one"} for x in rows[:3]], .25)["between"] is None)
own.note(base, "objects", {"learned": {"recordings": 2}, "measured": a}); own.note(base, "weapons", {"learned": {"recordings": 1}})
check("the control room hears of it", set(v.trained()) == {"objects", "weapons"} and v.trained()["objects"]["measured"]["recordings"] == 7)
part = record(T + 80000, "phone", "learn", knife=True, full=False); film = record(T + 90000, "phone", "learn", film=True); half = record(T + 99000, "phone", "test", full=False)
rows, u = own.gather(base, out / "g", "learn", "objects", NAMES); mine = [x for x in rows if x["rec"] == part]
check("only the frames judged: they are shown in their place, the rest is covered", mine and {i[0] for i in mine[0]["items"]} == {0, 2} and colour(mine[0], CAR)[0] > 160 and colour(mine[0], MAN)[2] > 130 and abs(colour(mine[0], [.8, .8, .1, .1]) - 110).max() < 25
      and np.asarray(Image.open(mine[0]["file"]))[-60:, -60:].std() < 3 and Image.open(mine[0]["file"]).size == (540, 960))
check("a film from a screen is never learned from", film not in u["ids"])
guns, g = own.gather(base, out / "h", "learn", "weapons", ["firearm", "knife"]); mine = [x for x in guns if x["rec"] == part]
check("... of a false alarm only its place is shown", mine and all(x["neg"] and Image.open(x["file"]).size == (540, 960) for x in mine) and abs(colour(mine[0], CAR) - colour(mine[0], [.85, .85, .1, .1])).max() < 8, len(mine))
check("a sample in which something may be missing measures nothing", half not in own.gather(base, out / "i", "test", "objects", NAMES)[1]["ids"])
# a last look: only what has a go is used, and only as long as nobody changes it
import last_look
sure = record(T + 120000, "phone", "learn", knife=True, full=False); used = lambda: set(own.gather(base, out / "k", "learn", "objects", NAMES)[1].get("ids", []))
before = used(); last_look.go(base, []); none = used(); last_look.go(base, [sure, film, "nonsense"]); one = used()
check("without the file no go is needed, with it nothing is used without one", sure in before and len(before) > 1 and not none and one == {sure}, (before, none, one))
index, pages = last_look.sheets(base, out / "sheets")
check("the last look shows every answer of what still waits, no films", pages and {x["id"] for x in index} == {learn, touching, street, part, half, same_hour, later, *tests} and len(list((out / "sheets").glob("*.jpg"))) == pages, len(index))
check("... yes and no with their pictures", {(x["what"], x["yes"]) for x in index if x["id"] == part} == {("car", True), ("person", True), ("KNIFE", False)}, [x for x in index if x["id"] == part])
_, frames = v.load(sure); m = json.loads((base / f"{sure}.marks.json").read_text(encoding="utf-8"))
v.save(sure, {**{k: m[k] for k in ("objects", "checked", "full")}, "done": True, "ok": True}); check("changed afterwards: a new go is needed", not used())
last_look.go(base, [sure]); (base.parent / "review_go.json").write_text("broken"); check("a go file that cannot be read: nothing is used", not used()); (base.parent / "review_go.json").unlink()
v.delete(learn); check("a deleted recording is not used any more", learn not in own.gather(base, out / "f", "learn", "objects", NAMES)[1]["ids"])
if len(sys.argv) > 1: record(T, "phone", "learn", knife=True); r.USED.unlink()
print(sum(ok), "of", len(ok)); sys.exit(not all(ok))
