"""Which object finder is best at the app's own input size? Upright pictures of COCO val2017 (never used for training by any
of the models, every object drawn in by people; cocodataset.org), only the kinds the app shows.
AP is the usual average precision; "found" is the share of the objects found when one box in ten is wrong - closer to
what one sees on the phone. Usage: coco.py <annotations json> <pictures folder> <model>
"""
import json
import sys
import time
from pathlib import Path

import numpy as np
import torch
from pycocotools.coco import COCO
from pycocotools.cocoeval import COCOeval
from ultralytics import YOLO

KINDS = ["person", "car", "truck", "bus", "motorcycle", "bicycle", "dog", "cat", "backpack", "handbag", "suitcase", "cell phone", "knife",
         "baseball bat", "umbrella", "bottle"]
gt = COCO(sys.argv[1])
cats = {c["name"]: c["id"] for c in gt.loadCats(gt.getCatIds())}
ids = sorted(i["id"] for i in gt.dataset["images"] if i["height"] > i["width"] * 1.2)
net = YOLO(sys.argv[3] + ".pt")
torch.set_num_threads(4)
res, start = [], time.time()
for n, i in enumerate(ids):
    f = Path(sys.argv[2]) / gt.imgs[i]["file_name"]
    r = net.predict(str(f), imgsz=(1024, 576), conf=.01, iou=.5, max_det=300, verbose=False)[0]
    for (a, b, c, d), p, k in zip(r.boxes.xyxy.tolist(), r.boxes.conf.tolist(), r.boxes.cls.tolist()):
        res.append({"image_id": i, "category_id": cats[net.names[int(k)]], "bbox": [a, b, c - a, d - b], "score": p})
took = (time.time() - start) / len(ids)


def ap(kinds, one=False):
    e = COCOeval(gt, gt.loadRes(res), "bbox")
    e.params.imgIds, e.params.catIds, e.params.useCats = ids, [cats[k] for k in kinds], 1
    e.evaluate(); e.accumulate()
    p = e.eval["precision"][:, :, :, :, 2]                # overlap, recall, kind, size (all, small, medium, large)
    mean = lambda x: 100 * x[x > -1].mean() if (x > -1).any() else float("nan")
    half = p[0, :, :, 0]                                  # overlap at least one half
    found = [100 * e.params.recThrs[np.nonzero(half[:, k] >= .9)[0].max()] if (half[:, k] >= .9).any() else 0 for k in range(half.shape[1]) if (half[:, k] > -1).any()]
    return [mean(p[..., 0]), mean(p[0, ..., 0]), mean(p[..., 1]), float(np.mean(found))]


import contextlib, io
out = {}
with contextlib.redirect_stdout(io.StringIO()):
    for name, kinds in [("person", ["person"]), ("vehicles", ["car", "truck", "bus"]), ("two-wheelers", ["motorcycle", "bicycle"]), ("animals", ["dog", "cat"]),
                        ("things", KINDS[8:])]:
        out[name] = ap(kinds)
print(f"{sys.argv[3]}: {len(ids)} upright pictures, {took * 1000:.0f} ms each on this machine, {sum(p.numel() for p in net.model.parameters()) / 1e6:.1f} M weights")
for k, v in out.items():
    print(f"RESULT {sys.argv[3]:9s} {k:13s} AP {v[0]:5.1f}  AP50 {v[1]:5.1f}  small ones {v[2]:5.1f}  found at 10 % wrong {v[3]:5.1f}")
Path(f"coco-{sys.argv[3]}.json").write_text(json.dumps(out))
