"""Tracker benchmark with human ground truth, step 1: MOT17 pictures through the app's detector.

MOT17 (motchallenge.net, CC BY-NC-SA 3.0; Milan et al., arXiv 1603.00831) has every person drawn in by people, with
a number that stays the same. Only the pictures needed are read out of the archive; nothing but boxes and a tiny grey
copy for the camera movement is kept. Usage: detect.py <sequence, e.g. 02> <crop centre 0..1> <out dir> <model>...
Writes <out dir>/<model>/<sequence>-<centre>.
"""
import configparser
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
from remotezip import RemoteZip
from ultralytics import YOLO

seq, centre, out, names = sys.argv[1], float(sys.argv[2]), Path(sys.argv[3]), sys.argv[4:]
URL, FRAMES = "https://motchallenge.net/data/MOT17.zip", 420
# What the phone could look at: the whole picture or an enlarged part of it (left, centre, right). All are recorded for every picture,
# so tools/street/main.swift can try any order of them afterwards ("beat").
VIEWS = {"f": (0, 0, 1, 1), "l": (0, 0.22, 0.6, 0.6), "c": (0.2, 0.22, 0.6, 0.6), "r": (0.4, 0.22, 0.6, 0.6)}
base = f"MOT17/train/MOT17-{seq}-FRCNN/"
with RemoteZip(URL) as z:
    base = next(n for n in z.namelist() if f"MOT17-{seq}-FRCNN/seqinfo.ini" in n).rsplit("/", 1)[0] + "/"
    ini = configparser.ConfigParser()
    ini.read_string(z.read(base + "seqinfo.ini").decode())
    gt = [l.split(",") for l in z.read(base + "gt/gt.txt").decode().split()]
info = ini["Sequence"]
W, H, rate, length = int(info["imWidth"]), int(info["imHeight"]), float(info["frameRate"]), int(info["seqLength"])
step = max(1, round(rate / 15))                 # the app works at about 15 pictures a second
numbers = list(range(1, length + 1, step))[:FRAMES]


def fetch(part):
    with RemoteZip(URL) as z:
        return [(n, z.read(f"{base}img1/{n:06d}.jpg")) for n in part]


with ThreadPoolExecutor(8) as ex:
    raw = dict(x for part in ex.map(fetch, [numbers[i::8] for i in range(8)]) for x in part)
cw = round(H * 9 / 16)                          # upright part, like the phone sees it
x0 = int(min(max(centre * W - cw / 2, 0), W - cw))
models = {n: YOLO(n + ".pt") for n in names}


def boxes(app, img, part=(0, 0, 1, 1)):
    r = app.predict(img, imgsz=(1024, 576), conf=.22, iou=.5, verbose=False)[0]
    h, w = img.shape[:2]
    res = []
    for (a, b, c, d), p, k in zip(r.boxes.xyxy.tolist(), r.boxes.conf.tolist(), r.boxes.cls.tolist()):
        a, c, b, d = a / w, c / w, b / h, d / h
        # Cut off by the edge of the part: left to the whole picture, unless the picture ends there, too.
        if part[2] < 1 and (a < .008 and part[0] > 0 or b < .008 or c > .992 and part[0] + part[2] < 1 or d > .992):
            continue
        res.append({"label": app.names[int(k)], "conf": round(p, 3),
                    "rect": [round(v, 5) for v in (part[0] + a * part[2], part[1] + b * part[3], (c - a) * part[2], (d - b) * part[3])]})
    return res


def look(img, r):
    """Average colours of the middle of a box, 4 x 4 (what the app remembers of somebody for a few seconds)."""
    h, w = img.shape[:2]
    a, b, c, d = r[0] + r[2] * .1, r[1] + r[3] * .1, r[0] + r[2] * .9, r[1] + r[3] * .9
    part = img[max(0, int(b * h)):max(1, int(d * h)), max(0, int(a * w)):max(1, int(c * w))]
    if part.shape[0] < 4 or part.shape[1] < 4:
        return None
    return cv2.resize(part, (4, 4), interpolation=cv2.INTER_AREA)[:, :, ::-1].reshape(-1).tolist()


truth = {}
for f, i, x, y, w, h, use, cls, vis in ((float(v) for v in l[:9]) for l in gt):
    a, c = max(x, x0), min(x + w, x0 + cw)
    b, d = max(y, 0), min(y + h, H)
    if c - a < w * .3 or d - b < h * .3:
        continue
    rect = [round(v, 5) for v in ((a - x0) / cw, b / H, (c - a) / cw, (d - b) / H)]
    # Counted: people walking or standing who can be seen at least partly and are not tiny. All others are neither right
    # nor wrong (people on vehicles, sitting people, reflections, posters, almost hidden ones).
    truth.setdefault(int(f), []).append({"id": int(i), "rect": rect, "count": use == 1 and cls == 1 and vis >= .25 and rect[3] >= .03,
                                         "person": cls in (1, 2, 7, 8, 12), "vis": round(vis, 2)})
frames, gray = {m: [] for m in models}, []
for n, k in enumerate(numbers):
    img = cv2.imdecode(np.frombuffer(raw[k], np.uint8), 1)[:, x0:x0 + cw]
    img = cv2.resize(img, (720, 1280), interpolation=cv2.INTER_AREA if H > 1280 else cv2.INTER_LINEAR)
    people = [{**g, "look": look(img, g["rect"])} if g["count"] else g for g in truth.get(k, []) if g["person"]]
    for m, net in models.items():
        f = {"t": n * step / rate, "gt": people, "views": {
            v: boxes(net, img[int(b * 1280):int((b + d) * 1280), int(a * 720):int((a + c) * 720)], (a, b, c, d)) for v, (a, b, c, d) in VIEWS.items()}}
        for x in sum(f["views"].values(), []):
            if x["label"] == "person":
                x["look"] = look(img, x["rect"])
        frames[m].append(f)
    gray.append(cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (108, 192), interpolation=cv2.INTER_AREA))
for m, fs in frames.items():
    o = out / m / f"{seq}-{centre}"
    o.mkdir(parents=True)
    np.stack(gray).astype(np.uint8).tofile(o / "gray.bin")
    (o / "in.json").write_text(json.dumps({"name": f"MOT17-{seq}", "license": "CC BY-NC-SA 3.0", "url": "https://motchallenge.net/data/MOT17/", "frames": fs}))
    print(m, seq, len(fs), "pictures,", {v: sum(len(f["views"][v]) for f in fs) for v in VIEWS}, "detections,", sum(g["count"] for f in fs for g in f["gt"]), "people drawn in")
