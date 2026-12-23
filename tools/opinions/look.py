"""How much is a second opinion worth? Everything the app's finders believe to see on pictures of houses, churches, desks and landscapes
(Open Images V7 validation, annotations CC BY 4.0, pictures CC BY 2.0), on real trains and vehicles, and on firearms without a person.
Every find is looked at again from close up by the other finder, the way the app could do it.
Each picture is shown like the camera sees it: upright, wide ones as on a screen above a dark desk, every second one shaky (tools/weapons/rough.py).
Usage: look.py <part> <parts> <out folder> [name=model.pt ...]; then report.py <folder with the parts>"""
import csv
import io
import json
import random
import sys
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = "https://storage.googleapis.com/openimages/"
SCENES = ["House", "Building", "Church", "Column", "Altar", "Statue", "Desk", "Computer keyboard", "Room", "Kitchen", "Mountain", "Landscape", "Village",
          "Ruins", "Bridge", "Fence", "Furniture", "Shoe", "Beach", "Garden"]
GUNS, PEOPLE = {"Rifle", "Shotgun", "Handgun"}, {"Person", "Man", "Woman", "Boy", "Girl", "Human face", "Human body", "Human head", "Human arm", "Human hand"}
CARS = {"Car", "Taxi", "Limousine", "Van", "Ambulance", "Truck", "Bus"}
RIDE = CARS | {"Train", "Vehicle", "Land vehicle", "Motorcycle", "Bicycle", "Cart", "Golf cart", "Tank", "Wheel", "Tire", "Boat", "Airplane", "Watercraft", "Helicopter"}
ROAD = {"car", "truck", "bus", "train", "motorcycle", "bicycle"}
same = lambda a, b: a == b or {a, b} <= {"car", "truck", "bus"} or {a, b} <= {"motorcycle", "bicycle"}


def table(url):
    return csv.DictReader(io.StringIO(urllib.request.urlopen(ROOT + url).read().decode()))


def choose():
    """What is in which picture, as people said."""
    name = {r["LabelName"]: r["DisplayName"] for r in table("v7/oidv7-class-descriptions.csv")}
    name.update({r[0]: r[1] for r in csv.reader(io.StringIO(urllib.request.urlopen(ROOT + "v5/class-descriptions-boxable.csv").read().decode()))})
    boxes, yes = defaultdict(list), defaultdict(set)
    for r in table("v5/validation-annotations-bbox.csv"):
        x, y = float(r["XMin"]), float(r["YMin"])
        boxes[r["ImageID"]].append((name[r["LabelName"]], x, y, float(r["XMax"]) - x, float(r["YMax"]) - y, r["IsGroupOf"] == "1" or r["IsDepiction"] == "1"))
    for r in table("v7/oidv7-val-annotations-human-imagelabels.csv"):
        if float(r["Confidence"]) == 1 and r["LabelName"] in name:
            yes[r["ImageID"]].add(name[r["LabelName"]])
    out, rnd = {}, random.Random(7)
    kinds = {i: {b[0] for b in v} for i, v in boxes.items()}
    good = lambda i, want: any(b[0] in want and not b[5] and b[3] * b[4] > .02 for b in boxes[i])
    ids = sorted(set(boxes) | set(yes)); rnd.shuffle(ids)
    for i in [i for i in ids if i in kinds and good(i, {"Train"})][:160]: out[i] = "train"
    for i in [i for i in ids if i in kinds and "Train" not in kinds[i] and good(i, CARS)][:160]: out.setdefault(i, "car")
    for i in [i for i in ids if i in kinds and good(i, GUNS) and not (kinds[i] | yes[i]) & PEOPLE][:160]: out.setdefault(i, "firearm")
    calm = [i for i in ids if not (kinds.get(i, set()) | yes[i]) & (RIDE | GUNS | PEOPLE | {"Weapon", "Gun", "Firearm", "People", "Crowd", "Cannon", "Bow and arrow"})]
    for s in SCENES:
        for i in [i for i in calm if s in yes[i] | kinds.get(i, set()) and i not in out][:34]: out[i] = "scene:" + s
    return [(i, g, [b[:5] for b in boxes.get(i, []) if b[0] in CARS | GUNS | {"Train"}]) for i, g in sorted(out.items())]


def shown(im, i):
    """The picture as the phone sees it, 576 x 1024, and where it lies in there."""
    from PIL import Image
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "weapons"))
    from rough import rough
    if int(i[-1], 16) % 2: im = rough(im, i)
    W, H = 576, 1024
    k = min(W / im.width, H / im.height)
    if im.width > im.height: k *= 1.12                         # a screen is a bit wider than the picture of the phone
    w, h = round(im.width * k), round(im.height * k)
    c = Image.new("RGB", (W, H), (26, 24, 28)); x, y = (W - w) // 2, 0 if h > .8 * H else int(H * .18)
    c.paste(im.resize((w, h), Image.LANCZOS), (x, y))
    return c, (x / W, y / H, w / W, h / H)


def near(b, grow, shape):
    """The area for a close look (x, y, w, h from 0 to 1): the box with room around it, widened to the shape of the finder's picture."""
    x, y, w, h = b
    cx, cy = x + w / 2, y + h / 2
    w, h = w * grow, h * grow
    if w / h < shape: w = h * shape
    else: h = w / shape
    k = min(1, 1 / w, 1 / h); w, h = w * k, h * k
    return min(1 - w, max(0, cx - w / 2)), min(1 - h, max(0, cy - h / 2)), w, h


def iou(a, b):
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]); h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    return 0 if w <= 0 or h <= 0 else w * h / (a[2] * a[3] + b[2] * b[3] - w * h)


def main(part, parts, out, extra):
    import torch
    from PIL import Image
    from ultralytics import YOLO, YOLOE
    torch.set_num_threads(4)
    out.mkdir(parents=True, exist_ok=True)
    jobs = choose()
    if part == 0:
        n = defaultdict(int)
        for _, g, _ in jobs: n[g] += 1
        print(dict(n), flush=True)
    jobs = jobs[part::parts]
    WORDS = ["gun", "rifle", "handgun", "knife", "axe", "baseball bat", "hammer", "scissors", "smartphone", "headphones", "camera", "bottle", "cup", "umbrella",
             "flashlight", "book", "wallet", "bag", "remote control", "walking stick", "guitar", "tripod", "microphone", "tennis racket", "tool", "toy"]
    h = YOLOE("yoloe-26l-seg.pt"); h.set_classes(WORDS, h.get_text_pe(WORDS))
    net = {"l": YOLO("yolo26l.pt"), "s": YOLO("yolo26s.pt"), "h": h, "w": YOLO(str(Path(__file__).resolve().parent.parent / "models/weapons.pt")), **{k: YOLO(v) for k, v in extra.items()}}
    WEAPON = [k for k in net if k[0] in "hw"]

    def look(k, im, area=(0, 0, 1, 1), conf=.05):
        W, H = im.size
        c = im if area == (0, 0, 1, 1) else im.crop((round(area[0] * W), round(area[1] * H), round((area[0] + area[2]) * W), round((area[1] + area[3]) * H)))
        size = (800, 448) if k in WEAPON else (1024, 576)
        c = c.resize(size[::-1], Image.BILINEAR)                # like the app: the area is made to fit
        r = net[k].predict(c, imgsz=size, conf=conf, iou=.5, verbose=False)[0]
        return [(net[k].names[int(q)] if k != "h" else WORDS[int(q)], round(p, 3), [round(area[0] + a / size[1] * area[2], 4), round(area[1] + b / size[0] * area[3], 4),
                 round((x - a) / size[1] * area[2], 4), round((y - b) / size[0] * area[3], 4)])
                for (a, b, x, y), p, q in zip(r.boxes.xyxy.tolist(), r.boxes.conf.tolist(), r.boxes.cls.tolist())]

    def fetch(j):
        try:
            return Image.open(io.BytesIO(urllib.request.urlopen(f"https://open-images-dataset.s3.amazonaws.com/validation/{j[0]}.jpg", timeout=60).read())).convert("RGB")
        except Exception as e:
            print(j[0], e, flush=True)

    gun = lambda d: d[0] in ("gun", "rifle", "handgun", "firearm")
    res = []
    with ThreadPoolExecutor(6) as pool:
        for (i, g, true), im in zip(jobs, pool.map(fetch, jobs)):
            if im is None: continue
            pic, at = shown(im, i)
            r = {"id": i, "group": g, "true": [[b[0], at[0] + b[1] * at[2], at[1] + b[2] * at[3], b[3] * at[2], b[4] * at[3]] for b in true], "whole": {}, "again": [], "weapon": []}
            if g != "firearm":
                for k in [k for k in net if k not in WEAPON]:
                    r["whole"][k] = [d for d in look(k, pic, conf=.2) if d[0] in ROAD | {"person"}]
                for a in ("l", "s"):
                    for d in r["whole"][a]:
                        if d[1] >= .3 and d[2][2] * d[2][3] > .002:
                            other = "s" if a == "l" else "l"
                            seen = look(other, pic, near(d[2], 1.3, 1), .05)
                            r["again"].append([a, *d, max([x[1] for x in seen if same(x[0], d[0]) and iou(x[2], d[2]) > .4], default=0.)])
            # Firearms without a person: the whole picture and its middle with the finder that searches by words, then close looks by all.
            for area in ((0, 0, 1, 1), (.15, .2, .6, .6)):
                for d in look("h", pic, area, .1):
                    if gun(d) and d[2][2] * d[2][3] < .5:
                        side = min(1, max(.35, max(d[2][2], d[2][3]) * 1.8)); x, y = d[2][0] + d[2][2] / 2, d[2][1] + d[2][3] / 2
                        c = (min(1 - side, max(0, x - side / 2)), min(1 - side, max(0, y - side / 2)), side, side)
                        r["weapon"].append([*d, {k: max([q[1] for q in look(k, pic, c, .02) if gun(q) and iou(q[2], d[2]) > .2], default=0.) for k in WEAPON}])
            res.append(r)
            if len(res) % 20 == 0: print(len(res), "of", len(jobs), flush=True)
            if g.startswith("scene") and (any(d[1] >= .5 and d[0] != "person" for v in r["whole"].values() for d in v) or any(d[1] >= .25 for d in r["weapon"])):
                pic.save(out / f"{i}.jpg", quality=70)
    (out / f"part-{part}.json").write_text(json.dumps(res))


if __name__ == "__main__":
    main(int(sys.argv[1]), int(sys.argv[2]), Path(sys.argv[3]), dict(a.split("=") for a in sys.argv[4:]))
