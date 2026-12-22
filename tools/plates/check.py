"""Measures the plate finder the way the app uses it, on pictures it never saw (Open Images V7 "test"), and makes the
file small enough for the repository (without the training state).
Per confidence: share of the plates whose area is masked, and wrong masks per 100 vehicles.
Usage: check.py plates.pt out.pt"""
import sys
import numpy as np
import fiftyone.zoo as foz
from PIL import Image
from ultralytics import YOLO
from ultralytics.utils.torch_utils import strip_optimizer

src, out = sys.argv[1:3]
strip_optimizer(src, out)
ds = foz.load_zoo_dataset("open-images-v7", split="test", label_types=["detections"], classes=["Vehicle registration plate"],
                          max_samples=700, shuffle=True, seed=0, dataset_name="plates-test")
cars, plates = YOLO("yolo11m.pt"), YOLO(out)
CONF = (.05, .08, .1, .12, .15, .2, .25, .3, .4)
stat = {(m, c): [0, 0] for m in ("squashed", "fitted") for c in CONF}
n_plates = n_cars = 0


def covered(p, boxes):
    """Share of the plate's area under the masks (grid of points)."""
    x, y = np.meshgrid(np.linspace(p[0], p[2], 24), np.linspace(p[1], p[3], 12))
    hit = np.zeros(x.shape, bool)
    for b in boxes:
        hit |= (x >= b[0]) & (x <= b[2]) & (y >= b[1]) & (y <= b[3])
    return hit.mean()


for s in ds:
    im = Image.open(s.filepath).convert("RGB")
    W, H = im.size
    truth = [(b[0] * W, b[1] * H, (b[0] + b[2]) * W, (b[1] + b[3]) * H)
             for b in (d.bounding_box for d in s.ground_truth.detections if d.label == "Vehicle registration plate")]
    r = cars.predict(im, imgsz=1024, conf=.3, classes=[2, 3, 5, 7], verbose=False)[0].boxes.xyxy.tolist()
    for a in r:
        w, h = a[2] - a[0], a[3] - a[1]
        if w < 40 * W / 720:
            continue
        roi = (max(0, a[0] - .06 * w), max(0, a[1] - .06 * h), min(W, a[2] + .06 * w), min(H, a[3] + .06 * h))
        mine = [t for t in truth if roi[0] <= (t[0] + t[2]) / 2 <= roi[2] and roi[1] <= (t[1] + t[3]) / 2 <= roi[3] and t[2] - t[0] < .6 * w]
        crop = im.crop(tuple(int(v) for v in roi))
        k = min(1, 720 * (roi[2] - roi[0]) / W / crop.width)      # as sharp as the app sees it: camera picture 720 pixels wide
        crop = crop.resize((max(8, int(crop.width * k)), max(8, int(crop.height * k))), Image.BILINEAR)
        n_cars += 1; n_plates += len(mine)
        for mode in ("squashed", "fitted"):
            pic = crop.resize((640, 384), Image.BILINEAR) if mode == "squashed" else crop
            b = plates.predict(pic, imgsz=(384, 640), conf=min(CONF), iou=.45, verbose=False)[0].boxes
            sx, sy = (roi[2] - roi[0]) / pic.width, (roi[3] - roi[1]) / pic.height
            found = [((x0 * sx + roi[0], y0 * sy + roi[1], x1 * sx + roi[0], y1 * sy + roi[1]), c) for (x0, y0, x1, y1), c in zip(b.xyxy.tolist(), b.conf.tolist())]
            found = [(q, c) for q, c in found if q[2] - q[0] < .6 * w and q[3] - q[1] < .5 * h]
            for c0 in CONF:
                masks = [(q[0] - .15 * (q[2] - q[0]), q[1] - .35 * (q[3] - q[1]), q[2] + .15 * (q[2] - q[0]), q[3] + .35 * (q[3] - q[1])) for q, c in found if c >= c0]
                stat[mode, c0][0] += sum(covered(t, masks) >= .9 for t in mine)
                stat[mode, c0][1] += sum(not any(q[0] < (t[0] + t[2]) / 2 < q[2] and q[1] < (t[1] + t[3]) / 2 < q[3] for t in mine) for q in masks)
print(f"{len(ds)} pictures, {n_cars} vehicles, {n_plates} plates")
print("conf    squashed: masked  wrong/100    fitted: masked  wrong/100")
for c in CONF:
    a, b = stat["squashed", c], stat["fitted", c]
    print(f"{c:4.2f}   {100 * a[0] / n_plates:14.1f} {100 * a[1] / n_cars:10.1f} {100 * b[0] / n_plates:17.1f} {100 * b[1] / n_cars:10.1f}")
