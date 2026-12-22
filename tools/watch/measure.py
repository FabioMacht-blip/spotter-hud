"""How often is the watchdog right?   measure.py <folder with labels l/*.txt and the models' answers *.json>
The phone's model and the big models looked at the same public pictures (COCO val2017, labelled by people, never used for training),
the big ones through the live picture's compression. Single pictures: in a video a mistake must also stay for a while, so this is the
hard case. Half of the pictures is for choosing the borders, only the other half counts."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server"))
import watchdog as w

COCO = ("person bicycle car motorcycle airplane bus train truck boat traffic_light fire_hydrant stop_sign parking_meter bench bird cat dog horse sheep cow elephant bear "
        "zebra giraffe backpack umbrella handbag tie suitcase frisbee skis snowboard sports_ball kite baseball_bat baseball_glove skateboard surfboard tennis_racket bottle "
        "wine_glass cup fork knife spoon bowl banana apple sandwich orange broccoli carrot hot_dog pizza donut cake chair couch potted_plant bed dining_table toilet tv laptop "
        "mouse remote keyboard cell_phone microwave oven toaster sink refrigerator book clock vase scissors teddy_bear hair_drier toothbrush").replace("_", "-").split(" ")
COCO = [c.replace("-", " ") for c in COCO]
SHOW = {"car": .42, "truck": .47, "bus": .5, "motorcycle": .43, "bicycle": .42, "train": .7, "person": .42}      # ObjectTracker.showConf
root = Path(sys.argv[1])
box = lambda v: (v[0] - v[2] / 2, v[1] - v[3] / 2, v[2], v[3])
load = lambda n: {k: [(COCO[c], q, box(b)) for c, q, *b in v] for k, v in json.loads((root / f"{n}.json").read_text()).items()}
truth = {f.stem: [(COCO[int(l.split()[0])], box([float(x) for x in l.split()[1:]])) for l in f.read_text().split("\n") if l] for f in (root / "l").glob("*.txt")}
phones = {n: load(f"{n}-768-phone") for n in ("yolo26l", "yolo26s") if (root / f"{n}-768-phone.json").exists()}
big = {n: load(n) for n in ("yolo26x-1024", "rtdetr-x-640") if (root / f"{n}.json").exists()}
size = 640


def check(phone, judges, keys, strict):
    right, wrong, real = {}, {}, {"missed": 0, "false": 0}
    caught = {"missed": 0, "false": 0}
    for k in keys:
        items = [{"kind": "", "label": l, "conf": q, "sure": True, "box": b} for l, q, b in phone[k] if w.sort_of(l) and q >= SHOW[l] * .85]
        marks = [(w.sort_of(l), b) for l, b in truth[k] if w.sort_of(l)]
        found = w.compare(items, [j[k] for j in judges], size, size, True, strict)
        touch = lambda a, b: w.overlap(a, b) >= .3 or w.inside(a, b) > .7 or w.inside(b, a) > .7
        for f in found:
            s = w.sort_of(f["label"])
            there = any(t == s and w.overlap(b, f["box"]) >= .5 for t, b in marks)
            ok = {"missed": there, "mixup": there, "shifted": there, "false": not any(touch(b, f["box"]) for t, b in marks),
                  "double": sum(t == s and w.overlap(b, f["box"]) >= .4 for t, b in marks) <= 1}[f["kind"]]
            (right if ok else wrong)[f["kind"]] = (right if ok else wrong).get(f["kind"], 0) + 1
        for t, b in marks:
            if b[3] * size >= w.HIGH and b[2] * size >= w.SIDE and not any(w.sort_of(i["label"]) == t and touch(i["box"], b) for i in items):
                real["missed"] += 1
                caught["missed"] += any(f["kind"] in ("missed", "mixup") and w.sort_of(f["label"]) == t and w.overlap(f["box"], b) >= .5 for f in found)
        for i in items:
            if i["box"][3] * size >= w.HIGH and i["box"][2] * size >= w.SIDE and not any(touch(b, i["box"]) for t, b in marks):
                real["false"] += 1
                caught["false"] += any(f["kind"] == "false" and f["box"] == i["box"] for f in found)
    return right, wrong, real, caught


keys = sorted(set(truth) & set.intersection(*(set(v) for v in [*phones.values(), *big.values()])))
print(len(keys), "pictures")
sets = {n: [v] for n, v in big.items()} | ({"both": list(big.values())} if len(big) > 1 else {})
for p, phone in phones.items():
    for n, judges in sets.items():
        for sure in ((.5, .6, .7, .8) if len(sys.argv) < 3 else (w.SURE,)):
            for part, ks in (("choose", keys[::2]), ("count", keys[1::2])):
                w_s = {k: sure - w.SURE for k in ("missed", "mixup", "shifted")}
                r, f, real, got = check(phone, judges, ks, w_s)
                if part == "choose" or len(sys.argv) > 2 or sure == .6:
                    print(f"{p} {n:13} sure {sure} {part:6} " + "  ".join(f"{k} right {r.get(k, 0)}/{r.get(k, 0) + f.get(k, 0)}" for k in ("missed", "false", "mixup", "shifted", "double"))
                          + f"  | of all mistakes: missed {got['missed']}/{real['missed']}, false {got['false']}/{real['false']}")
