"""Person crops from Open Images V7, cut exactly like the app does it (CameraPipeline.personROI).
validation = for choosing settings, test = only for checking them. Annotations CC BY 4.0, pictures CC BY 2.0."""
import json, sys
from pathlib import Path
from PIL import Image

LONG, SHORT = {"Rifle", "Shotgun"}, {"Handgun"}
BLADE = {"Knife", "Kitchen knife", "Dagger", "Sword"}
WEAPONS = LONG | SHORT | BLADE | {"Weapon", "Axe", "Bomb", "Bow and arrow", "Cannon", "Missile", "Tank", "Chainsaw"}
# Things people hold that look a bit like a weapon.
LOOKALIKE = ["Umbrella", "Guitar", "Violin", "Flute", "Camera", "Mobile phone", "Tripod", "Microphone",
             "Tennis racket", "Baseball bat", "Hammer", "Crutch", "Bicycle", "Ski"]
PEOPLE = {"Person", "Man", "Woman", "Boy", "Girl"}

def roi(b, W, H, aspect=448 / 800):
    x, y, w, h = b
    x, w, y, h = x - .35 * w, 1.7 * w, y - .08 * h, 1.16 * h
    if w * W / (h * H) < aspect:
        n = h * H * aspect / W; x -= (n - w) / 2; w = n
    else:
        n = w * W / aspect / H; y -= (n - h) / 2; h = n
    x2, y2 = min(1, x + w), min(1, y + h); x, y = max(0, x), max(0, y)
    return x, y, x2 - x, y2 - y

def build(split, out, guns, others):
    import fiftyone.zoo as foz
    out = Path(out); out.mkdir(parents=True, exist_ok=True); rows = []
    jobs = [("gun", ["Rifle", "Shotgun", "Handgun"], guns), ("blade", ["Knife", "Sword", "Dagger"], guns // 3)] + \
           [("other", [c], others) for c in LOOKALIKE]
    seen = set()
    for kind, classes, n in jobs:
        try:
            ds = foz.load_zoo_dataset("open-images-v7", split=split, label_types=["detections"], classes=classes,
                                      max_samples=n, shuffle=True, seed=1, dataset_name=f"{split}-{kind}-{classes[0]}")
        except Exception as e:
            print("skipped", classes, e); continue
        for s in ds:
            if s.filepath in seen or s.ground_truth is None: continue
            seen.add(s.filepath)
            dets = s.ground_truth.detections
            arms = [d for d in dets if d.label in WEAPONS]
            if kind == "other" and arms: continue
            im = Image.open(s.filepath).convert("RGB"); W, H = im.size
            ppl = sorted((d for d in dets if d.label in PEOPLE and d.bounding_box[3] * H >= 90),
                         key=lambda d: -d.bounding_box[2] * d.bounding_box[3])
            for k, p in enumerate(ppl[:2]):
                x, y, w, h = roi(p.bounding_box, W, H)
                inside = []
                for d in arms:
                    a = d.bounding_box; cx, cy = a[0] + a[2] / 2, a[1] + a[3] / 2
                    if x < cx < x + w and y < cy < y + h:
                        inside.append([d.label, (a[0] - x) / w, (a[1] - y) / h, a[2] / w, a[3] / h])
                if arms and not inside: continue
                f = f"{split}-{len(rows):05d}.jpg"
                im.crop((int(x * W), int(y * H), int((x + w) * W), int((y + h) * H))).resize((448, 800), Image.BILINEAR).save(out / f, quality=92)
                rows.append({"file": f, "kind": kind, "class": classes[0], "arms": inside, "px": round(p.bounding_box[3] * H),
                             "src": Path(s.filepath).stem})
    (out / f"{split}.json").write_text(json.dumps(rows))
    print(split, len(rows), "crops,", sum(any(a[0] in LONG for a in r["arms"]) for r in rows), "with a long gun,",
          sum(any(a[0] in SHORT for a in r["arms"]) for r in rows), "with a handgun,", sum(not r["arms"] for r in rows), "without weapon")

if __name__ == "__main__":
    build("validation", sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))
    build("test", sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))
