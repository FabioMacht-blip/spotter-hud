"""The eyes of the street test ("Teststraßen"): one short clip of a public traffic camera goes in, what the phone's model and the two big
models see in it comes out. Started by roads.py, needs the same Python as the watchdog (watchdog.py).

  in : 4 bytes length + JSON {t, strict}, 4 bytes length + video (MP4)
  out: one line of JSON per clip: {skip: why} or {frames, found, sums, light, seconds, ms}

No network, no token. The video needs a file for a moment, because the decoder cannot read from memory; it is deleted before anybody
looks at the pictures. Every picture that leaves this process has all people and all plates masked.
What the phone does is copied only in outline here: its fast model, its limits, and a much simpler tracker.
"""
import base64
import json
import os
import struct
import sys
import time
from pathlib import Path

import watchdog as w

FPS, EVERY = 5, 2             # pictures per second for the phone's model; the big models look at every second one
SHORTEST = 3.0                # seconds; shorter ones are only a notice
LEAST = (10, 12)              # smaller things (points, width and height) are not held against the phone
SEEN = .5                     # both big models must be this sure before something counts as "was there"
BIG = 640                     # these pictures have 352x288 points; looking at 960 finds no more, at 1536 far less (measured on 320 labelled ones)
# From ios/SpotterHUD/ObjectTracker.swift: how sure the model must be to begin a track, and on average before it is shown.
START = {"car": .3, "truck": .38, "bus": .42, "motorcycle": .33, "bicycle": .33, "train": .7, "person": .3}
SHOW = {"car": .42, "truck": .47, "bus": .5, "motorcycle": .43, "bicycle": .42, "train": .7, "person": .42}
HITS, COAST = 3, .6           # finds before it is shown, and how long it stays without a find


class Phone:
    """What the phone would show: a track begins with a good find, is shown after a few, and coasts for a moment."""

    def __init__(self):
        self.tracks, self.next = [], 1

    def step(self, finds, t):
        finds = sorted((f for f in finds if w.sort_of(f[0])), key=lambda f: -f[1])
        free = list(self.tracks)
        for label, conf, box in finds:
            sort = w.sort_of(label)
            best = max((k for k in free if k["sort"] == sort), key=lambda k: w.overlap(k["ahead"](t), box), default=None)
            if best is not None and w.overlap(best["ahead"](t), box) >= .25 and conf >= .15:
                free.remove(best)
                dt, old = max(.05, t - best["t"]), best["box"]
                v = [(box[i] + box[i + 2] / 2 - old[i] - old[i + 2] / 2) / dt for i in (0, 1)]
                best["v"] = [.5 * a + .5 * b for a, b in zip(best["v"], v)] if best["hits"] > 1 else v
                best.update(box=box, t=t, hits=best["hits"] + 1, sum=best["sum"] + conf)
                best["votes"][label] = best["votes"].get(label, 0) + conf
            elif conf >= START.get(label, 1) and not any(k["sort"] == sort and w.overlap(k["box"], box) >= .5 for k in self.tracks if k["t"] == t):
                k = {"id": self.next, "sort": sort, "box": box, "t": t, "hits": 1, "sum": conf, "v": [0., 0.], "votes": {label: conf}}
                k["ahead"] = lambda at, k=k: (k["box"][0] + k["v"][0] * (at - k["t"]), k["box"][1] + k["v"][1] * (at - k["t"]), *k["box"][2:])
                self.next += 1
                self.tracks.append(k)
        self.tracks = [k for k in self.tracks if t - k["t"] <= COAST]
        out = []
        for k in self.tracks:
            # A track without a fresh find that lies on one with a fresh find is the same thing.
            if k["t"] < t and any(o["t"] == t and o["sort"] == k["sort"] and (w.overlap(o["box"], k["ahead"](t)) >= .4 or w.inside(k["ahead"](t), o["box"]) > .6) for o in self.tracks):
                continue
            label = max(k["votes"], key=k["votes"].get)
            if k["hits"] >= HITS and k["sum"] / k["hits"] >= SHOW.get(label, 1):
                out.append({"id": k["id"], "kind": "person" if k["sort"] == "person" else "vehicle", "label": label, "conf": round(k["sum"] / k["hits"], 2),
                            "sure": True, "box": tuple(k["ahead"](t))})
        return out


def nothing_to_see(pic) -> bool:
    """The camera is being used or switched off: a grey sheet with some writing."""
    import cv2
    import numpy as np
    gray = cv2.cvtColor(pic, cv2.COLOR_BGR2GRAY)
    n = np.bincount(gray.ravel(), minlength=256)
    k = int(n.argmax())
    return 100 <= k <= 170 and n[k - 2:k + 3].sum() > .6 * gray.size        # not a dark night


def there(judges, W, H, least=LEAST):
    """What both big models see clearly: [(sort, label, box)]."""
    out = []
    for label, c, box in sorted(judges[0], key=lambda x: -x[1]):
        sort = w.sort_of(label)
        if not sort or c < SEEN or box[2] * W < least[0] or box[3] * H < least[1] or any(s == sort and w.overlap(b, box) >= .5 for s, _, b in out):
            continue
        if all(any(w.sort_of(l) == sort and q >= SEEN and w.overlap(b, box) >= .5 for l, q, b in j) for j in judges[1:]):
            out.append((sort, label, box))
    return out


def read(video: bytes) -> tuple[list, float]:
    """FPS pictures per second of the clip and how long it is. The file is gone before anybody looks at them."""
    import cv2
    f = Path(f"roads-{os.getpid()}.mp4")
    pics, n = [], 0
    try:
        f.write_bytes(video)
        cap = cv2.VideoCapture(str(f))
        rate = cap.get(cv2.CAP_PROP_FPS)
        rate = rate if 5 <= rate <= 61 else 25.
        step = max(1, round(rate / FPS))
        while n < rate * 20:
            if not cap.grab():
                break
            if n % step == 0:
                ok, pic = cap.retrieve()
                if ok:
                    pics.append(pic)
            n += 1
        cap.release()
        return pics, n / rate
    finally:
        f.unlink(missing_ok=True)


def still(missed, shown):
    """The big models look at every second picture only: what the phone has found since is not missed any more."""
    return [m for m in missed if not any(w.sort_of(i["label"]) == w.sort_of(m["label"]) and w.touch(i["box"], m["box"]) for i in shown)]


def study(eyes, small, pics, t0, strict):
    """The whole clip: what is shown, what is there, and which mistakes last."""
    import cv2
    H, W = pics[0].shape[:2]
    phone, memory, judges = Phone(), w.Memory(), []
    shown, looks, found, sums = [], [], [], {k: [0, 0] for k in ("vehicle", "person")}
    for n, pic in enumerate(pics):
        t = t0 + n / FPS
        shown.append(phone.step(eyes._run(small, pic, 1024, .1), t))
        if n % EVERY:
            continue
        judges = eyes.look(pic, BIG)
        real = there(judges, W, H)
        missed = []
        for sort, label, box in real:
            ok = any(w.sort_of(i["label"]) == sort and w.touch(i["box"], box) for i in shown[-1])
            if n >= FPS:                    # in the first second even the phone could not show anything yet
                s = sums["person" if sort == "person" else "vehicle"]
                s[0] += 1
                s[1] += ok
            if not ok:
                missed.append({"label": label, "box": [round(v, 4) for v in box]})
        looks.append((n, judges, missed))
        if n >= FPS:
            # "Missed" is only noted where both big models are sure, so the list says the same as the dashed frames in the picture.
            doubts = [d for d in w.compare(shown[-1], judges, W, H, True, LEAST) if d["kind"] not in ("missed", "mixup") or any(w.overlap(d["box"], m["box"]) >= .5 for m in missed)]
            for f in memory.look(doubts, t, strict, shown[-1], w.backed(shown[-1], judges)):
                gray = cv2.cvtColor(pic, cv2.COLOR_BGR2GRAY)
                f.pop("late")
                f.update(at=n, box=[round(v, 4) for v in f["box"]], px=[round(f["box"][2] * W), round(f["box"][3] * H)], light=round(float(gray.mean()) / 255, 2),
                         sharp=round(float(cv2.Laplacian(gray, cv2.CV_32F).var())), people=sum(s == "person" for s, *_ in real), cars=sum(s == "car" for s, *_ in real))
                found.append(f)
    frames = []
    for n, pic in enumerate(pics):
        near = [j for k, j, _ in looks if abs(k - n) <= EVERY]          # the looks before and after: nobody slips through in between
        plates = [b for l, c, b in eyes.plates_in(pic, [x for j in near for x in j[0] if w.VEHICLES.get(x[0]) == "car" and x[1] >= .3])] if eyes.plates else []
        pic = pic.copy()
        for j in near:
            for o in j:
                for l, c, (x, y, bw, bh) in o:
                    if l == "person" and c >= .1:
                        w.hide(pic, x - .1 * bw, y - .05 * bh, 1.2 * bw, 1.1 * bh)
        for i in shown[n]:
            if i["kind"] == "person":
                w.hide(pic, *i["box"])
        for b in plates:
            w.hide(pic, b[0] - .1 * b[2], b[1] - .2 * b[3], 1.2 * b[2], 1.4 * b[3])
        ok, jpeg = cv2.imencode(".jpg", pic, [cv2.IMWRITE_JPEG_QUALITY, 80])
        frames.append({"jpeg": base64.b64encode(jpeg.tobytes()).decode(), "missed": still(next(m for k, _, m in reversed(looks) if k <= n), shown[n]) if n >= FPS else [],
                       "shown": [{"id": i["id"], "kind": i["kind"], "label": i["label"], "box": [round(v, 4) for v in i["box"]]} for i in shown[n]]})
    light = sum(float(cv2.cvtColor(p, cv2.COLOR_BGR2GRAY).mean()) for p in pics) / len(pics) / 255
    return {"frames": frames, "fps": FPS, "size": [W, H], "found": found, "sums": sums, "light": round(light, 2)}


def main():
    answers = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)               # whatever the libraries print must not end up between the answers
    say = lambda d: (answers.write(json.dumps(d) + "\n"), answers.flush())
    from ultralytics import YOLO
    for old in Path(".").glob("roads-*.mp4"):       # left behind by a crash
        old.unlink(missing_ok=True)
    eyes, small = w.Eyes(Path(sys.argv[1])), YOLO(sys.argv[2])
    say({"ready": True, "card": str(eyes.device) != "cpu"})
    source = sys.stdin.buffer
    while True:
        head = source.read(4)
        if len(head) < 4:
            return
        job = json.loads(source.read(struct.unpack(">I", head)[0]))
        video = source.read(struct.unpack(">I", source.read(4))[0])
        start = time.time()
        pics, seconds = read(video)
        if not pics or seconds < SHORTEST or nothing_to_see(pics[len(pics) // 2]):
            say({"skip": "gerade kein Bild"})
            continue
        out = study(eyes, small, pics, job["t"], job.get("strict") or {})
        say({**out, "seconds": round(seconds, 1), "ms": round((time.time() - start) * 1000)})


if __name__ == "__main__":
    main()
