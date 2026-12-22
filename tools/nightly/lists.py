"""Night training, step 1: which pictures of Open Images V7 can be used for what (annotations CC BY 4.0, pictures CC BY 2.0).
Usage: lists.py <faces|weapons>  →  lists-<subject>.json.gz.  Reads five gigabytes of official lists, so the result is kept.

Everything rests on what people said about the pictures, never on the opinion of another model:
  pos   somebody drew a box around a face / a weapon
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
SUBJECTS = {
    # classes: what the model tells apart; targets: the ones that count; asked: a "no" to one of these makes a good look-alike;
    # never: none of these may be in a picture without a target
    "faces": {"classes": {"face": ["Human face"]}, "targets": ["face"], "asked": ["Human face"], "never": ["Human face"], "own_gate": False},
    "weapons": {"classes": THINGS, "targets": ["firearm", "knife"],
                "asked": ["Handgun", "Rifle", "Shotgun", "Gun", "Firearm", "Revolver", "Assault rifle", "Machine gun", "Weapon", "Knife", "Dagger", "Sword"],
                "never": ["Handgun", "Rifle", "Shotgun", "Gun", "Firearm", "Revolver", "Assault rifle", "Machine gun", "Weapon", "Knife", "Kitchen knife",
                          "Dagger", "Sword", "Airsoft gun", "Cannon", "Bow and arrow", "Tank", "Missile"],
                # One picture in 14 of the train part was never trained on (weapons/data.py): too few weapons in the validation part.
                "own_gate": True}}
MOST = {"train": 40000, "gate": 1500, "test": 1500}


def lines(url, codes):
    """The lines of an official list that name one of the classes; grep is much faster at this than Python."""
    p = subprocess.Popen(["bash", "-o", "pipefail", "-c", f"curl -sSf --retry 3 {ROOT}{url} | grep -F " + " ".join(f"-e ',{c},'" for c in codes)],
                         stdout=subprocess.PIPE, text=True)
    yield from (l.rstrip("\n").split(",") for l in p.stdout)
    assert p.wait() == 0, url


def main(subject):
    S = SUBJECTS[subject]
    words = {r[0]: r[1] for f in ("v7/oidv7-class-descriptions.csv", "v5/class-descriptions-boxable.csv")
             for r in csv.reader(io.StringIO(urllib.request.urlopen(ROOT + f).read().decode()))}
    boxed = {r[1]: r[0] for r in csv.reader(io.StringIO(urllib.request.urlopen(ROOT + "v5/class-descriptions-boxable.csv").read().decode()))}
    code = {**{v: k for k, v in words.items()}, **boxed}
    known = [n for v in S["classes"].values() for n in v]
    targets = {n for t in S["targets"] for n in S["classes"][t]}
    assert not [n for n in known + S["asked"] if n not in code]
    out = {f"{part}_{kind}": {} for part in MOST for kind in ("pos", "neg")}
    for split in BOXES:
        box = defaultdict(list)
        for p in lines(BOXES[split], [code[n] for n in dict.fromkeys(known + PEOPLE)]):
            x, y = float(p[4]), float(p[6])
            box[p[0]].append([words[p[2]], round(x, 5), round(y, 5), round(float(p[5]) - x, 5), round(float(p[7]) - y, 5), int(p[10] == "1"), int(p[11] == "1")])
        no, yes = set(), set()
        for p in lines(SAID[split], [code[n] for n in dict.fromkeys(S["asked"] + S["never"]) if n in code]):
            n = words[p[2]]
            if float(p[3]) == 0 and n in S["asked"]: no.add(p[0])
            if float(p[3]) == 1 and n in S["never"]: yes.add(p[0])
        for i in sorted(set(box) | no):
            mine = [b for b in box.get(i, []) if b[0] in targets]
            part = "test" if split == "test" else "gate" if split == "validation" or S["own_gate"] and int(i[:6], 16) % 14 == 0 else "train"
            # Groups in one box, drawings and toys teach nothing.
            kind = "pos" if mine and not any(b[5] or b[6] for b in mine) else "neg" if not mine and i in no and i not in yes else None
            if kind:
                out[f"{part}_{kind}"][f"{split}/{i}"] = box.get(i, [])
        print(split, "boxes in", len(box), "pictures; people said no in", len(no), flush=True)
    for k, v in out.items():                 # the names of the pictures are random, so the first ones in order are a fair choice
        most = MOST[k.split("_")[0]]
        out[k] = dict(sorted(v.items(), key=lambda x: x[0].split("/")[1])[:most])
        print(f"{k:12s} {len(v):7d} pictures, {len(out[k])} kept", flush=True)
    assert all(out.values()), "a part is empty"
    with gzip.open(f"lists-{subject}.json.gz", "wt") as f:
        json.dump(out, f)


if __name__ == "__main__":
    main(sys.argv[1])
