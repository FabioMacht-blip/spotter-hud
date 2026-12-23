"""Has a finder that went on learning forgotten something? Before and now on the same pictures of COCO val2017 (never used for training by
either of them) at the app's input size. The app looks for many kinds of things with it, the training only had people and vehicles.
Usage: forget.py look <part> <parts> <annotations json> <pictures folder> <out folder> <name=model.pt> ...
       forget.py report <annotations json> <folder with all parts> <name> <name>"""
import contextlib
import io
import json
import sys
from pathlib import Path

import numpy as np
from pycocotools.coco import COCO
from pycocotools.cocoeval import COCOeval

GROUPS = {"vehicles": ["car", "truck", "bus"], "two-wheelers": ["motorcycle", "bicycle"],
          "things": ["backpack", "handbag", "suitcase", "cell phone", "knife", "baseball bat", "umbrella", "bottle"]}
if sys.argv[1] == "look":
    import torch
    from ultralytics import YOLO
    part, parts, out = int(sys.argv[2]), int(sys.argv[3]), Path(sys.argv[6])
    out.mkdir(parents=True, exist_ok=True); torch.set_num_threads(4)
    gt = COCO(sys.argv[4]); cats = {c["name"]: c["id"] for c in gt.loadCats(gt.getCatIds())}
    ids = sorted(gt.getImgIds())[part::parts]
    for name, file in (a.split("=") for a in sys.argv[7:]):
        net, res = YOLO(file), []
        for i in ids:
            r = net.predict(str(Path(sys.argv[5]) / gt.imgs[i]["file_name"]), imgsz=(1024, 576), conf=.01, iou=.5, max_det=300, verbose=False)[0]
            res += [{"image_id": i, "category_id": cats[net.names[int(k)]], "bbox": [round(a, 1), round(b, 1), round(c - a, 1), round(d - b, 1)], "score": round(p, 4)}
                    for (a, b, c, d), p, k in zip(r.boxes.xyxy.tolist(), r.boxes.conf.tolist(), r.boxes.cls.tolist())]
        (out / f"{name}-{part}.json").write_text(json.dumps(res)); print(name, len(ids), "pictures", len(res), "finds")
    sys.exit()

gt = COCO(sys.argv[2]); names = {c["id"]: c["name"] for c in gt.loadCats(gt.getCatIds())}; order = sorted(names)
count = {k: len(gt.getAnnIds(catIds=[k], iscrowd=False)) for k in order}
table = {}
for name in sys.argv[4:]:
    res = [d for f in sorted(Path(sys.argv[3]).rglob(f"{name}-*.json")) for d in json.loads(f.read_text())]
    with contextlib.redirect_stdout(io.StringIO()):
        e = COCOeval(gt, gt.loadRes(res), "bbox"); e.evaluate(); e.accumulate()
    p = e.eval["precision"][0, :, :, 0, 2]                                     # overlap at least one half, all sizes
    table[name] = {names[k]: (100 * p[:, n].mean(), 100 * max([0, *e.params.recThrs[p[:, n] >= .9]])) for n, k in enumerate(order)}
a, b = sys.argv[4:]
kinds = sorted(table[a], key=lambda k: table[b][k][0] - table[a][k][0])
for g, m in [("all 80", list(table[a])), *GROUPS.items()]:
    x = [[np.mean([table[n][k][j] for k in m]) for n in (a, b)] for j in (0, 1)]
    print(f"RESULT {g:15s} AP50 {x[0][0]:5.1f} -> {x[0][1]:5.1f}   found when one in ten is wrong {x[1][0]:5.1f} -> {x[1][1]:5.1f}")
number = {names[k]: v for k, v in count.items()}
for k in kinds:
    print(f"RESULT   {k:15s} AP50 {table[a][k][0]:5.1f} -> {table[b][k][0]:5.1f} ({table[b][k][0] - table[a][k][0]:+5.1f})   found {table[a][k][1]:5.1f} -> {table[b][k][1]:5.1f}   {number[k]} drawn in")
