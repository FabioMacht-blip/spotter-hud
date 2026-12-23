"""How likely is it that something is really there when the two big models of the street test suspect it (CHANCE in server/roads_eyes.py)?
  chance.py look <folder> <lists-objects.json.gz> <models> <yolo26s.pt>     all three models look at the photos in <folder>/pics (graphics card)
  chance.py fit <folder>                                                    fits on one half of the photos, says how good that is on the other
Photos of Open Images V7 (pictures CC BY 2.0, annotations CC BY 4.0) in which people have marked the vehicles. Each one is looked at three times:
as it is, spoiled like a poor camera (fog, glare, driving, shaking, darkness; tools/weapons/rough.py), and squeezed like the clips from London."""
import gzip
import json
import random
import sys
import zlib
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(HERE / "server"), str(HERE / "tools/weapons")]
import roads_eyes as r
import watchdog as w

CARS, PEOPLE = {"Car", "Taxi", "Van", "Truck", "Bus", "Limousine", "Ambulance"}, {"Person", "Man", "Woman", "Boy", "Girl"}
WAYS = {"as it is": ("sharp", (1280, 720)), "spoiled": ("sharp", (1280, 720)), "London": ("small", (352, 288))}


def look(folder, lists, models, small):
    import cv2
    from PIL import Image
    from rough import rough
    from ultralytics import YOLO
    marked = json.load(gzip.open(lists))["gate_pos"]
    small, eyes, out = YOLO(small), w.Eyes(Path(models)), []
    for f in sorted((folder / "pics").glob("*.jpg")):
        if f"validation/{f.stem}" not in marked:
            continue
        im = Image.open(f).convert("RGB")
        w0, h0 = im.size
        luck, row = random.Random(f.stem), {"id": f.stem}
        far, poor = luck.choice((1, .6, .4)), luck.random() < .5
        for way, (_, (W, H)) in WAYS.items():
            k, F = W / H, 1 if way == "London" else far             # further away: the photo fills only a part of the picture
            cw, ch = (w0, int(w0 / k)) if w0 / h0 < k else (int(h0 * k), h0)
            x0, y0, real = (w0 - cw) // 2, (h0 - ch) // 2, []
            for label, x, y, bw, bh, *group in marked[f"validation/{f.stem}"]:
                sort = "car" if label in CARS else "person" if label in PEOPLE else None
                a, t, c, d = max(x * w0, x0), max(y * h0, y0), min((x + bw) * w0, x0 + cw), min((y + bh) * h0, y0 + ch)
                if sort and c > a and d > t:                        # groups and things cut off: neither right nor wrong
                    real.append([sort, ((a - x0) / cw * F, (t - y0) / ch * F, (c - a) / cw * F, (d - t) / ch * F), bool(any(group) or c - a <= .5 * bw * w0 or d - t <= .5 * bh * h0)])
            cut = im.crop((x0, y0, x0 + cw, y0 + ch)).resize((int(W * F), int(H * F)), Image.LANCZOS)
            if way == "spoiled" or way == "London" and poor:
                cut = rough(cut, f.stem + way, [[v / F for v in b] for s, b, _ in real if s == "car"])
            pic = np.full((H, W, 3), 114, np.uint8)
            cut = np.asarray(cut)[..., ::-1]
            pic[:cut.shape[0], :cut.shape[1]] = cut
            if way == "London":
                pic = cv2.imdecode(cv2.imencode(".jpg", pic, [cv2.IMWRITE_JPEG_QUALITY, 60])[1], 1)
            row[way] = {"real": real, "judges": eyes.look(pic, r.BIG if way == "London" else None), "phone": eyes._run(small, pic, 1024, .1)}
        out.append(row)
    (folder / "chance.json").write_text(json.dumps(out))
    print(len(out), "photos")


def cases(rows, way, sort):
    """What the big models suspect: (photo, log odds, does the phone show it, is it real, height), and what people marked: (photo, does the phone show it, height)."""
    (kind, (W, H)), said, marked = WAYS[way], [], []
    least = r.SHARP if kind == "sharp" else r.LEAST
    for row in rows:
        x = row[way]
        shown = [i["box"] for i in r.glance(x["phone"]) if w.sort_of(i["label"]) == sort]
        if not any(s == sort for s, *_ in x["real"]):
            continue                                                # nobody was asked about this sort of thing here: a find proves nothing
        real, skip = ([b for s, b, g in x["real"] if s == sort and g == want] for want in (False, True))
        left = list(real)
        for s, _, box, o in r.evidence(x["judges"], W, H, least):
            if s != sort:
                continue
            m = max(left, key=lambda b: w.overlap(b, box), default=None)
            hit = m is not None and w.overlap(m, box) >= .4
            if hit:
                left.remove(m)
            if hit or not any(w.overlap(b, box) >= .3 or w.inside(box, b) > .5 for b in skip):
                said.append((row["id"], o, any(w.overlap(b, box) >= r.FITS for b in shown), hit, box[3] * H))
        marked += [(row["id"], any(w.overlap(b, q) >= r.FITS for b in shown), q[3] * H) for q in real if q[3] * H >= least[1] and q[2] * W >= least[0]]
    return said, marked


def fit(folder):
    rows = json.loads((folder / "chance.json").read_text())
    half = lambda i: zlib.crc32(i.encode()) % 2
    for kind in ("sharp", "small"):
        for sort in ("car", "person"):
            C = {way: cases(rows, way, sort) for way, (k, _) in WAYS.items() if k == kind}
            learn = [z for said, _ in C.values() for z in said if half(z[0]) == 0]
            X, y, b = np.array([[1, *z[1]] for z in learn], float), np.array([z[3] for z in learn], float), np.zeros(3)
            for _ in range(40):                                     # logistic regression, Newton's way
                p = 1 / (1 + np.exp(-X @ b))
                b += np.linalg.solve((X * (p * (1 - p))[:, None]).T @ X + .1 * np.eye(3), X.T @ (y - p) - .1 * b)
            print(f'"{kind}", "{sort}": ({", ".join(f"{v:.2f}" for v in b)})')
            for way, (said, marked) in C.items():
                said, marked = [z for z in said if half(z[0])], [z for z in marked if half(z[0])]
                p, ok = np.array([1 / (1 + np.exp(-b @ [1, *z[1]])) for z in said]), np.array([z[2] for z in said])
                sure = np.array([min(z[1]) >= 0 for z in said])
                print(f"   {way:9s} {len(marked):4d} marked, the phone's model has {100 * np.mean([z[1] for z in marked]):3.0f} % | counted with their chance: "
                      f"{100 * (p * ok).sum() / p.sum():3.0f} % of {p.sum():.0f} | only what both are sure of: {100 * ok[sure].mean():3.0f} % of {sure.sum()}")


if __name__ == "__main__":
    look(Path(sys.argv[2]), *sys.argv[3:]) if sys.argv[1] == "look" else fit(Path(sys.argv[2]))
