"""Pictures from Open Images V7 for testing the rules around Apple's detectors: big hands, close people, small people."""
import json, sys
from pathlib import Path
import fiftyone.zoo as foz
from PIL import Image
out, n = Path(sys.argv[1]), int(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)
PEOPLE = {"Person", "Man", "Woman", "Boy", "Girl"}
rows = []
for split in ("validation", "test"):
    for kind, cls in (("hand", "Human hand"), ("close", "Human face"), ("small", "Person"), ("none", "Building")):
        ds = foz.load_zoo_dataset("open-images-v7", split=split, label_types=["detections"], classes=[cls],
                                  max_samples=n * 5, shuffle=True, seed=3, dataset_name=f"{split}-{kind}")
        k = 0
        for s in ds:
            if k >= n or s.ground_truth is None: continue
            d = s.ground_truth.detections
            box = lambda names: [[round(v, 4) for v in x.bounding_box] for x in d if x.label in names]
            hands, faces, people = box({"Human hand"}), box({"Human face"}), box(PEOPLE)
            if kind == "hand" and (faces or not any(h[2] * h[3] > .2 for h in hands)): continue
            if kind == "close" and not any(p[2] * p[3] > .3 for p in people): continue
            if kind == "small" and (not people or max(p[2] for p in people) > .2): continue
            if kind == "none" and (people or faces or hands): continue
            f = f"{split}-{kind}-{k:03d}.jpg"
            im = Image.open(s.filepath).convert("RGB"); im.thumbnail((1280, 1280)); im.save(out / f, quality=92)
            rows.append({"file": f, "split": split, "kind": kind, "hands": hands, "faces": faces, "people": people}); k += 1
        print(split, kind, k)
(out / "rows.json").write_text(json.dumps(rows))
