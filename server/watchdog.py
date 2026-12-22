"""The watchdog ("Fehler-Wächter"): looks at the masked live picture with much bigger models than a phone can run and notes where
the phone was probably wrong. Started by watch.py, needs a Python with PyTorch and ultralytics (see README).

It talks to the server through its standard input and output only: no network, no token, and it stores nothing itself.
  in : 4 bytes length + JSON {uid, t, items, arms, exact, strict, picture}, 4 bytes length + JPEG
  out: one line of JSON per picture {uid, found: [...], ms}

It is a second opinion, not the truth: a mistake is only noted when it stays for a while, and people can say "right" or "wrong".
Nobody is recognised here, and a kept picture gets every head and plate masked once more before it leaves this process.
"""
import base64
import io
import json
import os
import struct
import sys
import time
from pathlib import Path

VEHICLES = {"car": "car", "truck": "car", "bus": "car", "train": "car", "motorcycle": "bike", "bicycle": "bike"}
# Harmless things that the phone has taken for weapons before (names of the big model).
HARMLESS = {"cell phone", "remote", "bottle", "cup", "book", "umbrella", "hair drier", "toothbrush", "mouse", "keyboard", "laptop",
            "handbag", "backpack", "banana", "wine glass", "tennis racket", "skateboard", "tie", "spoon", "fork", "teddy bear"}
SURE = .60            # the big models are this sure that something is there: the phone should have seen it
NOTHING = .10         # ... and not even this sure: there is nothing
HIGH, SIDE = 40, 14   # smaller things (points in the live picture) are not held against the phone
HITS, STAY = 3, 1.5   # pictures in a row, and seconds, before something counts as a mistake
QUIET = 12.0          # seconds until the same mistake in the same place is noted again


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


def compare(items, judges, W, H, exact=True, strict=None):
    """What the phone showed against what each big model sees in the same picture. Returns suspicions, one picture only.
    items: [{kind, label, conf, sure, box}], judges: one list [(label, conf, box)] per big model, boxes 0…1 from the top left."""
    strict = strict or {}
    need = lambda k: min(.92, SURE + strict.get(k, 0))
    phone = [(sort_of(i["label"], i["kind"]), i) for i in items]
    phone = [(s, i) for s, i in phone if s]
    near = .3 if exact else .1                      # an older app sends its boxes a moment before or after the picture
    touch = lambda a, b: overlap(a, b) >= near or inside(a, b) > .7 or inside(b, a) > .7
    first, others, out = judges[0], judges[1:], []
    for label, conf, box in first:
        sort = sort_of(label)
        if not sort or box[3] * H < HIGH or box[2] * W < SIDE:
            continue
        # Every big model must see it. The lowest opinion counts.
        agree = min([conf] + [max([c for l, c, b in o if sort_of(l) == sort and overlap(b, box) >= .5], default=0.) for o in others])
        # A thing cut off by the edge of the picture is not held against the phone.
        cut = min(box[0], box[1], 1 - box[0] - box[2], 1 - box[1] - box[3]) < .004 and (box[2] * W < 60 or box[3] * H < 90)
        same = [i for s, i in phone if s == sort and touch(i["box"], box)]
        if not same and not cut:
            other = [i for s, i in phone if s != sort and overlap(i["box"], box) >= .5 and i.get("sure")]
            kind = "mixup" if other else "missed"
            if agree >= need(kind):
                # Many people close together: the phone may show one of them, which is no mistake worth a note.
                out.append({"kind": kind, "label": label, "was": other[0]["label"] if other else "", "conf": agree, "box": box})
        elif exact and same and agree >= need("shifted"):
            best = max(same, key=lambda i: overlap(i["box"], box))
            if overlap(best["box"], box) < .4 and not any(overlap(best["box"], b) >= .6 for l, c, b in first if c >= .3):
                out.append({"kind": "shifted", "label": label, "was": "", "conf": agree, "box": box})
    for s, i in phone:
        if not i.get("sure") or i["box"][3] * H < HIGH or i["box"][2] * W < SIDE:
            continue
        seen = max((c for o in judges for l, c, b in o if sort_of(l) and touch(b, i["box"])), default=0.)
        if seen < NOTHING - strict.get("false", 0) / 5:
            what = max(((c, l) for l, c, b in first if not sort_of(l) and overlap(b, i["box"]) >= .4 and c >= .4), default=(0, ""))[1]
            out.append({"kind": "false", "label": i["label"], "was": what, "conf": 1 - seen, "box": i["box"]})
    for k, (s, i) in enumerate(phone):
        for s2, j in phone[k + 1:]:
            if s == s2 and overlap(i["box"], j["box"]) >= .6:
                real = sum(c >= .3 and overlap(b, i["box"]) >= .5 for l, c, b in first if sort_of(l) == s)
                if real <= 1:
                    out.append({"kind": "double", "label": i["label"], "was": "", "conf": .8, "box": i["box"]})
    return out


def arms(alarms, judges, strict=None):
    """The phone says "possible weapon": what does the big model see there?"""
    out = []
    for a in alarms:
        x, y, w, h = a["box"]
        around = (x - w * .3, y - h * .3, w * 1.6, h * 1.6)
        seen = [(c, l) for l, c, b in judges[0] if l in HARMLESS and c >= .45 + (strict or {}).get("weapon", 0)
                and overlap(b, a["box"]) >= .25 or l in HARMLESS and c >= .6 and inside(b, around) > .8 and inside(a["box"], b) > .5]
        if seen and not any(l == "knife" and c >= .3 and overlap(b, a["box"]) >= .2 for l, c, b in judges[0]):
            out.append({"kind": "weapon", "label": a["label"], "was": max(seen)[1], "conf": max(seen)[0], "box": a["box"]})
    return out


class Memory:
    """A suspicion becomes a mistake when it stays: one bad picture is no mistake, and the big models blink, too."""

    def __init__(self):
        self.open = []

    def look(self, suspicions, t):
        new = []
        for s in suspicions:
            old = next((o for o in self.open if o["kind"] == s["kind"] and o["label"] == s["label"] and overlap(o["box"], s["box"]) >= .25), None)
            if old is None:
                old = {"kind": s["kind"], "label": s["label"], "since": t, "hits": 0, "misses": 0, "noted": False, "confs": []}
                self.open.append(old)
            elif old.get("t") == t:
                continue
            old.update(box=s["box"], t=t, was=s["was"] or old.get("was", ""))
            old["hits"], old["misses"] = old["hits"] + 1, 0
            old["confs"].append(s["conf"])
            if not old["noted"] and old["hits"] >= HITS and t - old["since"] >= STAY:
                old["noted"] = True
                new.append({k: old[k] for k in ("kind", "label", "was", "box")} | {"conf": round(sum(old["confs"]) / len(old["confs"]), 2),
                                                                                   "seconds": round(t - old["since"], 1)})
        for o in self.open:
            if o["t"] != t:
                o["misses"] += 1
        self.open = [o for o in self.open if (t - o["t"] < QUIET if o["noted"] else o["misses"] < 2 and t - o["t"] < 4)]
        return new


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
        self.big = [(YOLO(str(folder / "yolo26x.pt")), 1024)]
        if (folder / "rtdetr-x.pt").exists():
            self.big.append((RTDETR(str(folder / "rtdetr-x.pt")), 640))
        own = Path(__file__).resolve().parent.parent / "tools/models/plates.pt"
        self.plates = YOLO(str(own)) if own.exists() else None

    def _run(self, net, pic, size, conf):
        r = net.predict(pic, imgsz=size, conf=conf, iou=.5, device=self.device, verbose=False, max_det=100)[0]
        return [(r.names[int(c)], q, (x - w / 2, y - h / 2, w, h)) for (x, y, w, h), q, c in
                zip(r.boxes.xywhn.tolist(), r.boxes.conf.tolist(), r.boxes.cls.tolist())]

    def look(self, pic):
        """pic: BGR array. One list of (name, confidence, box) per big model."""
        return [self._run(net, pic, size, .05) for net, size in self.big]

    def open_plates(self, pic, cars):
        """Plates that can still be read although the phone should have masked them."""
        import cv2
        H, W = pic.shape[:2]
        out = []
        for _, c, (x, y, w, h) in sorted(cars, key=lambda v: -v[2][2] * v[2][3])[:3]:
            if h * H < 60:
                continue
            x0, y0, x1, y1 = (int(max(0, x - .06 * w) * W), int(max(0, y - .06 * h) * H), int(min(1, x + 1.06 * w) * W), int(min(1, y + 1.06 * h) * H))
            crop = pic[y0:y1, x0:x1]
            for _, q, (a, b, pw, ph) in self._run(self.plates, crop, 640, .45):
                cw, ch = x1 - x0, y1 - y0
                if pw * cw < 36:            # too small to be read by anybody
                    continue
                part = crop[int(max(0, b) * ch):int((b + ph) * ch) + 1, int(max(0, a) * cw):int((a + pw) * cw) + 1]
                if part.size and readable(cv2.cvtColor(part, cv2.COLOR_BGR2GRAY)) > 0:
                    out.append({"kind": "plate", "label": "plate", "was": "", "conf": q,
                                "box": ((x0 + a * cw) / W, (y0 + b * ch) / H, pw * cw / W, ph * ch / H)})
        return out


def safe_picture(pic, judges, found, plates):
    """The picture for the log: every head and every plate is masked (again), then the places are marked."""
    import cv2
    pic = pic.copy()
    H, W = pic.shape[:2]

    def hide(x, y, w, h):
        x0, y0, x1, y1 = max(0, int(x * W)), max(0, int(y * H)), min(W, int((x + w) * W) + 1), min(H, int((y + h) * H) + 1)
        if x1 - x0 > 1 and y1 - y0 > 1:
            small = cv2.resize(pic[y0:y1, x0:x1], (5, 5), interpolation=cv2.INTER_AREA)
            pic[y0:y1, x0:x1] = cv2.resize(small, (x1 - x0, y1 - y0), interpolation=cv2.INTER_NEAREST)
    for o in judges:
        for label, c, (x, y, w, h) in o:
            if label == "person" and c >= .15:
                hide(x, y, w, min(h, max(h * .28, w * W / H * .6)))          # standing: the upper quarter; sitting or cut off: more
    for p in plates:
        x, y, w, h = p["box"]
        hide(x - w * .1, y - h * .2, w * 1.2, h * 1.4)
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
    eyes, memory = Eyes(Path(sys.argv[1])), {}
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
        doubts = compare(job["items"], judges, W, H, job["exact"], strict) + arms(job.get("arms") or [], judges, strict) + plates
        found = memory.setdefault(job["uid"], Memory()).look(doubts, job["t"])
        if found:
            gray = cv2.cvtColor(pic, cv2.COLOR_BGR2GRAY)
            seen = {"light": round(float(gray.mean()) / 255, 2), "sharp": round(float(cv2.Laplacian(cv2.resize(gray, (320, 320 * H // W)), cv2.CV_32F).var()), 0),
                    "people": sum(l == "person" and c >= .5 for l, c, _ in judges[0]), "cars": len(cars)}
            for f in found:
                f.update(seen, px=[round(f["box"][2] * W), round(f["box"][3] * H)], box=[round(v, 4) for v in f["box"]])
            if job.get("picture"):
                found[0]["jpeg"] = safe_picture(pic, judges, found, plates)
        say({"uid": job["uid"], "found": found, "ms": round((time.time() - start) * 1000), "doubts": len(doubts)})


if __name__ == "__main__":
    main()
