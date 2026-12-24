"""Night training, step 1: which pictures of Open Images V7 can be used for what (annotations CC BY 4.0, pictures CC BY 2.0).
Usage: lists.py <faces|weapons|plates|objects>  →  lists-<subject>.json.gz.  Reads five gigabytes of official lists, so the result is kept.

Everything rests on what people said about the pictures, never on the opinion of another model:
  pos   somebody drew a box around a face / a weapon / a plate / a person or vehicle
  neg   somebody was asked "is there one?" and said no. A program had suspected one there, so these are the best look-alikes.
Three parts that never mix: "train" to learn from, "gate" to compare last night's model with the one before, and "test", which
stays closed (night.py test opens it, and writes down every time it does).
"""
import csv
import gzip
import io
import json
import subprocess
import sys
import urllib.request
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "weapons"))
from data import CLASSES as THINGS

ROOT = "https://storage.googleapis.com/openimages/"
BOXES = {"train": "v6/oidv6-train-annotations-bbox.csv", "validation": "v5/validation-annotations-bbox.csv", "test": "v5/test-annotations-bbox.csv"}
SAID = {"train": "v7/oidv7-train-annotations-human-imagelabels.csv", "validation": "v7/oidv7-val-annotations-human-imagelabels.csv",
        "test": "v7/oidv7-test-annotations-human-imagelabels.csv"}
PEOPLE = ["Person", "Man", "Woman", "Boy", "Girl"]
CARS = ["Car", "Taxi", "Limousine", "Van", "Ambulance", "Truck", "Bus", "Motorcycle", "Bicycle"]
# The 80 kinds of things the object finder knows from its first training, in its own order.
COCO = ("person bicycle car motorcycle airplane bus train truck boat traffic_light fire_hydrant stop_sign parking_meter bench bird cat dog horse sheep "
        "cow elephant bear zebra giraffe backpack umbrella handbag tie suitcase frisbee skis snowboard sports_ball kite baseball_bat baseball_glove "
        "skateboard surfboard tennis_racket bottle wine_glass cup fork knife spoon bowl banana apple sandwich orange broccoli carrot hot_dog pizza donut "
        "cake chair couch potted_plant bed dining_table toilet tv laptop mouse remote keyboard cell_phone microwave oven toaster sink refrigerator book "
        "clock vase scissors teddy_bear hair_drier toothbrush").replace("_", " ")
OBJECTS = {"person": PEOPLE, "car": ["Car", "Taxi", "Limousine", "Van", "Ambulance"], "truck": ["Truck"], "bus": ["Bus"], "motorcycle": ["Motorcycle"], "bicycle": ["Bicycle"]}
SUBJECTS = {
    # classes: what the model tells apart; targets: the ones that count, each with its own check; asked: a "no" to one of each
    # group makes a good look-alike; never: none of these may be in a picture without a target
    "faces": {"classes": {"face": ["Human face"]}, "targets": {"face": ["face"]}, "asked": [["Human face"]], "never": ["Human face"], "own_gate": False},
    "weapons": {"classes": THINGS, "targets": {"firearm": ["firearm"], "knife": ["knife"]},
                "asked": [["Handgun", "Rifle", "Shotgun", "Gun", "Firearm", "Revolver", "Assault rifle", "Machine gun", "Weapon", "Knife", "Dagger", "Sword"]],
                "never": ["Handgun", "Rifle", "Shotgun", "Gun", "Firearm", "Revolver", "Assault rifle", "Machine gun", "Weapon", "Knife", "Kitchen knife",
                          "Dagger", "Sword", "Airsoft gun", "Cannon", "Bow and arrow", "Tank", "Missile"],
                # One picture in 14 of the train part was never trained on (weapons/data.py): too few weapons in the validation part.
                "own_gate": True,
                # Hardly any picture with a weapon or a "no" to weapons has one of these marked. They are looked for on purpose (night.py).
                "often": [c for c in THINGS if c not in ("firearm", "knife")], "each": 3000},
    "plates": {"classes": {"plate": ["Vehicle registration plate"]}, "targets": {"plate": ["plate"]}, "asked": [["Vehicle registration plate"]],
               "never": ["Vehicle registration plate"], "own_gate": False},
    # People and vehicles have a specialist each, but both teach the same model: the phone cannot run one model per kind of thing.
    "objects": {"classes": OBJECTS, "targets": {"person": ["person"], "vehicle": ["car", "truck", "bus"], "two-wheeler": ["motorcycle", "bicycle"]},
                "asked": [["Person", "Man", "Woman", "Boy", "Girl"], ["Car", "Vehicle", "Land vehicle", "Truck"]],
                "never": PEOPLE + CARS + ["Human face", "Human head", "Human body", "People", "Crowd", "Vehicle", "Land vehicle"], "own_gate": False,
                # Drawn by chance, 1 picture in 100 shows a truck or a bus, and 9 in 10 a person. So these are also looked for on purpose
                # (night.py), and of each this many pictures are kept beyond MOST.
                "often": ["car", "truck", "bus", "motorcycle", "bicycle"], "each": 20000}}
MOST = {"train": 200000, "gate": 3000, "test": 1500}


def lines(url, codes):
    """The lines of an official list that name one of the classes; grep is much faster at this than Python."""
    p = subprocess.Popen(["bash", "-o", "pipefail", "-c", f"curl -sSf --retry 3 {ROOT}{url} | grep -F " + " ".join(f"-e ',{c},'" for c in codes)],
                         stdout=subprocess.PIPE, text=True)
    yield from (l.rstrip("\n").split(",") for l in p.stdout)
    assert p.wait() == 0, url


def addresses(want, rows):
    """Where the picture was published (Flickr, 640 points wide), for the names in `want`. The data set's own storage holds only the pictures
    with boxes, and most look-alikes have none: of those for people and vehicles 4 in 100 were there, so that specialist hardly
    ever learned what is not a person or a car. rows: lines of the official list of all pictures."""
    out = {}
    for line in rows:
        if line[:16] in want:
            r = next(csv.reader([line]))
            if len(r) == 12 and r[4].startswith("https://creativecommons.org/licenses/by/2.0") and r[10].startswith("https://") and r[11].strip() in ("", "0", "0.0"):
                out[f"{r[1]}/{r[0]}"] = r[10]                        # turned ones are left out
    return out


def main(subject):
    S = SUBJECTS[subject]
    words = {r[0]: r[1] for f in ("v7/oidv7-class-descriptions.csv", "v5/class-descriptions-boxable.csv")
             for r in csv.reader(io.StringIO(urllib.request.urlopen(ROOT + f).read().decode()))}
    boxed = {r[1]: r[0] for r in csv.reader(io.StringIO(urllib.request.urlopen(ROOT + "v5/class-descriptions-boxable.csv").read().decode()))}
    code = {**{v: k for k, v in words.items()}, **boxed}
    known = [n for v in S["classes"].values() for n in v]
    targets = {n for v in S["targets"].values() for t in v for n in S["classes"][t]}
    asked = [n for g in S["asked"] for n in g]
    around = {"weapons": PEOPLE, "plates": CARS}.get(subject, [])        # what the app cuts out before it looks closer
    assert not [n for n in known + asked if n not in code]
    out, spare, often = {f"{part}_{kind}": {} for part in MOST for kind in ("pos", "neg")}, {}, {n: c for c in S.get("often", []) for n in S["classes"][c]}
    for split in BOXES:
        box = defaultdict(list)
        for p in lines(BOXES[split], [code[n] for n in dict.fromkeys(known + around)]):
            x, y = float(p[4]), float(p[6])
            box[p[0]].append([words[p[2]], round(x, 5), round(y, 5), round(float(p[5]) - x, 5), round(float(p[7]) - y, 5), int(p[10] == "1"), int(p[11] == "1")])
        no, yes = [set() for _ in S["asked"]], set()
        for p in lines(SAID[split], [code[n] for n in dict.fromkeys(asked + S["never"]) if n in code]):
            n = words[p[2]]
            if float(p[3]) == 0:
                for g, s in zip(S["asked"], no):
                    if n in g: s.add(p[0])
            if float(p[3]) == 1 and n in S["never"]: yes.add(p[0])
        no = set.intersection(*no)
        for i in sorted(set(box) | no):
            mine = [b for b in box.get(i, []) if b[0] in targets]
            part = "test" if split == "test" else "gate" if split == "validation" or S["own_gate"] and int(i[:6], 16) % 14 == 0 else "train"
            # Groups in one box, drawings and toys teach nothing.
            kind = "pos" if mine and not any(b[5] or b[6] for b in mine) else "neg" if not mine and i in no and i not in yes else None
            if kind:
                out[f"{part}_{kind}"][f"{split}/{i}"] = box.get(i, [])
            elif part == "train" and not mine and i not in yes:        # nobody was asked about a target, but maybe a look-alike is marked
                alike = [b for b in box.get(i, []) if b[0] in often]
                if alike and not any(b[5] or b[6] for b in alike): spare[f"{split}/{i}"] = box[i]
        print(split, "boxes in", len(box), "pictures; people said no in", len(no), flush=True)
    more = {}
    for c in S.get("often", []):             # only to learn from: what is checked stays the same pictures for ever
        every = {**out["train_pos"], **spare}
        ids = sorted((i for i, bs in every.items() if any(b[0] in S["classes"][c] for b in bs)), key=lambda i: i.split("/")[1])[:S["each"]]
        more.update((i, every[i]) for i in ids)
        print(f"{c:12s} {len(ids):7d} pictures looked for on purpose", flush=True)
    for k, v in out.items():                 # the names of the pictures are random, so the first ones in order are a fair choice
        most = MOST[k.split("_")[0]]
        out[k] = dict(sorted(v.items(), key=lambda x: x[0].split("/")[1])[:most])
        print(f"{k:12s} {len(v):7d} pictures, {len(out[k])} kept", flush=True)
    assert all(out.values()), "a part is empty"
    if more: out["train_more"] = {i: b for i, b in more.items() if i not in out["train_pos"]}
    p = subprocess.Popen(["curl", "-sSf", "--retry", "3", ROOT + "2018_04/image_ids_and_rotation.csv"], stdout=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
    out["where"] = addresses({k.split("/")[1] for k in out["train_neg"]}, p.stdout)
    assert p.wait() == 0
    print("addresses for", len(out["where"]), "of", len(out["train_neg"]), "look-alikes", flush=True)
    with gzip.open(f"lists-{subject}.json.gz", "wt") as f:
        json.dump(out, f)


if __name__ == "__main__":
    main(sys.argv[1])
