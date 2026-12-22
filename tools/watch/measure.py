"""How often is the watchdog right?   measure.py <folder with labels l/*.txt and the models' answers *.json>
The phone's model and the big models looked at the same public pictures (COCO val2017, labelled by people, never used for training),
the big ones through the live picture's compression. Single pictures: in a video a mistake must also stay for a while, so this is the
hard case: here every suspicion counts by itself, from different log odds on. tools/watch/video.py measures the whole thing on videos."""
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
big = {n: load(n) for n in ("yolo26x-1536", "yolo26x-1024", "rtdetr-x-640") if (root / f"{n}.json").exists()}
size = 640


def check(phone, judges, keys, least, sorts):
    right, wrong, real = {}, {}, {"missed": 0, "false": 0}
    caught = {"missed": 0, "false": 0}
    for k in keys:
        items = [{"kind": "", "label": l, "conf": q, "sure": True, "box": b} for l, q, b in phone[k] if w.sort_of(l) and q >= SHOW[l] * .85]
        marks = [(w.sort_of(l), b) for l, b in truth[k] if w.sort_of(l)]
        found = [f for f in w.compare(items, [j[k] for j in judges], size, size) if f["odds"] >= least and w.sort_of(f["label"]) in sorts]
        for f in found:
            s = w.sort_of(f["label"])
            there = any(t == s and w.overlap(b, f["box"]) >= .5 for t, b in marks)
            ok = {"missed": there, "mixup": there, "shifted": there, "false": not any(w.touch(b, f["box"]) for t, b in marks),
                  "double": sum(t == s and w.overlap(b, f["box"]) >= .4 for t, b in marks) <= 1}[f["kind"]]
            (right if ok else wrong)[f["kind"]] = (right if ok else wrong).get(f["kind"], 0) + 1
        for t, b in marks:
            if t in sorts and b[3] * size >= w.HIGH and b[2] * size >= w.SIDE and not any(w.sort_of(i["label"]) == t and w.touch(i["box"], b) for i in items):
                real["missed"] += 1
                caught["missed"] += any(f["kind"] in ("missed", "mixup") and w.sort_of(f["label"]) == t and w.overlap(f["box"], b) >= .5 for f in found)
        for i in items:
            if w.sort_of(i["label"]) in sorts and i["box"][3] * size >= w.HIGH and i["box"][2] * size >= w.SIDE and not any(w.touch(b, i["box"]) for t, b in marks):
                real["false"] += 1
                caught["false"] += any(f["kind"] == "false" and f["box"] == i["box"] for f in found)
    return right, wrong, real, caught


keys = sorted(set(truth) & set.intersection(*(set(v) for v in [*phones.values(), *big.values()])))
print(len(keys), "pictures")
# The live picture (960 points) is enlarged 1.6 times to 1536. These pictures have 640, so the same enlargement is 1024; at 1536 the
# model starts to see things that are not there (36 of 98 instead of 29 of 53 right).
first = "yolo26x-1024" if "yolo26x-1024" in big else "yolo26x-1536"
sets = {first + " alone": [big[first]]} | ({first + " and rtdetr-x": [big[first], big["rtdetr-x-640"]]} if "rtdetr-x-640" in big else {})
for p, phone in phones.items():
    for n, judges in sets.items():
        for sorts in (("person",), ("car", "bike")):
            for least in (0., 1., 2.):
                r, f, real, got = check(phone, judges, keys, least, sorts)
                say = "  ".join(f"{k} right {r.get(k, 0)}/{r.get(k, 0) + f.get(k, 0)}" for k in ("missed", "false", "mixup", "shifted", "double"))
                print(f"{p:8} {n:28} {'people' if 'person' in sorts else 'vehicles':8} from odds {least}: {say}  | of all mistakes: missed {got['missed']}/{real['missed']}, false {got['false']}/{real['false']}")
