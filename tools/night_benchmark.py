"""Measures the night picture and the shape rules on public test pictures (COCO val2017) with known answers.

Runs on GitHub (.github/workflows/night-benchmark.yml). Compares the detector on dark pictures: untouched,
with the old brightening and with the new curve; and counts how many true and false boxes the shape rules drop.
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np
from ultralytics import YOLO

ROOT = Path(sys.argv[1])
CLASSES = {1: "person", 2: "bicycle", 3: "car", 4: "motorcycle", 6: "bus", 8: "truck", 10: "traffic light"}
VEH = {"car", "bus", "truck"}
SHOW = {"person": .42, "bicycle": .42, "car": .42, "motorcycle": .43, "bus": .5, "truck": .47, "traffic light": .6}
rng = np.random.default_rng(0)


def old(v):                       # exposure +1.3 EV, gamma 0.75 on the stored values
    return np.clip(v * 2 ** 1.3, 0, 1) ** 0.75


def curve(v, g):                  # lifts the shadows, never reaches white before the input does
    return v * g / (1 + (g - 1) * v)


def auto(v, target):
    m = float(np.clip(v.mean(), 0.02, 0.9))
    return curve(v, float(np.clip(target * (1 - m) / (m * (1 - target)), 1, 4)))


def darken(img):                  # made-up night: little light, sensor noise, a few glaring lamps
    lin = (img / 255.0) ** 2.2 * 0.05
    h, w = lin.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    for _ in range(3):
        cx, cy, s = rng.uniform(0, w), rng.uniform(0, h * .6), rng.uniform(.015, .05) * w
        lin += (1.5 * np.exp(-((xx - cx) ** 2 + (yy - cy) ** 2) / (2 * s * s)))[..., None]
    lin += rng.normal(0, 1, lin.shape) * np.sqrt(np.clip(lin, 0, 1) * 4e-4 + 6e-6)
    return np.clip(lin, 0, 1) ** (1 / 2.2)


def iou(a, b):
    w = min(a[2], b[2]) - max(a[0], b[0]); h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    return w * h / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - w * h)


def same(a, b):
    return a == b or (a in VEH and b in VEH)


def implausible(label, b, W, H):  # keep in step with ios/SpotterHUD/Plausibility.swift
    w, h = b[2] - b[0], b[3] - b[1]
    cut = b[0] < .01 * W or b[2] > .99 * W or b[1] < .01 * H or b[3] > .99 * H
    if label == "traffic light":
        return (not cut and h / w < 1.35 and w > .08 * W) or h > .5 * H
    if label in VEH and not cut:
        return not .45 <= w / h <= 5
    return False


ann = json.loads((ROOT / "annotations/instances_val2017.json").read_text())
gt = defaultdict(list)
for a in ann["annotations"]:
    if a["category_id"] in CLASSES and a["area"] > 200:
        x, y, w, h = a["bbox"]
        gt[a["image_id"]].append((CLASSES[a["category_id"]], (x, y, x + w, y + h), a["iscrowd"]))
files = {i["id"]: ROOT / "val2017" / i["file_name"] for i in ann["images"]}
means = {i: cv2.imread(str(files[i]), 0).mean() / 255 for i in sorted(gt)}
night = [i for i in means if means[i] < 0.24][:400]
day = [i for i in means if means[i] > 0.35 and any(g[0] != "person" for g in gt[i])]
rng.shuffle(day)
day = day[:350]
print(f"real dark pictures: {len(night)}   daylight pictures: {len(day)}")
model = YOLO("yolo11s.pt")
names = set(CLASSES.values())


def run(title, ids, make, rules=False):
    tp = fp = n = dropT = dropF = 0
    drops = defaultdict(lambda: [0, 0])
    for i in ids:
        img = cv2.imread(str(files[i])).astype(np.float32)
        x = make(i, img)
        H, W = x.shape[:2]
        r = model.predict((np.clip(x, 0, 1) * 255).astype(np.uint8), imgsz=640, conf=.25, verbose=False)[0]
        truth = [t for t in gt[i] if not t[2]]
        crowd = [t for t in gt[i] if t[2]]
        n += len(truth)
        used = set()
        for b, c, k in sorted(zip(r.boxes.xyxy.tolist(), r.boxes.conf.tolist(), r.boxes.cls.tolist()), key=lambda z: -z[1]):
            l = model.names[int(k)]
            if l not in names or c < SHOW[l]:
                continue
            best = max(((iou(b, t[1]), j) for j, t in enumerate(truth) if j not in used and same(l, t[0])), default=(0, -1))
            hit = best[0] >= .5
            if not hit and any(same(l, t[0]) and iou(b, t[1]) > .1 for t in crowd):
                continue
            if rules and implausible(l, b, W, H):
                dropT += hit; dropF += not hit; drops[l][hit] += 1
                continue
            if hit:
                used.add(best[1]); tp += 1
            else:
                fp += 1
    extra = f"   rules dropped {dropF} false and {dropT} true boxes {dict(drops)}" if rules else ""
    print(f"{title:34s} found {100 * tp / n:5.1f} %   wrong {100 * fp / max(1, tp + fp):5.1f} %   ({tp}/{n}, {fp} false){extra}", flush=True)


dark = {i: darken(cv2.imread(str(files[i])).astype(np.float32)) for i in day}
raw = lambda i, img: img / 255
print("\nReal dark pictures")
run("untouched", night, raw)
run("old brightening", night, lambda i, im: old(im / 255))
for t in (.25, .32, .4):
    run(f"new curve, target {t}", night, lambda i, im, t=t: auto(im / 255, t))
print("\nMade-up night with glare and noise")
run("daylight original", day, raw)
run("untouched", day, lambda i, im: dark[i])
run("old brightening", day, lambda i, im: old(dark[i]))
for t in (.25, .32, .4):
    run(f"new curve, target {t}", day, lambda i, im, t=t: auto(dark[i], t))
print("\nShape rules")
run("daylight + rules", day, raw, rules=True)
run("dark + rules", night, raw, rules=True)
