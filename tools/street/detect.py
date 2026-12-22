"""Street test, step 1: a freely licensed video from Wikimedia Commons through one or more detectors.

Same settings as the app: portrait picture, 1024x576. Two much bigger models (YOLO11x and
YOLO26x, 1280) look at every 7th frame as referees (not 8th: the app's order of looks repeats after 2, 4 or 8). Somebody has to be found only when both agree, and a box is only wrong
when neither saw anything there; with one referee its own family would have an advantage.
Usage: detect.py "<Commons file name>" <start s> <crop centre 0..1> <out dir> <id> <model>...   Writes <out dir>/<model>/<id>.
"""
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

import cv2
import numpy as np
from ultralytics import YOLO

name, start, centre, out, ident, names = sys.argv[1], float(sys.argv[2]), float(sys.argv[3]), Path(sys.argv[4]), sys.argv[5], sys.argv[6:]
SECONDS, FPS = 20, 15
# What the phone could look at: the whole picture or an enlarged part of it (left, centre, right). All are recorded for every picture,
# so tools/street/main.swift can try any order of them afterwards ("beat").
VIEWS = {"f": (0, 0, 1, 1), "l": (0, 0.22, 0.6, 0.6), "c": (0.2, 0.22, 0.6, 0.6), "r": (0.4, 0.22, 0.6, 0.6)}
(out / "pictures" / ident).mkdir(parents=True)
head = {"User-Agent": "spotter-street-test/1.0"}
q = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(
    {"action": "query", "titles": "File:" + name, "prop": "imageinfo", "iiprop": "url|extmetadata", "format": "json",
     "iiextmetadatafilter": "LicenseShortName|Artist"})
info = next(iter(json.load(urllib.request.urlopen(urllib.request.Request(q, headers=head)))["query"]["pages"].values()))["imageinfo"][0]
lic = info["extmetadata"]["LicenseShortName"]["value"]
assert lic.startswith(("CC BY", "CC0", "Public domain")) and "NC" not in lic, lic
print(name, "|", lic, "|", info["descriptionurl"])
for wait in (0, 20, 60):
    time.sleep(wait)
    try:
        data = urllib.request.urlopen(urllib.request.Request(info["url"], headers=head), timeout=300).read()
        break
    except OSError as e:
        print("retry:", e)
Path("video.bin").write_bytes(data)

cap = cv2.VideoCapture("video.bin")
src = cap.get(cv2.CAP_PROP_FPS) or 30
src = src if 5 < src < 121 else 30
models, referees = {n: YOLO(n + ".pt") for n in names}, [YOLO("yolo11x.pt"), YOLO("yolo26x.pt")]


def boxes(model, img, size, conf, part=(0, 0, 1, 1)):
    r = model.predict(img, imgsz=size, conf=conf, iou=.5, verbose=False)[0]
    h, w = img.shape[:2]
    res = []
    for (x0, y0, x1, y1), c, k in zip(r.boxes.xyxy.tolist(), r.boxes.conf.tolist(), r.boxes.cls.tolist()):
        x0, x1, y0, y1 = x0 / w, x1 / w, y0 / h, y1 / h
        if part[2] < 1 and (x0 < .008 and part[0] > 0 or y0 < .008 or x1 > .992 and part[0] + part[2] < 1 or y1 > .992):
            continue
        res.append({"label": model.names[int(k)], "conf": round(c, 3),
                    "rect": [part[0] + x0 * part[2], part[1] + y0 * part[3], (x1 - x0) * part[2], (y1 - y0) * part[3]]})
    return res


def overlap(a, b):
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    i = max(0, w) * max(0, h)
    return i / (a[2] * a[3] + b[2] * b[3] - i)


def judge(img):
    one, two = (boxes(m, img, 1280, .15) for m in referees)
    kind = lambda x: "vehicle" if x["label"] in ("car", "truck", "bus") else x["label"]
    res = []
    for mine, other in ((one, two), (two, one)):
        for x in mine:
            m = max((y for y in other if kind(y) == kind(x)), key=lambda y: overlap(x["rect"], y["rect"]), default=None)
            same = m is not None and overlap(x["rect"], m["rect"]) >= .6
            if same and mine is two:
                continue                        # already there from the first referee
            res.append({**x, "conf": min(x["conf"], m["conf"]) if same else min(x["conf"], .49)})
    return res


frames, gray, n, k = {m: [] for m in models}, [], 0, 0
while n < SECONDS * FPS:
    ok, img = cap.read()
    if not ok:
        break
    t = k / src
    k += 1
    if t < start + n / FPS:
        continue
    h, w = img.shape[:2]
    if w > h:                                   # upright part of a wide video, like the phone sees it
        cw = int(h * 9 / 16)
        x = int(min(max(centre * w - cw / 2, 0), w - cw))
        img = img[:, x:x + cw]
    img = cv2.resize(img, (720, 1280), interpolation=cv2.INTER_AREA if img.shape[0] > 1280 else cv2.INTER_LINEAR)
    ref = judge(img) if n % 7 == 0 else None
    for m, net in models.items():
        f = {"t": n / FPS, "views": {v: boxes(net, img[int(b * 1280):int((b + d) * 1280), int(a * 720):int((a + c) * 720)], (1024, 576), .22, (a, b, c, d))
                                     for v, (a, b, c, d) in VIEWS.items()}}
        if ref is not None:
            f["ref"] = ref
        frames[m].append(f)
    if ref is not None:
        cv2.imwrite(str(out / "pictures" / ident / f"{n:04d}.jpg"), cv2.resize(img, (360, 640), interpolation=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 80])
    gray.append(cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (108, 192), interpolation=cv2.INTER_AREA))
    n += 1
for m, fs in frames.items():
    o = out / m / ident
    o.mkdir(parents=True)
    np.stack(gray).astype(np.uint8).tofile(o / "gray.bin")
    (o / "in.json").write_text(json.dumps({"name": name, "license": lic, "url": info["descriptionurl"], "frames": fs}))
    print(m, n, "frames,", {v: sum(len(f["views"][v]) for f in fs) for v in VIEWS}, "detections")
