"""Night training: the recordings that a person has corrected on the page "Prüfplatz" and that somebody has released there after a second look
(server/review.py, `material`). They exist only on the user's own PC, and only there they are used; GitHub never sees them.

"learn" recordings (mistakes and alarms) are learned from, each picture once, like the others not more than ROUNDS times: people and vehicles
by whoever looks for them, and an alarm about a weapon that was none by the weapon finder, as a warning example. Real weapons are too few, and
nobody says there which kind it is. Not for faces and plates: these are masked in every recording.
"test" recordings (chosen at random) are never learned from. The new model and the one the app has are measured on them. That is only a
report, it decides nothing.

Two pieces of the same minutes would give the test away. So nothing is learned from a phone recording that touches a random one. A random one
from the same hour as something that was learned from is measured, but counted extra ("near"), because it may look much the same and make the new
model look a little too good. For street cameras the camera decides the pile, so that cannot happen there.

Whoever wants a last look before anything is used (tools/last_look.py) gives a go for each recording. As soon as review_go.json exists beside
the folder, a recording without a go, or changed since, counts as not released.

Where a person has only judged the frames and not marked what is missing ("keep"), nothing but these places is shown, the rest is covered:
otherwise somebody whom nobody marked would teach the model that nobody is there.
"""
import io
import json
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from crops import roi           # weapons/crops.py (path set in lists.py)

TOUCH, HOUR = 15, 3600          # seconds
HIGH, CUT = 110, (448, 800)     # as in night.py: people at least so high are cut out for the weapon finder, in this size


def recordings(folder):
    """Every recording with what is needed of it; what cannot be read is left out."""
    file, go, waits = Path(folder).parent / "review_go.json", None, 0
    if file.exists():
        try:
            go = dict(json.loads(file.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            go = {}             # not to be read: then nothing has a go
    for f in sorted(Path(folder).glob("*.json")):
        if f.name.endswith(".marks.json"):
            continue
        try:
            with open(f, encoding="utf-8") as x:
                head = json.loads(x.readline())
            marks = f.with_name(head["id"] + ".marks.json")
            m = json.loads(marks.read_text(encoding="utf-8")) if marks.exists() else {}
            free = go is None or bool(m) and go.get(head["id"]) == m.get("changed")
            waits += bool(m.get("ok") and m.get("material") and not free)
            yield {k: head[k] for k in ("id", "t", "seconds", "src", "use")} | {"ok": bool(m.get("ok")) and free, "material": m.get("material") or []}
        except (OSError, ValueError, KeyError):
            print("own:", f.name, "cannot be read", flush=True)
    if waits:
        print("own:", waits, "released recordings wait for the last look", flush=True)


def choose(every, use):
    """The released ones of this pile that do not give the test away."""
    close = lambda a, b, gap: a["src"] == b["src"] == "phone" and a["t"] < b["t"] + b["seconds"] + gap and b["t"] < a["t"] + a["seconds"] + gap
    mine = [h for h in every if h["ok"] and h["use"] == use and h["material"]]
    others = [h for h in every if h["use"] != use and (use == "learn" or h["ok"] and h["material"])]       # a random one may still be released later
    return [{**h, "near": any(close(h, o, HOUR) for o in others)} for h in mine if not any(close(h, o, TOUCH) for o in others)], len(mine)


def paint(im, boxes):
    """Hides places in the colour of what is around them: nothing is taught there, neither "this is one" nor "this is none"."""
    W, H = im.size
    for x, y, w, h in boxes:
        a, b, c, d = max(0, int(x * W)), max(0, int(y * H)), min(W, int((x + w) * W) + 1), min(H, int((y + h) * H) + 1)
        if c <= a or d <= b:
            continue
        gx, gy = max(3, (c - a) // 5), max(3, (d - b) // 5)
        left, top = max(0, a - gx), max(0, b - gy)
        part = np.asarray(im.crop((left, top, min(W, c + gx), min(H, d + gy))))
        ring = np.ones(part.shape[:2], bool)
        ring[b - top:d - top, a - left:c - left] = False
        ImageDraw.Draw(im).rectangle((a, b, c - 1, d - 1), fill=tuple(int(v) for v in np.median(part[ring] if ring.any() else part.reshape(-1, 3), axis=0)))
    return im


def cover(im, keep):
    """Everything but these places in one colour. They keep their size and place, as the app would see them."""
    W, H = im.size
    flat = Image.new("RGB", im.size, tuple(int(v) for v in np.median(np.asarray(im).reshape(-1, 3), axis=0)))
    for x, y, w, h in keep:
        a = (max(0, int(x * W)), max(0, int(y * H)), min(W, int((x + w) * W) + 1), min(H, int((y + h) * H) + 1))
        flat.paste(im.crop(a), a[:2])
    return flat


def gather(folder, out, use, subject, names):
    """Pictures the way night.py wants them: [{file, id, neg, own, rec, items: [[class, x, y, w, h]]}], and how many recordings they are from."""
    chosen, released = choose(list(recordings(folder)), use) if folder and subject in ("objects", "weapons") else ([], 0)
    rows, used = [], []
    out.mkdir(parents=True, exist_ok=True)
    for h in chosen:
        try:
            raw = (Path(folder) / f"{h['id']}.bin").read_bytes()
        except OSError:                     # deleted a moment ago
            continue
        before = len(rows)
        for m in h["material"]:
            if subject == "weapons" and (m["weapon"] or use == "learn" and not m["alarms"]):
                continue
            im = paint(Image.open(io.BytesIO(raw[m["at"]:m["at"] + m["len"]])).convert("RGB"), m["hide"])
            if "keep" in m:
                around = [[a[0] - .1 * a[2], a[1] - .1 * a[3], 1.2 * a[2], 1.2 * a[3]] for a in m["alarms"]] if subject == "weapons" else m["keep"]
                if not around:
                    continue
                im = cover(im, around)
            W, H = im.size

            def save(pic, items, part=""):
                f = out / f"own-{h['id']}-{m['k']}{part}.jpg"
                pic.save(f, quality=95)
                rows.append({"file": str(f), "id": f"own/{h['id']}", "rec": h["id"], "own": True, "neg": subject == "weapons", "items": items})
            save(im, [] if subject == "weapons" else [[names.index(i[0]), *i[1:]] for i in m["items"] if i[0] in names])
            people = sorted((i[1:] for i in m["items"] if i[0] == "person" and i[4] * H >= HIGH), key=lambda b: -b[2] * b[3])[:2] if subject == "weapons" and "keep" not in m else []
            for n, p in enumerate(people):
                x, y, w, hh = roi(p, W, H)
                if use == "test" or any(x < a[0] + a[2] / 2 < x + w and y < a[1] + a[3] / 2 < y + hh for a in m["alarms"]):
                    save(im.crop((int(x * W), int(y * H), int((x + w) * W), int((y + hh) * H))).resize(CUT, Image.BILINEAR), [], f"-{n}")
        if len(rows) > before:
            used.append(h["id"])
    return rows, {"recordings": len(used), "pictures": len(rows), "left_out": released - len(chosen), "near": sum(h["near"] for h in chosen if h["id"] in used), "ids": used}


def against(old, new, rows, sure):
    """Two models on the same pictures: how much of what people marked they find, and wrong finds per 100 pictures. How much of the
    difference may be chance is told by drawing whole recordings again, because the pictures of one of them are much alike."""
    recs = sorted({r["rec"] for r in rows})
    t = np.zeros((len(recs), 6))            # things, found by the old one, by the new one, pictures, wrong of the old one, of the new one
    for a, b, r in zip(old, new, rows):
        t[recs.index(r["rec"])] += (len(a["found"]), sum(q >= sure for _, q in a["found"]), sum(q >= sure for _, q in b["found"]),
                                    1, sum(q >= sure for _, q in a["wrong"]), sum(q >= sure for _, q in b["wrong"]))
    rng, n, whole = np.random.default_rng(1), len(recs), t.sum(0)
    drawn = [t[rng.integers(0, n, n)].sum(0) for _ in range(1000)]
    share = lambda s, k: 100 * s[k] / max(1, s[0])
    gain = [share(s, 2) - share(s, 1) for s in drawn if s[0]] if n >= 5 else []             # less than five recordings: nobody can say
    return {"recordings": n, "pictures": int(whole[3]), "things": int(whole[0]), "found": [round(share(whole, k), 1) for k in (1, 2)] if whole[0] else None,
            "between": [round(float(np.percentile(gain, p)), 1) for p in (2.5, 97.5)] if gain else None, "wrong": [round(100 * whole[k] / whole[3], 1) for k in (4, 5)]}


def note(folder, subject, what):
    """Tells the control room what was done with the recordings."""
    f = Path(folder).parent / "review_used.json"
    try:
        all_ = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        all_ = {}
    all_[subject] = {"t": round(time.time()), **what}
    new = f.with_suffix(".new")
    new.write_text(json.dumps(all_), encoding="utf-8")
    new.replace(f)
