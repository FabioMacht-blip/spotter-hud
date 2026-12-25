"""Night training, step 2: looks for its own mistakes on pictures it has never seen, learns from them, and is only replaced by
a better one.
  night.py run  <subject> <state> <hours>     one night (0 hours = rehearsal in a few minutes); subjects: see lists.py
  night.py test <subject> <state>             opens the closed test part; every time makes it worth less, so it is written down
With the setting WAYS="plain teacher" the hours are shared by two ways of learning from the same pictures, starting from the same model:
as always, and with a big model as the teacher (teacher.py, needs its file in TEACHER). Both are checked on the same pictures.
With TEACHER set, that model also fills in the things people were not asked about, for both ways (`others`).
Some of the new pictures are chosen on purpose (`choose`). Half of those with people or vehicles: as many each with cars, trucks, buses,
motorcycles and bicycles; by chance alone 51 of 4800 showed a truck. And half of the look-alikes of the weapon finder: phones, umbrellas,
baseball bats and so on that people marked. Until December 2026 it learned from 5 bats and 10 phones in 11992 pictures, and forgot bats.
OWN names the folder with the recordings of the page "Prüfplatz", on the user's own PC only: own.py.

<state> goes from night to night: model.pt (the best so far), first.pt (where it all began), trail.pt (tonight's pupil, if it was not
clearly better yet, but not worse either: small gains may add up over several nights), hard.json, history.json.
The new model must beat the old one by half a point, and clearly so (see `compare`): whoever measures every night on the same
pictures finds something that looks better by chance sooner or later (the "Ladder", Blum and Hardt 2015, arxiv.org/abs/1502.04585).
Every kind of thing (people, vehicles, firearms, knives) also has a check of its own: none may get better at the cost of another.
Nearly all free pictures are sharp photos, what the app sees is not: half of the pictures to learn from are made shaky, far away, dark
or "filmed from a screen", those of vehicles also foggy, glaring and smeared by driving (weapons/rough.py). The check happens on the
sharp pictures and once more on rough copies of them. Not all of them: whoever learns only poor pictures gets worse on good ones.
The night of 2026-12-23 made two specialists 12 and 16 points worse: 900 pictures, most of them difficult ones, 31 times over. Since then
three ordinary pictures come with every mistake, no picture is seen more than ROUNDS times, and next to the new model the middle
between the old and the new one is checked, which forgets less (Wortsman and others 2022, arxiv.org/abs/2109.01903).
Nothing gets into the app from here. That is decided by people.
"""
import ctypes
import datetime
import gc
import gzip
import io
import json
import os
import random
import shutil
import sys
import time
import urllib.error
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import BoundedSemaphore

import numpy as np
import torch
from PIL import Image
from ultralytics import YOLO

from lists import CARS, COCO, PEOPLE, SUBJECTS
import own
from pc import learning
from crops import roi                       # weapons/crops.py: cut the way the app looks at a person (path set in lists.py)
from rough import rough
from show import Show

mode, subject, state = sys.argv[1], sys.argv[2], Path(sys.argv[3])
hours = float(sys.argv[4]) if mode == "run" else 1
S, small = SUBJECTS[subject], hours == 0 or os.environ.get("TRIAL") == "true"
BASE = {"faces": "yolo26n.pt", "weapons": "yolo26s.pt", "plates": "yolo11n.pt", "objects": "yolo26s.pt"}[subject]
START = BASE if subject == "objects" else next((str(p) for p in [Path(__file__).resolve().parents[1] / f"models/{subject}.pt"] if p.exists()), None)      # what the app has now
if subject == "objects":                    # goes on teaching a finished model, which knows more things than we have pictures for
    NAMES = list(YOLO(BASE).names.values())
    assert " ".join(NAMES) == COCO, NAMES
else:
    NAMES = list(S["classes"])
OF = {n: NAMES.index(c) for c, v in S["classes"].items() for n in v}
KIND = {NAMES.index(c): t for t, v in S["targets"].items() for c in v}                          # class → the specialist it belongs to
SIZE = {"faces": 640, "weapons": 512, "plates": 512, "objects": 640}[subject]                   # while learning
LOOK = {"faces": 1024, "weapons": 800, "plates": 640, "objects": 1024}[subject]                 # as in the app
if small: LOOK = min(LOOK, 640)              # a rehearsal is about whether it runs
CUT = {"weapons": (PEOPLE, 110, (448, 800)), "plates": (CARS, 60, (640, 384))}.get(subject)     # cut out around what, how high at least, size
FALSE = (.01, .03, .05) if subject == "weapons" else (.02, .05, .1)                             # wrong finds per picture that we accept
FRESH = 60 if small else 6000               # new pictures per night
KEEP = 60 if small else 6000                # pictures to learn from
ROUNDS = 10
QUIET = float(os.environ.get("QUIET", 0))    # 1 = rests as long as it works, 0 = never rests
CHECK = 60 if small else 1000 if subject == "objects" else 1500
DEVICE = os.environ.get("DEVICE", "cpu")    # "0" = the graphics card of a PC; it learns about 20 times as fast, so it needs
MORE = int(os.environ.get("MORE", 1))       # this many times as many pictures, or it would learn a few by heart
WAYS = [w for w in os.environ.get("WAYS", "plain").split() if w == "plain" or subject == "objects"] or ["plain"]
GB = float(os.environ.get("GB", 0))         # takes no more than this of the graphics memory. When all programs together need more than the card
if GB and DEVICE != "cpu":                  # has, Windows moves it around: every step stops the whole screen for a quarter of a second and takes twice as long
    torch.cuda.set_per_process_memory_fraction(min(1., GB * 2 ** 30 / torch.cuda.get_device_properties(0).total_memory))
STORE = os.environ.get("PICTURES")          # keeps the pictures for checking, which nobody learns from; the others are deleted after the night
if not small: FRESH, KEEP, CHECK = FRESH * MORE, KEEP * MORE, CHECK * min(MORE, 2)
APART = .2 if subject == "objects" else .5  # this share of the new pictures are look-alikes
TEACHER, FILL = os.environ.get("TEACHER") if subject == "objects" else None, .4        # the file of a big model that knows the same things
AIM = .5                                    # this share of the new pictures is chosen on purpose, where lists.py says "often"
OWN = os.environ.get("OWN")                 # what a person has checked and somebody has released, see own.py
SURE, TINY = .25, 8                         # counts as found; smaller faces (points in the picture) are not worth arguing about
show = Show(os.environ.get("SHOW") if mode == "run" else None, subject, NAMES, KIND, small)              # for the page "Agents" of the control room


def vehicle(b, W, H):
    """Cut around a vehicle like CameraPipeline.plateArea."""
    w, h, shape = b[2] * 1.12, b[3] * 1.12, 640 / 384 * H / W
    if w / h < shape: w = min(1, h * shape)
    else: h = min(1, w / shape)
    w, h = min(1, w), min(1, h)
    return min(1 - w, max(0, b[0] + b[2] / 2 - w / 2)), min(1 - h, max(0, b[1] + b[3] / 2 - h / 2)), w, h


def fetch(key):
    """A picture from the data set's storage, or else from where it was published (lists.py, `addresses`)."""
    try:
        return urllib.request.urlopen(f"https://open-images-dataset.s3.amazonaws.com/{key}.jpg", timeout=20).read()
    except urllib.error.HTTPError as e:
        if e.code != 404 or key not in WHERE: raise
    with FEW:                               # that is somebody else's server: not all at once
        return urllib.request.urlopen(urllib.request.Request(WHERE[key], headers={"User-Agent": "Mozilla/5.0 (compatible; open-images-fetch)"}), timeout=20).read()


def prepare(ids, boxes, folder, negative, keep=False):
    """Fetches pictures and returns what is on them: [{file, id, neg, items: [[class, x, y, w, h]]}]."""
    folder.mkdir(parents=True, exist_ok=True)

    def one(key):
        res = load(key)
        show.count()
        if res and show.due(): show.put({"pic": res[-1]["file"], "real": res[-1]["items"], "only": True, "title": "Hier ist sicher nichts dabei" if negative else "Von Menschen markiert"})
        return res

    def load(key):
        for _ in range(3):
            try:
                kept = Path(STORE or ".") / f"{key}.jpg"
                raw = kept.read_bytes() if keep and STORE and kept.exists() else fetch(key)
                im = Image.open(io.BytesIO(raw)).convert("RGB")
                if keep and STORE and not kept.exists():
                    kept.parent.mkdir(parents=True, exist_ok=True); kept.write_bytes(raw)
                break
            except Exception as e:
                im = None
                if getattr(e, "code", 0) in (404, 410): break       # gone for good
                time.sleep(1)
        if im is None:
            return []
        W, H = im.size
        things = [[OF[b[0]], *b[1:5]] for b in boxes[key] if b[0] in OF]
        alike = not any(i[0] in KIND for i in things)
        name, res = key.split("/")[1], []

        def save(name, pic, items):
            pic.save(folder / f"{name}.jpg", quality=90)
            res.append({"file": str(folder / f"{name}.jpg"), "id": key, "neg": negative, "items": items})
        whole = im.copy(); whole.thumbnail((1024, 1024))
        save(name, whole, things)
        if CUT:
            around, high, size = CUT
            big = sorted((b for b in boxes[key] if b[0] in around and b[4] * H >= high), key=lambda b: -b[3] * b[4])[:2]
            for k, p in enumerate(big):
                x, y, w, h = roi(p[1:5], W, H) if subject == "weapons" else vehicle(p[1:5], W, H)
                inside = []
                for c, a, d, bw, bh in things:
                    x0, y0, x1, y1 = max(a, x), max(d, y), min(a + bw, x + w), min(d + bh, y + h)
                    if x1 > x0 and y1 > y0 and (x1 - x0) * (y1 - y0) > .4 * bw * bh:
                        inside.append([c, (x0 - x) / w, (y0 - y) / h, (x1 - x0) / w, (y1 - y0) / h])
                if negative or any(i[0] in KIND or alike for i in inside):    # else its owner is somebody else
                    save(f"{name}-{k}", im.crop((int(x * W), int(y * H), int((x + w) * W), int((y + h) * H))).resize(size, Image.BILINEAR), inside)
        return res
    with ThreadPoolExecutor(32) as pool:
        return [r for rs in pool.map(one, ids) for r in rs]


def spoil(rows, folder):
    """The same pictures the way a shaking phone sees them."""
    folder.mkdir(parents=True, exist_ok=True)

    def one(r):
        f = folder / Path(r["file"]).name
        rough(Image.open(r["file"]), r["id"], [i[1:] for i in r["items"] if KIND.get(i[0]) in ("vehicle", "two-wheeler")] if subject in ("objects", "plates") else None).save(f, quality=90)
        show.count()
        if show.due(): show.put({"pic": r["file"], "real": r["items"], "only": True, "title": "Das Bild"}, {"pic": f, "real": r["items"], "only": True, "title": "So sieht es ein wackelndes Handy"})
        return {**r, "file": str(f)}
    with ThreadPoolExecutor(8) as pool:
        return list(pool.map(one, rows))


def overlap(a, b):
    w, h = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]), min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    i = max(0, w) * max(0, h)
    return i / max(1e-9, a[2] * a[3] + b[2] * b[3] - i)


learned, END = False, float(os.environ.get("END") or 9e18)       # END: when the PC should be quiet again


VIDEO = {"msedge", "chrome", "firefox", "opera", "brave", "vivaldi", "vlc", "mpc-hc64", "mpc-be64", "mpv", "microsoft.media.player", "video.ui", "netflix", "spotify", "plex"}


def in_front():
    """The program whose window is in front ("chrome"), or "" when Windows does not say."""
    u, k = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    u.GetForegroundWindow.restype = k.OpenProcess.restype = ctypes.c_void_p
    who, name, size = ctypes.c_ulong(), ctypes.create_unicode_buffer(1024), ctypes.c_ulong(1024)
    u.GetWindowThreadProcessId(ctypes.c_void_p(u.GetForegroundWindow()), ctypes.byref(who))
    h = ctypes.c_void_p(k.OpenProcess(0x1000, False, who.value))        # 0x1000: may only ask for things like its name
    if not h: return ""
    good = k.QueryFullProcessImageNameW(h, 0, name, ctypes.byref(size))
    k.CloseHandle(h)
    return Path(name.value).stem.lower() if good else ""


def busy():
    """Does a game or a presentation fill the screen? Windows itself says so; a video needs little of the graphics card and may go on beside."""
    state = ctypes.c_int()
    if os.name != "nt" or DEVICE == "cpu" or ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)): return False
    return state.value in (3, 4) or state.value == 2 and in_front() not in VIDEO


def room():
    """Lets whoever sits at the PC go first: waits as long as a game or a presentation fills the screen."""
    since = time.time()
    while busy():
        if since:
            print(f"waits, something fills the screen ({time.strftime('%H:%M')})", flush=True)
            show.hold("Macht Pause, weil ein Spiel oder eine Präsentation den Bildschirm füllt")
            torch.cuda.empty_cache()        # its memory is of use to a game
            since = 0
        if not learned and time.time() > END:
            show.step("done", "Heute nichts gelernt, der Bildschirm war bis zum Ende belegt")
            sys.exit("the screen was in use until the end, so nothing was learned; tomorrow it goes on")
        time.sleep(3)
    if not since: show.hold()


def look(model, rows, title="", old=None):
    """What the model says to each picture: per real thing its kind and how sure the model was (0 = missed), and the same for wrong finds.
    Only for the page "Agents": title, and old: what the model before said to the same pictures."""
    out, name = [], "new" if old else "old"
    show.eye(name, model.model)
    for k in range(0, len(rows), 16):
        room()
        part = rows[k:k + 16]
        for r, p in zip(part, model.predict([x["file"] for x in part], imgsz=LOOK, conf=.02, iou=.5, device=DEVICE, verbose=False)):
            H, W = p.orig_shape
            det = [(int(c), float(q), (x0 / W, y0 / H, (x1 - x0) / W, (y1 - y0) / H)) for (x0, y0, x1, y1), q, c in
                   zip(p.boxes.xyxy.tolist(), p.boxes.conf.tolist(), p.boxes.cls.tolist())]
            scale = LOOK / max(W, H)
            real = [i for i in r["items"] if i[0] in KIND]
            found = [(KIND[i[0]], max([q for c, q, b in det if KIND.get(c) == KIND[i[0]] and overlap(b, i[1:]) >= .3], default=0.)) for i in real
                     if min(i[3] * W, i[4] * H) * scale >= TINY]
            # In most pictures not everything is marked; there only the pictures without a target tell what is wrong.
            count = r["neg"] or subject == "faces" or bool(r.get("own"))
            wrong = [(KIND[c], q) for c, q, b in det if c in KIND and not any(overlap(b, i[1:]) >= .3 for i in real)] if count else []
            out.append({"found": found, "wrong": wrong, "count": count, "sure": [(c, q, b) for c, q, b in det if q >= .5 and not (r["neg"] and c in KIND)], "det": [d for d in det if d[1] >= SURE]})
        show.count(len(part))
        if show.due():                      # rather one with something to see: a mistake while it hunts for them, else a real thing
            tell = lambda x: any(q < SURE for _, q in x["found"]) or any(q >= SURE for _, q in x["wrong"]) if title == "" else bool(x["found"])
            j = show.dice.choice([j for j in range(len(part)) if tell(out[k + j])] or range(len(part)))
            both = {"pic": part[j]["file"], "real": part[j]["items"], "all": out[k + j]["count"]}
            show.put(*([{**both, "finds": old[k + j]["det"], "eye": "old", "title": "Bisheriges Modell"}] if old else []), {**both, "finds": out[k + j]["det"], "eye": name, "title": title or "So sieht er es"})
    return out


def compare(looks, kind=None, copies=1, doubt=.025):
    """Share of the real things found while wrong finds stay as rare as FALSE says, for one or more models on the same pictures;
    with two models also how much of the difference could be chance (pictures drawn again 1000 times).
    `kind`: only this specialist; `copies`: the same pictures come that many times after each other, and are drawn together;
    `doubt`: how much chance is left at each end."""
    n = len(looks[0])
    count = np.array([x["count"] for x in looks[0]], float)
    flat = []
    for l in looks:
        f = np.array([(k, q) for k, x in enumerate(l) for t, q in x["found"] if kind in (None, t)] or [(0, 0)], float)
        w = np.array([(k, q) for k, x in enumerate(l) for t, q in x["wrong"] if kind in (None, t)] or [(0, 0)], float)
        flat.append((f[:, 0].astype(int), f[:, 1], *(lambda o: (w[o, 0].astype(int), w[o, 1]))(np.argsort(-w[:, 1]))))

    def share(m, weight):
        fk, fq, wk, wq = flat[m]
        many, res = np.cumsum(weight[wk]), []
        for a in FALSE:
            over = np.nonzero(many > a * (weight * count).sum())[0]
            limit = wq[over[0]] if len(over) else 0.
            res.append((weight[fk] * (fq > max(limit, .02))).sum() / max(1, weight[fk].sum()))
        return 100 * float(np.mean(res))
    now = [share(m, np.ones(n)) for m in range(len(looks))]
    if len(looks) < 2:
        return now, None
    rng = np.random.default_rng(1)
    d = [share(1, w) - share(0, w) for w in (np.tile(np.bincount(rng.integers(0, n // copies, n // copies), minlength=n // copies), copies).astype(float) for _ in range(1000))]
    return now, (float(np.percentile(d, 100 * doubt)), float(np.percentile(d, 100 - 100 * doubt)))


def say(text):
    print(text, flush=True)
    if "GITHUB_STEP_SUMMARY" in os.environ:
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text + "\n")


title = {"faces": "Gesichter (nur zum Verpixeln)", "weapons": "Waffen", "plates": "Kennzeichen (nur zum Verpixeln)", "objects": "Personen und Fahrzeuge"}[subject]
GERMAN = {"face": "Gesicht", "firearm": "Schusswaffe", "knife": "Messer", "plate": "Kennzeichen", "person": "Personen", "vehicle": "Autos, Lkw, Busse", "two-wheeler": "Zweiräder"}
state.mkdir(parents=True, exist_ok=True)
load = lambda f, d: json.loads((state / f).read_text()) if (state / f).exists() else d
history, hard = load("history.json", []), load("hard.json", [])
night, work = len(history), Path("work")
shutil.rmtree(work, ignore_errors=True)
today = datetime.date.today()
if mode == "run" and not small and len(history) >= 10 and not any(h["taken"] for h in history[-10:]) and today.weekday() != 6:
    show.step("done", "Macht heute frei: zehn Tage ohne Fortschritt, ab jetzt nur noch sonntags")
    say(f"### {title}\nZehn Nächte ohne Fortschritt: ab jetzt nur noch sonntags. Mehr vom Gleichen hilft nicht, es braucht andere Bilder oder ein größeres Modell.")
    sys.exit()
with gzip.open(f"lists-{subject}.json.gz", "rt") as f:
    lists = json.load(f)
WHERE, FEW = lists.get("where", {}), BoundedSemaphore(8)

if mode == "test":
    rows = [r for k in ("pos", "neg") for r in prepare(list(lists[f"test_{k}"])[:CHECK], lists[f"test_{k}"], work / k, k == "neg")]
    now, sure = compare([look(YOLO(state / "first.pt"), rows), look(YOLO(state / "model.pt"), rows)])
    opened = load("opened.json", []) + [{"date": str(today), "night": night, "first": now[0], "now": now[1]}]
    (state / "opened.json").write_text(json.dumps(opened, indent=1))
    say(f"### {title}: verschlossener Test, zum {len(opened)}. Mal geöffnet\n{len(rows)} Bilder. Am Anfang {now[0]:.1f} %, jetzt {now[1]:.1f} % gefunden (Unterschied zu 95 % zwischen {sure[0]:+.1f} und {sure[1]:+.1f}).")
    sys.exit()


def complete(rows, text="Sucht in den Bildern nach eigenen Fehlern"):
    """Counts the model's mistakes and adds things of a kind nobody marked in a picture: better the model's own opinion there
    than teaching "nothing there". What people did mark or deny stays as they said."""
    show.step("search", text, len(rows))
    said = look(YOLO(pupil), rows)
    for r, s in zip(rows, said):
        r["marked"] = r["items"]
        # Only look-alikes marked, and nobody was asked about weapons: whoever sees one exactly where people marked a phone is wrong.
        alike = not r["neg"] and not any(i[0] in KIND for i in r["items"])
        r["errors"] = sum(q < SURE for _, q in s["found"]) + 2 * sum(q >= SURE for _, q in s["wrong"]) \
            + 2 * sum(c in KIND and any(overlap(b, i[1:]) >= .5 for i in r["items"]) for c, _, b in s["det"] if alike)
        have = {i[0] for i in r["items"]} | {c for c, t in KIND.items() if t in {KIND.get(i[0]) for i in r["items"]}}
        r["items"] = r["items"] + [[c, *b] for c, q, b in s["sure"] if c not in have and not ((alike or r.get("own")) and c in KIND)]      # in our own pictures everything that counts is marked
    return {t: [sum(k == t and q < SURE for s in said for k, q in s["found"]), sum(k == t for s in said for k, _ in s["found"]), sum(k == t and q >= SURE for s in said for k, q in s["wrong"])] for t in S["targets"]}


def others(rows):
    """People were only asked about people and vehicles. Whatever else is in a picture would be taught as "nothing there", unless the
    pupil itself is quite sure of it, which is the likely reason why it forgot some (2026-12-23: things 50.7 -> 47.4, trucks -6.7). So a big model fills in the
    rest. What people marked or denied stays as they said, only the exact name comes from the big model, too: people call a pickup a car, for
    the model of the app it has always been a truck, and whoever hears both forgets which is which."""
    show.step("fill", "Ein großes Modell trägt ein, was sonst noch auf den Bildern ist", len(rows))
    big, added, renamed = YOLO(TEACHER), 0, 0
    assert list(big.names.values()) == NAMES
    for k in range(0, len(rows), 4):
        room()
        part, said = rows[k:k + 4], []
        for r, p in zip(part, big.predict([x["file"] for x in part], imgsz=640 if DEVICE == "cpu" else LOOK, conf=FILL, iou=.5, device=DEVICE, verbose=False)):
            H, W = p.orig_shape
            marked, more = r["marked"], []
            finds = [((x0 / W, y0 / H, (x1 - x0) / W, (y1 - y0) / H), q, c) for (x0, y0, x1, y1), q, c in zip(p.boxes.xyxy.tolist(), p.boxes.conf.tolist(), p.boxes.cls.int().tolist())]
            for b, q, c in finds:
                if r.get("own") and (c in KIND or any(i[0] == c and overlap(b, i[1:]) >= .3 for i in marked)): continue
                if c in KIND and (r["neg"] or q < .5 or any(i[0] == c or KIND.get(i[0]) == KIND[c] and overlap(b, i[1:]) >= .3 for i in marked)): continue
                more.append((c, q, b))
            called = [max(((overlap(b, i[1:]), c) for b, q, c in finds if q >= .5 and KIND.get(c) == KIND[i[0]]), default=(0, 0)) for i in marked]
            named = marked if r.get("own") else [[c if o >= .6 else i[0], *i[1:]] for i, (o, c) in zip(marked, called)]
            renamed += sum(a[0] != b[0] for a, b in zip(named, marked))
            r["items"] = named + [[c, *b] for c, _, b in more]
            added += len(more)
            said.append(more)
        show.count(len(part))
        if show.due():
            j = max(range(len(part)), key=lambda j: len(said[j]))
            show.put({"pic": part[j]["file"], "real": part[j]["marked"], "finds": said[j], "every": True, "title": "Von Menschen markiert, der Rest vom großen Modell"})
    print(f"the big model filled in {added} things on {len(rows)} pictures and gave {renamed} another name", flush=True)


def choose(lists, night, many, often):
    """Tonight's new pictures, `many` with a target ("pos") and `many` of which people said that there is none ("neg"): every night other ones.
    often: the kinds to look for on purpose, and what they are called in the lists. They take the place of others: vehicles that of
    pictures with a target, the look-alikes of weapons (nobody was asked about a weapon there) that of the "neg" ones."""
    def mix(ids):
        ids = sorted(ids)
        return random.Random(3).sample(ids, len(ids))
    turn = lambda ids, n: [ids[(night * n + j) % len(ids)] for j in range(min(n, len(ids)))]
    out = {k: turn(mix(lists[f"train_{k}"]), many[k]) for k in ("pos", "neg")}
    if often:
        every = {**lists["train_pos"], **lists.get("train_more", {})}
        place = "pos" if any(c in t for c in often for t in S["targets"].values()) else "neg"
        rest = int(many[place] * (1 - AIM))
        # Of 200000 pictures with people the steps stay as long as they were, or last night's would come again. The others are few: all get their turn.
        out[place] = out[place][:rest] if place == "pos" else turn(mix(lists["train_neg"]), rest)
        for names in often.values():
            out["pos"] += turn(mix(i for i, bs in every.items() if any(b[0] in names for b in bs)), int(many[place] * AIM / len(often)))
        out["pos"] = list(dict.fromkeys(out["pos"]))
        print("new pictures with", {c: sum(any(b[0] in names for b in every[i]) for i in out["pos"]) for c, names in often.items()}, "of", len(out["pos"]), flush=True)
    return out


# 1. New pictures: every night other ones, and look for mistakes.
start, planned = time.time(), hours
often = {c: set(S["classes"][c]) for c in S.get("often", [])}
todo = choose(lists, night, {"pos": int(FRESH * (1 - APART)), "neg": int(FRESH * APART)}, often)
lists["train_pos"].update(lists.pop("train_more", {}))
show.step("fetch", "Holt neue Bilder, die er noch nie gesehen hat" + ({"objects": ", jedes zweite gezielt mit Fahrzeugen und Zweirädern", "weapons": ", viele gezielt mit Dingen zum Verwechseln"}.get(subject, "")), sum(map(len, todo.values())))
rows = [r for k in ("pos", "neg") for r in prepare(todo[k], lists[f"train_{k}"], work / "fresh", k == "neg")]
model = state / "model.pt"
if START and not model.exists(): shutil.copy(START, model)
first = not model.exists()
trail = state / "trail.pt"
pupil = trail if trail.exists() else model
if first:
    print("no model yet: starts from", BASE); bad, good = rows, []
else:
    began = time.time()
    show.facts(missed=complete(rows))       # of every kind: overlooked, really there, reported wrongly
    pace = (time.time() - began) / max(1, len(rows))
    bad, good = [r for r in rows if r["errors"]], [r for r in rows if not r["errors"]]
print(f"{len(rows)} new pictures ({sum(r['neg'] for r in rows)} look-alikes), mistakes in {len(bad)}, {time.time() - start:.0f} s", flush=True)

# 2. Learn: tonight's mistakes, those of the nights before, and many more ordinary pictures, so that nothing is forgotten.
bad.sort(key=lambda r: -r.get("errors", 0))
old = [h for h in hard if h not in {r["id"] for r in bad}][-KEEP // 3:]
if old: show.step("fetch", "Holt Bilder, an denen er früher gescheitert ist", len(old))
again = [r for k in ("pos", "neg") for r in prepare([h for h in old if h in lists[f"train_{k}"]], lists[f"train_{k}"], work / "again", k == "neg")]
if again: complete(again)
learn = (bad[:KEEP // 3] + again)[:KEEP // 2]
learn += random.Random(night).sample(good, min(len(good), max(KEEP // 10, 3 * len(learn)), KEEP - len(learn)))
ours, whose = own.gather(OWN, work / "own", "learn", subject, NAMES) if not first else ([], {})
if ours:
    ours = random.Random(night).sample(ours, min(len(ours), max(10, KEEP // 10)))
    complete(ours, "Schaut sich an, was du im Prüfplatz korrigiert hast")
    print(f"{len(ours)} pictures of {whose['recordings']} released recordings, mistakes in {sum(bool(r['errors']) for r in ours)}, {whose['left_out']} recordings left out", flush=True)
    learn += ours
random.Random(night).shuffle(learn)
if TEACHER and not first:
    began = time.time()
    others(learn)
    hours = max(hours * .6, hours - (time.time() - began) / 3600)      # it takes this time from the learning, so that the night ends when it should
sharp = learn
show.facts(new=len(rows), without=sum(r["neg"] for r in rows), mistakes=len(bad), learn=len(learn), own=sum(bool(r.get("errors")) for r in learn), again=len(again), checked=0, yours=len(ours),
           things={t: sum(KIND.get(i[0]) == t for r in learn for i in r["items"]) for t in S["targets"]})
show.step("spoil", "Macht die Hälfte der Bilder absichtlich schlecht: verwackelt, dunkel, weit weg", len(learn) // 2)
fine = lambda r: bool(r.get("own") or zlib.crc32(f"{night} {r['id']}".encode()) % 2)         # our own look like the app's already
learn = [r for r in learn if fine(r)] + spoil([r for r in learn if not fine(r)], work / "rough")
if not first:
    fits = learning(planned, time.time() - start, pace, 2 * sum(min(CHECK, len(lists[f"gate_{k}"])) for k in ("pos", "neg")), len(WAYS))
    if "END" in os.environ: hours = fits    # only the PC has to be quiet at a fixed time
    print(f"prepared in {(time.time() - start) / 60:.0f} minutes, learns for {hours:.2f} of {planned:.2f} planned hours, {fits:.2f} would fit", flush=True)


def lay(rows, data):
    """The pictures the way the library wants them."""
    for k, r in enumerate(rows):
        part = "val" if k == 0 or zlib.crc32(r["id"].encode()) % 20 == 0 else "train"        # all cuts of a picture on the same side
        for kind in ("images", "labels"):
            (data / kind / part).mkdir(parents=True, exist_ok=True)
        name = Path(r["file"]).stem
        shutil.copy(r["file"], data / "images" / part / f"{name}.jpg")
        (data / "labels" / part / f"{name}.txt").write_text("\n".join(f"{c} {x + w / 2:.5f} {y + h / 2:.5f} {w:.5f} {h:.5f}" for c, x, y, w, h in r["items"]))
    (data / "data.yaml").write_text(json.dumps({"path": str(data.resolve()), "train": "images/train", "val": "images/val", "names": dict(enumerate(NAMES))}))
    return data


HOW = {"plain": "normal gelernt", "teacher": "mit Lehrer gelernt"}


def teach(way):
    """One way of learning, for its share of the hours; returns the file of the new model."""
    show.step("learn", "Lernt aus seinen Fehlern" if len(WAYS) == 1 else "Lernt auf dem normalen Weg" if way == "plain" else "Lernt mit einem großen Modell als Lehrer")
    # The teacher's pupil gets all pictures sharp and spoils half of them itself, because the teacher needs the sharp ones.
    data, share = lay(sharp if way == "teacher" else learn, work / f"data-{way}"), hours / len(WAYS)
    net, began = YOLO(BASE if first else pupil), time.time()

    def enough(trainer):                    # the program plans its steps with the time it has: not more than for ROUNDS rounds
        trainer.args.time = min(share, ROUNDS * (time.time() - trainer.train_time_start) / 3600 / (trainer.epoch + 1))
    if not small and not first: net.add_callback("on_train_epoch_end", enough)
    net.add_callback("on_train_batch_start", lambda trainer: room())
    net.add_callback("on_val_batch_start", lambda validator: room())
    show.lesson(net, way)
    if QUIET:                               # a rest after every step, so that the graphics card stays cooler and its fans slower
        step = [0.]
        net.add_callback("on_train_batch_start", lambda trainer: step.__setitem__(0, time.time()))

        def rest(trainer):
            shown = show.rest()
            time.sleep(max(0, min(5, QUIET * (time.time() - step[0] - shown)) - shown))
        net.add_callback("on_train_batch_end", rest)
    # Small groups, for 3 GB. It adds them up to 64 pictures before every change anyway, whatever their size.
    extra, batch = {}, {"objects": 8, "weapons": 12, "plates": 20, "faces": 12}[subject]
    if way == "teacher":
        import teacher
        if small: teacher.WARM = 4
        extra = {"trainer": teacher.Teaching, "distill_model": TEACHER}
        batch = 6                           # both of them must fit: 1.7 GB with 4 pictures, 3.0 with 8
    # Small steps: it already knows a lot, and the usual big first steps (warmup_bias_lr) would shake a finished model.
    # Strong changes of size and brightness, because the app sees things far away and at night.
    net.train(data=str(data / "data.yaml"), **({"epochs": 1} if small else {"time": share}), imgsz=SIZE, batch=batch, device=DEVICE, workers=4, optimizer="SGD",
              lr0=.01 if first else .002, warmup_epochs=.5, warmup_bias_lr=.1 if first else 0, scale=.8, degrees=10, hsv_v=.6, mosaic=.6, close_mosaic=1, cache=False,
              project=str((work / "runs").resolve()), name=way, exist_ok=True, plots=False, **extra)
    show.rest()
    print(f"{way}: {net.trainer.epoch + 1} rounds in {(time.time() - began) / 60:.0f} minutes" + (f", {show.shown} pictures for the control room took {show.cost:.1f} s of it" if show.on else ""), flush=True)
    show.cost = show.shown = 0
    globals()["learned"] = True
    best = Path(net.trainer.best)
    del net                                 # room on the graphics card for the next way
    gc.collect(); torch.cuda.empty_cache()
    return best


pupils = {}
for way in WAYS:
    try:
        pupils[way] = teach(way)
    except Exception as e:                  # one way must not cost the other its night
        if len(WAYS) == 1: raise
        print(f"{way}: FAILED, {type(e).__name__}: {e}", flush=True)
assert pupils
if len(pupils) > 1:                         # kept at once: if something stops the check, they can still be compared later
    (state / "ways").mkdir(exist_ok=True)
    for w, m in pupils.items(): shutil.copy(m, state / f"ways/{w}.pt")
new = next(iter(pupils.values()))


def middle(a, b, out):
    """The model halfway between two of the same kind."""
    one, two = YOLO(a), YOLO(b)
    mine, other = one.model.float().state_dict(), two.model.float().state_dict()
    one.model.load_state_dict({k: (v + other[k]) / 2 if v.is_floating_point() else other[k] for k, v in mine.items()})
    if one.ckpt: one.ckpt["ema"] = None                      # else it would be loaded instead of the new middle
    one.save(out)
    return out

# 3. Is it really better? On pictures that neither of the two has learned from.
show.step("fetch", "Holt die Prüfbilder, aus denen er nie lernt", sum(min(CHECK, len(lists[f"gate_{k}"])) for k in ("pos", "neg")))
gate = [r for k in ("pos", "neg") for r in prepare(list(lists[f"gate_{k}"])[:CHECK], lists[f"gate_{k}"], work / "gate", k == "neg", keep=True)]
show.step("spoil", "Macht von jedem Prüfbild eine schlechte Kopie", len(gate))
shaky = spoil(gate, work / "gate-rough")
show.facts(checked=len(gate) + len(shaky))
if first:
    show.step("check", "Prüfung: Wie viel findet das erste Modell?", len(gate + shaky))
    checked = [look(YOLO(new), gate + shaky, "Erstes Modell")] * 2
    sure, taken = None, True
    shutil.copy(new, state / "first.pt")
else:
    show.step("check", "Prüfung: Was findet das bisherige Modell?", len(gate + shaky))
    before, tried = look(YOLO(model), gate + shaky, "Bisheriges Modell"), {}
    for w, m in pupils.items():
        for way, m in ((w, m), (f"{w}, middle", middle(model, m, work / f"middle-{w}.pt"))):
            half = way.endswith("middle")
            show.step("check", f"Prüfung: {'Mitte aus altem und neuem Modell' if half else 'neues Modell'} gegen das bisherige" + (f" ({HOW[w]})" if len(pupils) > 1 else ""), len(gate + shaky))
            checked = [before, look(YOLO(m), gate + shaky, "Mitte aus alt und neu" if half else "Neues Modell", before)]
            tried[way] = (*compare(checked, copies=2, doubt=.025 / 2 / len(pupils)), checked, m)          # several chances, so less doubt for each
            print(way, tried[way][:2], flush=True)
    if len(pupils) > 1:                     # for the checks that a model has to pass before it gets into the app: has it forgotten other things?
        for w, t in tried.items(): shutil.copy(t[3], state / f"ways/{w.replace(', ', '-')}.pt")
    way = max(tried, key=lambda w: tried[w][0][1])
    if len(pupils) > 1:                     # the two ways against each other: the better one of each (as it learned, or the middle)
        a, b = (max((w for w in tried if w.split(",")[0] == p), key=lambda w: tried[w][0][1]) for p in pupils)
        a, b = tried[a][2][1], tried[b][2][1]
        duel = {"date": str(today), "hours": round(hours / len(WAYS), 2), "ways": list(pupils), "all": compare([a, b], copies=2), "sharp": compare([a[:len(gate)], b[:len(gate)]]), "poor": compare([a[len(gate):], b[len(gate):]]),
                "each_poor": {t: compare([a[len(gate):], b[len(gate):]], t)[0] for t in S["targets"]}}
        (state / f"duel-{today}.json").write_text(json.dumps(duel, indent=1))
    both, sure, checked, new = tried[way]
    taken = both[1] - both[0] >= .5 and sure[0] > 0
    if not (state / "first.pt").exists(): shutil.copy(model, state / "first.pt")
now, phone = (compare([c[part] for c in checked])[0] for part in (slice(len(gate)), slice(len(gate), None)))       # sharp and shaky
if first: both = now
each = {t: [round(x, 2) for x in compare([c[:len(gate)] for c in checked], t)[0]] for t in S["targets"]}
each_shaky = {t: [round(x, 2) for x in compare([c[len(gate):] for c in checked], t)[0]] for t in S["targets"]}
worse = [GERMAN[t] for t, (a, b) in each.items() if b < a - 1]
taken = taken and not worse
if taken: shutil.copy(new, model)
goes_on = not taken and not worse and both[1] >= both[0] - .5
if goes_on: shutil.copy(new, trail)
else: trail.unlink(missing_ok=True)
samples, which = own.gather(OWN, work / "samples", "test", subject, NAMES) if not first else ([], {})
yours = None
if samples:                                 # only told, it decides nothing
    show.step("check", "Prüfung an deinen eigenen Stichproben", 2 * len(samples))
    a = look(YOLO(START or state / "first.pt"), samples, "Modell in der App")
    yours = own.against(a, look(YOLO(new), samples, "Neues Modell", a), samples, SURE) | {"near": which["near"]}
if OWN and (ours or samples): own.note(OWN, subject, {"learned": {"recordings": whose.get("recordings", 0), "pictures": len(ours), "left_out": whose.get("left_out", 0)}, "measured": yours, "not_measured": which.get("left_out", 0)})
history.append({"yours": yours, "own": len(ours), "night": night + 1, "date": str(today), "new_pictures": len(rows), "with_mistakes": len(bad), "learned_from": len(learn), "way": WAYS[0] if first else way,
                "checked_on": len(gate), "before": round(now[0], 2), "after": round(now[1], 2), "shaky": [round(x, 2) for x in phone], "surely_between": sure and [round(x, 2) for x in sure], "each": each, "each_shaky": each_shaky, "taken": bool(taken)})
(state / "history.json").write_text(json.dumps(history, indent=1))
(state / "hard.json").write_text(json.dumps(list(dict.fromkeys(old + [r["id"] for r in bad[:KEEP // 3]]))[-KEEP:]))
say(f"### {title}: Nacht {night + 1}\n"
    f"{len(rows)} neue Bilder angesehen, bei {len(bad)} Fehler gemacht, aus {len(learn)} gelernt, auf {len(gate)} anderen geprüft.\n\n"
    + ("Erstes Modell, noch nichts zum Vergleichen: " if first else f"Gefunden vorher {now[0]:.1f} %, neu ")
    + f"**{now[1]:.1f} %**" + ("" if first else f" (Unterschied mit den verwackelten Bildern zu 95 % zwischen {sure[0]:+.1f} und {sure[1]:+.1f}" + ("; die Mitte aus altem und neuem Modell war besser als das neue" if way.endswith("middle") else "") + "). " + ("**Übernommen** als neuer Vorschlag." if taken else "**Nicht übernommen**, das alte Modell bleibt" + (f", weil schlechter bei: {', '.join(worse)}." if worse else ". Der neue Stand lernt morgen weiter." if goes_on else "."))))
say("\n| Prüfer für | vorher | neu |\n|---|---|---|\n" + "\n".join(f"| {t} | {a:.1f} % | {b:.1f} % |" for t, (a, b) in [*((GERMAN[t], x) for t, x in each.items()), ("alles auf schlechten Bildern (unscharf, dunkel, verwackelt)", phone), *((GERMAN[t] + " auf schlechten Bildern", x) for t, x in each_shaky.items() if len(each) > 1)]))
say("\n| Nacht | vorher | neu | übernommen |\n|---|---|---|---|\n" + "\n".join(f"| {h['date']} | {h['before']:.1f} % | {h['after']:.1f} % | {'ja' if h['taken'] else 'nein'} |" for h in history[-14:]))
if yours:
    say(f"\nAuf deinen eigenen Stichproben ({yours['recordings']} Aufnahmen, {yours['pictures']} Bilder): "
        + (f"von {yours['things']} Dingen findet das Modell in der App {yours['found'][0]:.0f} %, das neue {yours['found'][1]:.0f} %" + (f" (Unterschied zu 95 % zwischen {yours['between'][0]:+.0f} und {yours['between'][1]:+.0f})" if yours["between"] else " (zu wenige Aufnahmen für ein Urteil)") + "; " if yours["found"] else "")
        + f"falsche Funde auf 100 Bildern: {yours['wrong'][0]:.0f}, neu {yours['wrong'][1]:.0f}."
        + (f" {yours['near']} davon sind aus derselben Stunde wie Lernmaterial, das macht die Zahl eher zu gut." if yours["near"] else ""))
show.facts(before=now[0], after=now[1], poor=phone, taken=bool(taken))
show.step("done", "Fertig: " + ("erstes Modell" if first else "besser geworden, wird übernommen" if taken else "nicht besser, das bisherige Modell bleibt"))
print(f"RESULT done in {(time.time() - start) / 60:.0f} minutes")
