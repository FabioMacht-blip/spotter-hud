"""The eyes of the street test ("Teststraßen"): one short clip or some single pictures of public traffic cameras go in, what the phone's
model and the two big models see in them comes out. Started by roads.py, needs the same Python as the watchdog (watchdog.py).

  in : 4 bytes length + JSON {t, strict}, 4 bytes length + video (MP4); or JSON {t, strict, stills: [length, …]} and the JPEGs one after another
  out: one line of JSON each time: {skip: why} or {frames, found, sums, big, light, seconds, ms}; single pictures have sums, big and light each

No network, no token. The video needs a file for a moment, because the decoder cannot read from memory; it is deleted before anybody
looks at the pictures. Single pictures never touch the disk. Every picture that leaves this process has all people and all plates masked.
What the phone does is copied only in outline here: its fast model, its limits, and a much simpler tracker.
"""
import base64
import json
import math
import os
import struct
import sys
import time
from pathlib import Path

import watchdog as w

FPS, EVERY = 5, 2             # pictures per second for the phone's model; the big models look at every second one
SHORTEST = 3.0                # seconds; shorter ones are only a notice
LEAST = (10, 12)              # smaller things (points, width and height) are not held against the phone
SHARP = (14, 20)              # the same for the sharp single pictures (1280x720)
NOTED = 30                    # smaller things in a single picture are counted, but not written down one by one
LARGE = 40                    # points high in the camera's own picture: from here on a poor camera costs the phone's model little (measured)
SEEN = .5                     # both big models must be this sure before a mistake is written down
# Nobody has marked what is really there, and in fog or when things are smeared the big models overlook a lot, too. Counting only what both
# are sure of made the phone's model look far too good. So everything one of them suspects counts with the chance that it is real: offset and
# weight of each big model (log odds), fitted on one half of 320 photos marked by people and checked on the other (tools/roads/chance.py). Vehicles found, as counted → in truth: photos as they are 82 → 85 of 100 (before: 92), spoiled
# like fog and motion 66 → 54 (before: 87), small like London 58 → 52 (before: 70). Few people were in the photos, so one set does for both.
CHANCE = {"sharp": {"car": (-.07, .21, .94), "person": (.94, .72, .80)}, "small": {"car": (.53, .41, 1.05), "person": (.94, .72, .80)}}
FITS = .4                     # a frame that covers less of the thing than this has not found it
WHOLE = .6                    # road cameras hang high: a "vehicle" over more of the picture than this is the empty road itself
FAINT, MAYBE = .1, .2         # suspected from here on (what one model says); shown as "perhaps" from here on (chance)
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


def evidence(judges, W, H, least, most=1.):
    """Everything a big model suspects, once each: [(sort, label, box, [log odds of each model])]. What most agree on comes first."""
    pool = [(w.sort_of(l), l, box) for j in judges for l, c, box in j if c >= FAINT and w.sort_of(l) and box[2] * W >= least[0] and box[3] * H >= least[1]
            and box[2] * box[3] <= most]
    say = lambda sort, box: [w.odds(max((c for l, c, b in j if w.sort_of(l) == sort and w.overlap(b, box) >= .5), default=0.)) for j in judges]
    out = []
    for sort, label, box, o in sorted(((*x, say(x[0], x[2])) for x in pool), key=lambda x: -sum(x[3])):
        if not any(s == sort and (w.overlap(box, b) >= .5 or w.inside(box, b) > .8 or w.inside(b, box) > .8) for s, _, b, _ in out):
            out.append((sort, label, box, o))
    return out


def suspects(judges, W, H, least=LEAST, kind="small"):
    """[(sort, label, box, the chance that it is really there)]"""
    out = []
    for sort, label, box, o in evidence(judges, W, H, least, WHOLE):
        a, b, c = CHANCE[kind]["person" if sort == "person" else "car"]
        out.append((sort, label, box, 1 / (1 + math.exp(-(a + b * o[0] + c * o[-1])))))
    return out


def judge(judges, shown, W, H, sums, big, least=LEAST, kind="small"):
    """Counts one picture (sums and big: None = not yet) and returns what the phone does not show although it is, or may be, there."""
    lost = []
    for sort, label, box, chance in suspects(judges, W, H, least, kind):
        ok = any(w.sort_of(i["label"]) == sort and w.overlap(i["box"], box) >= FITS for i in shown)
        if sums:
            count(sums, big, sort, box[3] * H, ok, chance)
        if not ok and chance >= MAYBE:
            lost.append({"label": label, "box": [round(v, 4) for v in box], "sure": chance >= .5})
    return lost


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


def between(before, after, share):
    """The big models look at every second picture only. For the one in between: what both looks have, halfway from one place to the other.
    Without this a frame hangs behind a driving car."""
    out, left = [], list(after)
    for m in before:
        near = max((a for a in left if w.sort_of(a["label"]) == w.sort_of(m["label"])), default=None,
                   key=lambda a: -math.dist([a["box"][i] + a["box"][i + 2] / 2 for i in (0, 1)], [m["box"][i] + m["box"][i + 2] / 2 for i in (0, 1)]))
        if near and all(abs(near["box"][i] + near["box"][i + 2] / 2 - m["box"][i] - m["box"][i + 2] / 2) < 1.2 * max(near["box"][i + 2], m["box"][i + 2]) for i in (0, 1)):
            left.remove(near)
            out.append({**m, "box": [round(a + (b - a) * share, 4) for a, b in zip(m["box"], near["box"])]})
    return out


def tally():
    return {"vehicle": [0, 0], "person": [0, 0]}


def count(sums, big, sort, high, ok, chance=1):
    """[was there, the phone had it]; big: only what is large enough to be seen well. A thing with a chance of 0.3 counts as 0.3 things."""
    for s in (sums, big) if high >= LARGE else (sums,):
        v = s["person" if sort == "person" else "vehicle"]
        v[0], v[1] = round(v[0] + chance, 3), round(v[1] + chance * ok, 3)


def facts(pic, box, real):
    """What the report wants to know about a mistake."""
    import cv2
    H, W = pic.shape[:2]
    gray = cv2.cvtColor(pic, cv2.COLOR_BGR2GRAY)
    return {"box": [round(v, 4) for v in box], "px": [round(box[2] * W), round(box[3] * H)], "light": round(float(gray.mean()) / 255, 2),
            "sharp": round(float(cv2.Laplacian(gray, cv2.CV_32F).var())), "people": sum(s == "person" for s, *_ in real), "cars": sum(s == "car" for s, *_ in real)}


def masked(eyes, pic, near, shown):
    """The picture as it may leave this process: every person and every plate that anybody has found is hidden. near: what the big models saw."""
    import cv2
    plates = eyes.plates_in(pic, [x for j in near for x in j[0] if w.VEHICLES.get(x[0]) == "car" and x[1] >= .3]) if eyes.plates else []
    pic = pic.copy()
    for j in near:
        for o in j:
            for l, c, (x, y, bw, bh) in o:
                if l == "person" and c >= .1:
                    w.hide(pic, x - .1 * bw, y - .05 * bh, 1.2 * bw, 1.1 * bh)
    for i in shown:
        if i["kind"] == "person":
            w.hide(pic, *i["box"])
    for _, _, b in plates:
        w.hide(pic, b[0] - .1 * b[2], b[1] - .2 * b[3], 1.2 * b[2], 1.4 * b[3])
    return base64.b64encode(cv2.imencode(".jpg", pic, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()).decode()


def boxes(shown):
    return [{"id": i["id"], "kind": i["kind"], "label": i["label"], "box": [round(v, 4) for v in i["box"]]} for i in shown]


def glance(finds):
    """What the phone's model is sure enough of in a single picture: here no tracker helps it."""
    out = []
    for label, conf, box in sorted(finds, key=lambda f: -f[1]):
        sort = w.sort_of(label)
        if sort and conf >= SHOW.get(label, 1) and not any(w.sort_of(i["label"]) == sort and w.overlap(i["box"], box) >= .5 for i in out):
            out.append({"id": len(out) + 1, "kind": "person" if sort == "person" else "vehicle", "label": label, "conf": round(conf, 2), "sure": True, "box": tuple(box)})
    return out


def stills(eyes, small, pics, strict):
    """Sharp single pictures, each from another camera. Only what both big models are sure of is written down as missed: there is no second look."""
    frames, found = [], []
    for n, pic in enumerate(pics):
        if pic is None or not 1.6 < pic.shape[1] / pic.shape[0] < 1.9 or not 900 <= pic.shape[1] <= 1920 or nothing_to_see(pic):
            continue
        H, W = pic.shape[:2]
        shown, judges = glance(eyes._run(small, pic, 1024, .1)), eyes.look(pic)
        real, sums, big = there(judges, W, H, SHARP), tally(), tally()
        missed = judge(judges, shown, W, H, sums, big, SHARP, "sharp")
        for d in w.compare(shown, judges, W, H, True, SHARP):
            sure = 1 / (1 + math.exp(-d["odds"] / 2))
            if d["box"][3] * H >= NOTED and sure >= .7 + .1 * strict.get(d["kind"], 0) and (d["kind"] == "false" or d["kind"] in ("missed", "mixup") and any(w.overlap(d["box"], b) >= .5 for _, _, b in real)):
                found.append({k: d[k] for k in ("kind", "label", "was")} | {"conf": round(sure, 2), "seconds": None, "at": len(frames)} | facts(pic, d["box"], real))
        frames.append({"n": n, "jpeg": masked(eyes, pic, [judges], shown), "missed": missed, "shown": boxes(shown), "sums": sums, "big": big, "size": [W, H],
                       "light": round(float(pic.mean()) / 255, 2)})
    return {"frames": frames, "found": found}


def study(eyes, small, pics, t0, strict):
    """The whole clip: what is shown, what is there, and which mistakes last."""
    import cv2
    H, W = pics[0].shape[:2]
    phone, memory, judges = Phone(), w.Memory(), []
    shown, looks, found, sums, big = [], [], [], tally(), tally()
    for n, pic in enumerate(pics):
        t = t0 + n / FPS
        shown.append(phone.step(eyes._run(small, pic, 1024, .1), t))
        if n % EVERY:
            continue
        judges = eyes.look(pic, BIG)
        real = there(judges, W, H)
        missed = judge(judges, shown[-1], W, H, sums if n >= FPS else None, big)            # in the first second even the phone could not show anything yet
        looks.append((n, judges, missed))
        if n >= FPS:
            doubts = [d for d in w.compare(shown[-1], judges, W, H, True, LEAST) if d["kind"] not in ("missed", "mixup") or any(w.overlap(d["box"], b) >= .5 for _, _, b in real)]
            for f in memory.look(doubts, t, strict, shown[-1], w.backed(shown[-1], judges)):
                f.pop("late")
                found.append({**f, "at": n - FPS, **facts(pic, f["box"], real)})
    frames, lost = [], {k: m for k, _, m in looks}
    for n, pic in enumerate(pics):
        if n < FPS:                         # nothing could be framed yet, that would look like cars nobody has seen
            continue
        near = [j for k, j, _ in looks if abs(k - n) <= EVERY]          # the looks before and after: nobody slips through in between
        gone = lost[n] if n in lost else between(lost[n - n % EVERY], lost.get(n - n % EVERY + EVERY, []), n % EVERY / EVERY)
        frames.append({"jpeg": masked(eyes, pic, near, shown[n]), "missed": still(gone, shown[n]), "shown": boxes(shown[n])})
    light = sum(float(cv2.cvtColor(p, cv2.COLOR_BGR2GRAY).mean()) for p in pics) / len(pics) / 255
    return {"frames": frames, "fps": FPS, "size": [W, H], "found": found, "sums": sums, "big": big, "light": round(light, 2)}


def main():
    answers = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)               # whatever the libraries print must not end up between the answers
    say = lambda d: (answers.write(json.dumps(d) + "\n"), answers.flush())
    import cv2
    import numpy as np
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
        if "stills" in job:
            raw = [source.read(k) for k in job["stills"]]
            start = time.time()
            out = stills(eyes, small, [cv2.imdecode(np.frombuffer(b, np.uint8), cv2.IMREAD_COLOR) if b else None for b in raw], job.get("strict") or {})
            say({**out, "ms": round((time.time() - start) * 1000)} if out["frames"] else {"skip": "gerade kein Bild"})
            continue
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
