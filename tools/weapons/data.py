"""Training pictures for the app's own weapon finder from the *train* part of Open Images V7 (annotations CC BY 4.0,
pictures CC BY 2.0). Its validation and test parts stay untouched: they are used to compare models (crops.py)."""
import json, random, sys
from collections import Counter
from pathlib import Path
import fiftyone.zoo as foz
from PIL import Image
# Look-alikes are classes of their own, so the model learns the difference instead of only "not a weapon".
CLASSES = {
    "firearm": ["Handgun", "Rifle", "Shotgun"], "knife": ["Knife", "Kitchen knife", "Dagger", "Sword"], "axe": ["Axe"],
    "bat": ["Baseball bat"], "scissors": ["Scissors"], "phone": ["Mobile phone"], "camera": ["Camera"], "tripod": ["Tripod"],
    "umbrella": ["Umbrella"], "instrument": ["Guitar", "Violin", "Flute"], "tool": ["Drill (Tool)", "Hammer", "Screwdriver", "Wrench", "Flashlight"],
    "stick": ["Crutch", "Ski", "Tennis racket"], "small": ["Remote control", "Microphone", "Hair dryer", "Binoculars"]}
NAMES = list(CLASSES); OF = {c: i for i, v in enumerate(CLASSES.values()) for c in v}
UNCLEAR = {"Weapon", "Cannon", "Bow and arrow", "Chainsaw", "Tank", "Missile"}

def main(out, scale):
    out = Path(out); count, seen = Counter(), set()
    for s in ("train", "val"):
        (out / "images" / s).mkdir(parents=True, exist_ok=True); (out / "labels" / s).mkdir(parents=True, exist_ok=True)
    for cls in OF:
        limit = int({"firearm": 2000, "knife": 350, "axe": 300}.get(NAMES[OF[cls]], 170) * scale) + 3
        try:
            ds = foz.load_zoo_dataset("open-images-v7", split="train", label_types=["detections"], classes=[cls],
                                      max_samples=limit, shuffle=True, seed=7, dataset_name="train-" + cls)
        except Exception as e:
            print("skipped", cls, e); continue
        for s in ds:
            if s.filepath in seen or s.ground_truth is None: continue
            seen.add(s.filepath); d = s.ground_truth.detections
            if any(x.label in UNCLEAR for x in d) and not any(OF.get(x.label) == 0 for x in d): continue
            lines = [f"{OF[x.label]} {x.bounding_box[0] + x.bounding_box[2] / 2:.5f} {x.bounding_box[1] + x.bounding_box[3] / 2:.5f} "
                     f"{x.bounding_box[2]:.5f} {x.bounding_box[3]:.5f}" for x in d if x.label in OF]
            if not lines: continue
            part = "val" if len(seen) % 14 == 0 else "train"; stem = Path(s.filepath).stem
            im = Image.open(s.filepath).convert("RGB"); im.thumbnail((640, 640)); im.save(out / "images" / part / f"{stem}.jpg", quality=90)
            (out / "labels" / part / f"{stem}.txt").write_text("\n".join(lines))
            count[part] += 1; count.update(NAMES[int(l.split()[0])] for l in lines)
    (out / "data.yaml").write_text(json.dumps({"path": str(out.resolve()), "train": "images/train", "val": "images/val", "names": dict(enumerate(NAMES))}))
    print(dict(count)); assert count["firearm"] > 20 * min(1, scale) and count["val"]
main(sys.argv[1], float(sys.argv[2]))
