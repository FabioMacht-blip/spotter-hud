"""Street test, step 1: a freely licensed video from Wikimedia Commons through the app's detector.

Same settings as the app: portrait picture, YOLO11m at 1024x576, every other frame the zoom tile. A much bigger model
(YOLO11x, 1280) looks at every 8th frame as a referee. Usage: detect.py "<Commons file name>" <start s> <crop centre 0..1> <out dir>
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

name, start, centre, out = sys.argv[1], float(sys.argv[2]), float(sys.argv[3]), Path(sys.argv[4])
SECONDS, FPS, TILE = 20, 15, (0.2, 0.22, 0.6, 0.6)
out.mkdir(parents=True)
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
app, referee = YOLO("yolo11m.pt"), YOLO("yolo11x.pt")


def boxes(model, img, size, conf, part=(0, 0, 1, 1)):
    r = model.predict(img, imgsz=size, conf=conf, iou=.5, verbose=False)[0]
    h, w = img.shape[:2]
    res = []
    for (x0, y0, x1, y1), c, k in zip(r.boxes.xyxy.tolist(), r.boxes.conf.tolist(), r.boxes.cls.tolist()):
        x0, x1, y0, y1 = x0 / w, x1 / w, y0 / h, y1 / h
        if part[2] < 1 and (x0 < .008 or y0 < .008 or x1 > .992 or y1 > .992):
            continue
        res.append({"label": model.names[int(k)], "conf": round(c, 3),
                    "rect": [part[0] + x0 * part[2], part[1] + y0 * part[3], (x1 - x0) * part[2], (y1 - y0) * part[3]]})
    return res


frames, gray, n, k = [], [], 0, 0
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
    f = {"t": n / FPS, "full": n % 2 == 0}
    if f["full"]:
        f["dets"] = boxes(app, img, (1024, 576), .22)
    else:
        a, b, c, d = TILE
        f["dets"] = boxes(app, img[int(b * 1280):int((b + d) * 1280), int(a * 720):int((a + c) * 720)], (1024, 576), .22, TILE)
    if n % 8 == 0:
        f["ref"] = boxes(referee, img, 1280, .15)
        cv2.imwrite(str(out / f"{n:04d}.jpg"), cv2.resize(img, (360, 640), interpolation=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 80])
    frames.append(f)
    gray.append(cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (108, 192), interpolation=cv2.INTER_AREA))
    n += 1
np.stack(gray).astype(np.uint8).tofile(out / "gray.bin")
(out / "in.json").write_text(json.dumps({"name": name, "license": lic, "url": info["descriptionurl"], "frames": frames}))
print(n, "frames,", sum(len(f["dets"]) for f in frames), "detections")
