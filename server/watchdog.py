"""The watchdog ("Fehler-Wächter"): looks at the masked live picture with much bigger models than a phone can run and notes where
the phone was probably wrong. Started by watch.py, needs a Python with PyTorch and ultralytics (see README).

It talks to the server through its standard input and output only: no network, no token, and it stores nothing itself.
  in : 4 bytes length + JSON {uid, t, items, arms, exact, strict, picture}, 4 bytes length + JPEG
  out: one line of JSON per picture {uid, found: [...], ms, count: the hit rate in this picture (quality.py), light}

It is a second opinion, not the truth: a mistake is only noted when it stays for a while, and people can say "right" or "wrong".
Nobody is recognised here, and a kept picture gets every head and plate masked once more before it leaves this process.
"""
import base64
import io
import json
import math
import os
import struct
import sys
import time
from pathlib import Path

VEHICLES = {"car": "car", "truck": "car", "bus": "car", "train": "car", "motorcycle": "bike", "bicycle": "bike"}
# Harmless things that the phone has taken for weapons before (names of the big model).
HARMLESS = {"cell phone", "remote", "bottle", "cup", "book", "umbrella", "hair drier", "toothbrush", "mouse", "keyboard", "laptop",
            "handbag", "backpack", "banana", "wine glass", "tennis racket", "skateboard", "tie", "spoon", "fork", "teddy bear"}
HIGH, SIDE = 40, 14   # smaller things (points in the live picture) are not held against the phone
QUIET = 12.0          # seconds until the same mistake in the same place is noted again
# How likely a suspicion is right, given how sure the two big models are: offset, first model, second model (log odds). MISSED is fitted on
# the practice scenes of tools/watch/video.py, FALSE with tools/watch/measure.py, both against what people have marked.
MISSED, FALSE = (1.12, .65, .76), (-1.67, .24, -.87)
BEFORE = {"missed": -1.0, "false": -1.6}      # and before looking at all: most suspicions are none
# Looks a moment apart are no independent witnesses, so each one counts only in part. Noted from this log odds on, after so many looks.
PART, LOOKS = .5, 3
ENOUGH = {"missed": 2.8}      # the only kind that is often wrong; for all others:
ENOUGH_ELSE = 1.2
# The look back: if the phone itself shows somebody in this place right after, there was somebody even where the big models were unsure
# (from FAINT on). That it showed somebody there before has not helped in the measurement.
FAINT, EARLIER, LATER = .15, 0., 1.5
# "There is nothing" is said later and only when no big model ever saw anything at this frame of the phone, not even faintly.
NOTHING, LOOKS_FALSE = .3, 3


def sort_of(label, kind=None):
    if label == "person" or kind == "person":
        return "person"
    return VEHICLES.get(label)


def overlap(a, b):
    w, h = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]), min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    i = max(0., w) * max(0., h)
    return i / max(1e-9, a[2] * a[3] + b[2] * b[3] - i)


def inside(a, b):
    """Share of a that lies in b."""
    w, h = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]), min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    return max(0., w) * max(0., h) / max(1e-9, a[2] * a[3])


def touch(a, b, near=.3):
    return overlap(a, b) >= near or inside(a, b) > .7 or inside(b, a) > .7


def odds(c):
    return math.log(max(c, .03) / (1 - min(c, .97)))


def opinion(weights, seen):
    """Log odds that the suspicion is right, from what each big model says."""
    a, b = (seen[0], seen[1]) if len(seen) > 1 else (seen[0], seen[0])
    return weights[0] + weights[1] * odds(a) + weights[2] * odds(b)


def compare(items, judges, W, H, exact=True, least=(SIDE, HIGH)):
    """What the phone showed against what each big model sees in the same picture. Returns suspicions, one picture only: Memory decides.
    items: [{kind, label, conf, sure, box}], judges: one list [(label, conf, box)] per big model, boxes 0…1 from the top left."""
    phone = [(sort_of(i["label"], i["kind"]), i) for i in items]
    phone = [(s, i) for s, i in phone if s]
    near = .3 if exact else .1                      # an older app sends its boxes a moment before or after the picture
    best = lambda o, sort, box, least: max((c for l, c, b in o if sort_of(l) == sort and overlap(b, box) >= least), default=0.)
    out, taken = [], []
    for o in judges:
        for label, conf, box in sorted(o, key=lambda x: -x[1]):
            sort = sort_of(label)
            if not sort or conf < FAINT or box[3] * H < least[1] or box[2] * W < least[0] or any(s == sort and overlap(b, box) >= .5 for s, b in taken):
                continue
            taken.append((sort, box))
            # A thing cut off by the edge of the picture is not held against the phone.
            cut = min(box[0], box[1], 1 - box[0] - box[2], 1 - box[1] - box[3]) < .004 and (box[2] * W < 60 or box[3] * H < 90)
            seen = [best(j, sort, box, .5) for j in judges]
            same = [i for s, i in phone if s == sort and touch(i["box"], box, near)]
            if not same and not cut:
                other = [i for s, i in phone if s != sort and overlap(i["box"], box) >= .5 and i.get("sure")]
                out.append({"kind": "mixup" if other else "missed", "label": label, "was": other[0]["label"] if other else "", "odds": opinion(MISSED, seen), "box": box})
            elif exact and same and min(seen) >= .6:
                near_by = max(same, key=lambda i: overlap(i["box"], box))
                if overlap(near_by["box"], box) < .4 and not any(overlap(near_by["box"], b) >= .6 for l, c, b in o if c >= .3):
                    out.append({"kind": "shifted", "label": label, "was": "", "odds": .5, "box": box})
    for s, i in phone:
        if not i.get("sure") or i["box"][3] * H < least[1] or i["box"][2] * W < least[0]:
            continue
        seen = [max((c for l, c, b in j if sort_of(l) and touch(b, i["box"], near)), default=0.) for j in judges]
        if max(seen) < NOTHING:
            what = max(((c, l) for l, c, b in judges[0] if not sort_of(l) and overlap(b, i["box"]) >= .4 and c >= .4), default=(0, ""))[1]
            out.append({"kind": "false", "label": i["label"], "was": what, "odds": opinion(FALSE, seen) - .93 * odds(i.get("conf") or .5) + (.7 if what else 0), "box": i["box"], "id": i.get("id")})
    for k, (s, i) in enumerate(phone):
        for s2, j in phone[k + 1:]:
            if s == s2 and overlap(i["box"], j["box"]) >= .6:
                if sum(c >= .3 and overlap(b, i["box"]) >= .5 for l, c, b in judges[0] if sort_of(l) == s) <= 1:
                    out.append({"kind": "double", "label": i["label"], "was": "", "odds": .5, "box": i["box"]})
    return out


def backed(items, judges):
    """The phone's frames at which a big model sees the same sort of thing: these are real, whatever later pictures say."""
    return {i.get("id") for i in items if i.get("id") is not None and any(
        c >= NOTHING and sort_of(l) == sort_of(i["label"], i["kind"]) and overlap(b, i["box"]) >= .4 for j in judges for l, c, b in j)}


def arms(alarms, judges):
    """The phone says "possible weapon": what does the big model see there?"""
    out = []
    for a in alarms:
        x, y, w, h = a["box"]
        around = (x - w * .3, y - h * .3, w * 1.6, h * 1.6)
        seen = [(c, l) for l, c, b in judges[0] if l in HARMLESS and c >= .45
                and overlap(b, a["box"]) >= .25 or l in HARMLESS and c >= .6 and inside(b, around) > .8 and inside(a["box"], b) > .5]
        if seen and not any(l == "knife" and c >= .3 and overlap(b, a["box"]) >= .2 for l, c, b in judges[0]):
            out.append({"kind": "weapon", "label": a["label"], "was": max(seen)[1], "odds": odds(max(seen)[0]), "box": a["box"]})
    return out


class Memory:
    """A suspicion becomes a mistake when enough speaks for it over time (Wald's sequential test, as in the app): one bad picture is no
    mistake, and the big models blink, too."""

    def __init__(self, part=PART, enough=None, looks=LOOKS, earlier=EARLIER, later=LATER, looks_false=LOOKS_FALSE):
        self.real, self.looks_false, self.at, self.gap = {}, looks_false, None, 0.
        self.open, self.shown, self.part, self.enough, self.looks, self.earlier, self.later = [], [], part, {**ENOUGH, **(enough or {})}, looks, earlier, later

    def look(self, suspicions, t, strict=None, items=(), real=()):
        """items: what the phone shows right now, for the look back; real: the ids of those that a big model sees, too."""
        # A busy graphics card (training) leaves seconds between two looks: then a suspicion has to wait longer, too.
        self.gap, self.at = min(6., t - self.at) if self.at else 0., t
        self.real = {i: at for i, at in self.real.items() if t - at < 30} | {i: t for i in real}
        suspicions = [s for s in suspicions if s["kind"] != "false" or s.get("id") not in self.real]
        new, phone = [], [(sort_of(i["label"], i["kind"]), i["box"]) for i in items]
        showed = lambda rows, sort, box: any(s == sort and overlap(b, box) >= .3 for s, b in rows)
        for s in suspicions:
            sort = sort_of(s["label"])
            old = max((o for o in self.open if o["kind"] == s["kind"] and sort_of(o["label"]) == sort and o.get("t") != t and overlap(o["box"], s["box"]) >= .3),
                      key=lambda o: overlap(o["box"], s["box"]), default=None)      # in a crowd: the best match, one for each
            start = BEFORE.get(s["kind"], 0.)
            if old is None:
                before = s["kind"] == "missed" and any(showed(rows, sort, s["box"]) for _, rows in self.shown)
                old = {"kind": s["kind"], "label": s["label"], "since": t, "looks": 0, "noted": False, "sum": start + (self.earlier if before else 0)}
                self.open.append(old)
            old.update(box=s["box"], t=t, was=s["was"] or old.get("was", ""))
            old["looks"] += 1
            old["sum"] = min(5., max(-2., old["sum"] + self.part * (s["odds"] - start)))
            self.note(old, strict, new)
        for o in self.open:
            if o["t"] != t:
                if o["kind"] == "missed" and not o.get("back") and showed(phone, sort_of(o["label"]), o["box"]):
                    o["back"] = True                # there they are again
                    o["sum"] = min(5., o["sum"] + self.later)
                    self.note(o, strict, new, late=True)
                o["sum"] -= .5                      # the phone has it right again, or the big models no longer see it either
        self.open = [o for o in self.open if (t - o["t"] < QUIET if o["noted"] else t - o["t"] < max(1.7, 1.5 * self.gap))]
        self.shown = [(at, rows) for at, rows in self.shown if t - at < 2.5] + [(t, phone)]
        return new

    def note(self, o, strict, new, late=False):
        # Said with half the log odds: about four of five are right in the measurement, not 95 of 100.
        if not o["noted"] and o["looks"] >= (self.looks_false if o["kind"] == "false" else self.looks) and o["sum"] >= self.enough.get(o["kind"], ENOUGH_ELSE) + 4 * (strict or {}).get(o["kind"], 0):
            o["noted"] = True
            new.append({k: o[k] for k in ("kind", "label", "was", "box")} | {"conf": round(1 / (1 + math.exp(-o["sum"] / 2)), 2), "seconds": round(o["t"] - o["since"], 1), "late": late})


BANDS = ((1, 2), (3, 4), (5, 6), (7, 9), (10, 13), (14, 18), (19, 26), (27, 40))


def stripes(gray):
    """How the contrast of a plate is spread over coarse and fine stripes: writing has many fine upright strokes, a mosaic only
    about seven blocks. One number per band (stripes per plate width), then the same for rows, compared with the whole."""
    import cv2
    import numpy as np
    g = cv2.resize(gray, (96, 32), interpolation=cv2.INTER_AREA if gray.shape[1] > 96 else cv2.INTER_LINEAR).astype(np.float32)
    g = (g - g.mean()) / (g.std() + 3)
    across = (np.abs(np.fft.rfft(g * np.hanning(96), axis=1)) ** 2).mean(0)
    down = (np.abs(np.fft.rfft(g * np.hanning(32)[:, None], axis=0)) ** 2).mean(1)
    return np.log(np.array([across[a:b + 1].sum() for a, b in BANDS] + [down[a:b + 1].sum() for a, b in ((1, 2), (3, 4), (5, 8), (9, 14))]) + 1)


# Fitted with tools/watch/plates.py on public pictures: offset, then one weight per band.
READ = (-3.18, -.472, -.864, .248, 1.617, 1.053, .088, .264, -.066, -.508, 2.097, -1.215, -.955)


def readable(gray):
    """Above 0: the writing is still there; the more, the surer."""
    return READ[0] + float(sum(w * v for w, v in zip(READ[1:], stripes(gray))))


class Eyes:
    """The big models on the graphics card (or, slowly, on the processor)."""
    def __init__(self, folder):
        import torch
        if getattr(torch.version, "hip", None):     # AMD on Windows: its own batch norm cannot be built there (ROCm/rocm-libraries#15862)
            torch.batch_norm = lambda *a, _old=torch.batch_norm: torch.native_batch_norm(*a[:-1])[0] if a[0].is_cuda else _old(*a)
        from ultralytics import RTDETR, YOLO
        self.device = 0 if torch.cuda.is_available() else "cpu"
        # Looking at 1536 points, more than the picture has, is what makes the difference: in the hardest test video this model then
        # sees 215 instead of 18 of the 338 people that the phone missed (tools/watch/video.py).
        self.big = [(YOLO(str(folder / "yolo26x.pt")), 1536)]
        if (folder / "rtdetr-x.pt").exists():
            self.big.append((RTDETR(str(folder / "rtdetr-x.pt")), 640))
        own = Path(__file__).resolve().parent.parent / "tools/models/plates.pt"
        self.plates = YOLO(str(own)) if own.exists() else None

    def _run(self, net, pic, size, conf, square=False):
        r = net.predict(pic, imgsz=size, conf=conf, rect=not square, iou=.5, device=self.device, verbose=False, max_det=100, quantize=16 if self.device != "cpu" else 32)[0]
        return [(r.names[int(c)], q, (x - w / 2, y - h / 2, w, h)) for (x, y, w, h), q, c in
                zip(r.boxes.xywhn.tolist(), r.boxes.conf.tolist(), r.boxes.cls.tolist())]

    def look(self, pic, size=None):
        """pic: BGR array. One list of (name, confidence, box) per big model. size: another one for the first model (smaller pictures)."""
        return [self._run(net, pic, size if size and k == 0 else own, .05) for k, (net, own) in enumerate(self.big)]

    def _near_cars(self, pic, cars, square=False, sure=.25, most=3, least=60):
        """Every plate on the largest vehicles: confidence, box, and the piece of the picture. square: always the same size of input,
        because an AMD card needs seconds to prepare for every new one."""
        H, W = pic.shape[:2]
        for _, c, (x, y, w, h) in sorted(cars, key=lambda v: -v[2][2] * v[2][3])[:most]:
            if h * H < least:
                continue
            x0, y0, x1, y1 = (int(max(0, x - .06 * w) * W), int(max(0, y - .06 * h) * H), int(min(1, x + 1.06 * w) * W), int(min(1, y + 1.06 * h) * H))
            crop = pic[y0:y1, x0:x1]
            # This finder has learned from many look-alikes and is modest: of its finds from 0.25 on, 9 of 10 are plates (tools/plates/check.py).
            for _, q, (a, b, pw, ph) in self._run(self.plates, crop, 640, sure, square):
                cw, ch = x1 - x0, y1 - y0
                yield q, ((x0 + a * cw) / W, (y0 + b * ch) / H, pw * cw / W, ph * ch / H), \
                    crop[int(max(0, b) * ch):int((b + ph) * ch) + 1, int(max(0, a) * cw):int((a + pw) * cw) + 1]

    def plates_in(self, pic, cars):
        """For masking: rather one too many."""
        return [("plate", q, box) for q, box, _ in self._near_cars(pic, cars, True, .08, 6, 40)]

    def open_plates(self, pic, cars):
        """Plates that can still be read although the phone should have masked them (from 36 points on: smaller ones nobody can read)."""
        import cv2
        return [{"kind": "plate", "label": "plate", "was": "", "odds": odds(q) + 1.1, "box": box} for q, box, part in self._near_cars(pic, cars)
                if box[2] * pic.shape[1] >= 36 and part.size and readable(cv2.cvtColor(part, cv2.COLOR_BGR2GRAY)) > 0]


def hide(pic, x, y, w, h):
    """Masks a part of the picture (0…1) with a coarse mosaic, in place."""
    import cv2
    H, W = pic.shape[:2]
    x0, y0, x1, y1 = max(0, int(x * W)), max(0, int(y * H)), min(W, int((x + w) * W) + 1), min(H, int((y + h) * H) + 1)
    if x1 - x0 > 1 and y1 - y0 > 1:
        small = cv2.resize(pic[y0:y1, x0:x1], (5, 5), interpolation=cv2.INTER_AREA)
        pic[y0:y1, x0:x1] = cv2.resize(small, (x1 - x0, y1 - y0), interpolation=cv2.INTER_NEAREST)


def safe_picture(pic, judges, found, plates):
    """The picture for the log: every head and every plate is masked (again), then the places are marked."""
    import cv2
    pic = pic.copy()
    H, W = pic.shape[:2]
    for o in judges:
        for label, c, (x, y, w, h) in o:
            if label == "person" and c >= .15:
                hide(pic, x, y, w, min(h, max(h * .28, w * W / H * .6)))          # standing: the upper quarter; sitting or cut off: more
    for p in plates:
        x, y, w, h = p["box"]
        hide(pic, x - w * .1, y - h * .2, w * 1.2, h * 1.4)
    for f in found:
        x, y, w, h = f["box"]
        cv2.rectangle(pic, (int(x * W), int(y * H)), (int((x + w) * W), int((y + h) * H)), (60, 90, 255), 2)
    ok, jpeg = cv2.imencode(".jpg", pic, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return base64.b64encode(jpeg.tobytes()).decode() if ok else None


def main():
    # Whatever the libraries print must not end up between the answers.
    answers = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)
    say = lambda d: (answers.write(json.dumps(d) + "\n"), answers.flush())
    import cv2
    import numpy as np
    import quality
    eyes, memory, last = Eyes(Path(sys.argv[1])), {}, {}
    say({"ready": True, "card": str(eyes.device) != "cpu", "models": len(eyes.big)})
    source = sys.stdin.buffer
    while True:
        head = source.read(4)
        if len(head) < 4:
            return
        job = json.loads(source.read(struct.unpack(">I", head)[0]))
        raw = source.read(struct.unpack(">I", source.read(4))[0])
        start = time.time()
        pic = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
        if pic is None:
            say({"uid": job["uid"], "found": [], "ms": 0})
            continue
        H, W = pic.shape[:2]
        judges, strict = eyes.look(pic), job.get("strict") or {}
        cars = [j for j in judges[0] if VEHICLES.get(j[0]) == "car" and j[1] >= .4]
        plates = eyes.open_plates(pic, cars) if eyes.plates and cars else []
        doubts = compare(job["items"], judges, W, H, job["exact"]) + arms(job.get("arms") or [], judges) + plates
        found = memory.setdefault(job["uid"], Memory()).look(doubts, job["t"], strict, job["items"], backed(job["items"], judges))
        if found:
            gray = cv2.cvtColor(pic, cv2.COLOR_BGR2GRAY)
            seen = {"light": round(float(gray.mean()) / 255, 2), "sharp": round(float(cv2.Laplacian(cv2.resize(gray, (320, 320 * H // W)), cv2.CV_32F).var()), 0),
                    "people": sum(l == "person" and c >= .5 for l, c, _ in judges[0]), "cars": len(cars)}
            for f in found:
                f.update(seen, px=[round(f["box"][2] * W), round(f["box"][3] * H)], box=[round(v, 4) for v in f["box"]])
            if job.get("picture"):
                now = [f for f in found if not f["late"]]
                if now:
                    now[0]["jpeg"] = safe_picture(pic, judges, now, plates)
                elif job["uid"] in last:            # noticed when looking back: the picture before this one shows it
                    found[0]["jpeg"] = safe_picture(*last[job["uid"]][:2], found, last[job["uid"]][2])
        last[job["uid"]] = (pic, judges, plates)    # in memory only
        # The boxes of older apps belong to a moment before or after the picture: nothing to count there.
        count = quality.look(job["items"], judges, W, H) if job["exact"] else None
        say({"uid": job["uid"], "found": found, "ms": round((time.time() - start) * 1000), "doubts": len(doubts), "count": count, "light": round(float(pic.mean()) / 255, 2), "size": [W, H],
             "big": [[label, round(q, 2), *(round(v, 3) for v in box)] for label, q, box in judges[0] if q >= .5 and (label == "person" or label in VEHICLES)][:40]})        # for the page "Agents"


if __name__ == "__main__":
    main()
