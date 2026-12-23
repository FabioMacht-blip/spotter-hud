"""One close look by each weapon finder at every person of the check pictures, sharp and shaky: looks.py <crops> <out.json> <name=model.pt>..."""
import json, sys
from pathlib import Path
import torch
from PIL import Image
from ultralytics import YOLO
from rough import rough
torch.set_num_threads(4)
crops, out, res = Path(sys.argv[1]), Path(sys.argv[2]), {}
files = sorted(crops.glob("*.jpg"))
for a in sys.argv[3:]:
    k, f = a.split("="); m = YOLO(f)
    for kind in ("sharp", "rough"):
        d = res.setdefault(kind, {}).setdefault(k, {})
        for i in range(0, len(files), 16):
            ims = [Image.open(x).convert("RGB") for x in files[i:i + 16]]
            if kind == "rough": ims = [rough(im, x.name) for im, x in zip(ims, files[i:i + 16])]
            for x, r in zip(files[i:i + 16], m.predict([im.resize((448, 800), Image.BILINEAR) for im in ims], imgsz=(800, 448), conf=.02, iou=.45, verbose=False)):
                best = {}
                for b, q, c in zip(r.boxes.xywhn.tolist(), r.boxes.conf.tolist(), r.boxes.cls.tolist()):
                    if b[2] * b[3] < .6: best[int(c)] = max(best.get(int(c), 0), round(q, 3))
                d[x.name] = best
        print(k, kind, len(d), flush=True)
out.write_text(json.dumps(res))
