"""Pictures for the face finder: data.py <out> <number for training>.  Open Images V7, annotations CC BY 4.0.
The finder only says where a face is, so that it can be covered. It knows nobody and learns nothing about anybody.
Pictures where a whole group shares one box are left out (the single faces in it are not marked); toys, animals and
hands without people are added, because they were mistaken for faces."""
import shutil, sys
from pathlib import Path
import fiftyone.zoo as foz

out, number = Path(sys.argv[1]), int(sys.argv[2])
PEOPLE = {"Person", "Man", "Woman", "Boy", "Girl", "Human face", "Human head", "Human eye", "Human nose", "Human mouth", "Human ear", "Human hair", "Human beard", "Human body"}
NOTHING = ["Teddy bear", "Cat", "Dog", "Monkey", "Doll", "Human hand", "Glove", "Pillow"]
count = {}


def write(ds, split, faces):
    img, lab = out / "images" / split, out / "labels" / split
    img.mkdir(parents=True, exist_ok=True); lab.mkdir(parents=True, exist_ok=True)
    n = 0
    for s in ds:
        dets = s.ground_truth.detections if s.ground_truth else []
        mine = [d for d in dets if d.label == "Human face"]
        if faces and (not mine or any(d["IsGroupOf"] for d in mine)):
            continue
        if not faces and any(d.label in PEOPLE for d in dets):
            continue
        name = Path(s.filepath).name
        shutil.copy(s.filepath, img / name)
        (lab / name).with_suffix(".txt").write_text("".join(
            f"0 {x + w / 2:.5f} {y + h / 2:.5f} {w:.5f} {h:.5f}\n" for x, y, w, h in (d.bounding_box for d in mine)))
        n += 1
        count[split, "faces"] = count.get((split, "faces"), 0) + len(mine)
    count[split, "with" if faces else "without"] = n


for split, to, n in (("train", "train", number), ("validation", "val", 700)):
    load = lambda classes, k, tag: foz.load_zoo_dataset("open-images-v7", split=split, label_types=["detections"], classes=classes, max_samples=k,
                                                        shuffle=True, seed=0, dataset_name=f"faces-{to}-{tag}")
    write(load(["Human face"], n, "with"), to, True)
    write(load(NOTHING, n // 6, "without"), to, False)
(out / "data.yaml").write_text(f"path: {out.resolve()}\ntrain: images/train\nval: images/val\nnames: {{0: face}}\n")
print("RESULT", count)
