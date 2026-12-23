"""How honest is the hit rate of the control room (server/quality.py)? Compared with what people have marked:
  quality.py photos <folder> <lists-objects.json.gz> <models> <part> <parts>    photos of Open Images V7, upright like the live picture
  quality.py fit <folder with videos and photos>                               fits CHANCE, REAL and MISSED on one half, checks them on the other
The videos (MOT17, people only) come from video.py, with what the app showed in them (shown.json of the workflow "Tracker check").
Photos: pictures CC BY 2.0, annotations CC BY 4.0; half of them are spoiled as by bad light or a shaking hand (tools/weapons/rough.py)."""
import gzip
import io
import json
import random
import sys
import urllib.request
import zlib
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(HERE / "server"), str(HERE / "tools/weapons")]
import quality as q
import roads_eyes as r
import watchdog as w

W, H, TUNE = 540, 960, ("02", "04", "05", "09")
VEHICLE = {"Car": "car", "Taxi": "car", "Van": "car", "Truck": "car", "Bus": "car", "Limousine": "car", "Ambulance": "car", "Motorcycle": "bike", "Bicycle": "bike"}
SORT = {**VEHICLE, **{k: "person" for k in ("Person", "Man", "Woman", "Boy", "Girl")}}


def photos(root, lists, models, part, parts):
    import cv2
    from PIL import Image
    from rough import rough
    from ultralytics import YOLO
    marked = json.load(gzip.open(lists))["gate_pos"]
    single = lambda name: [b for b in marked[name] if b[0] in SORT and not any(b[5:])]
    names = sorted(filter(single, marked), key=lambda k: zlib.crc32(k.encode()))
    phones, eyes, out = {k: YOLO(str(Path(models) / f"{k}.pt")) for k in ("yolo26l", "yolo26s")}, w.Eyes(Path(models)), []
    for name in names[int(part)::int(parts)]:
        try:
            im = Image.open(io.BytesIO(urllib.request.urlopen(f"https://open-images-dataset.s3.amazonaws.com/{name}.jpg", timeout=30).read())).convert("RGB")
        except OSError as e:
            print(name, e); continue
        (w0, h0), luck = im.size, random.Random(name)
        far, poor = luck.choice((1, .6, .4)), luck.random() < .5
        cw, ch = (w0, int(w0 * H / W)) if w0 / h0 < W / H else (int(h0 * W / H), h0)
        _, x, y, bw, bh, *_ = luck.choice(single(name))          # the phone points at something
        x0, y0 = int(min(max((x + bw / 2) * w0 - cw / 2, 0), w0 - cw)), int(min(max((y + bh / 2) * h0 - ch / 2, 0), h0 - ch))
        real = []
        for label, x, y, bw, bh, *group in marked[name]:
            a, t, c, d = max(x * w0, x0), max(y * h0, y0), min((x + bw) * w0, x0 + cw), min((y + bh) * h0, y0 + ch)
            if label in SORT and c > a and d > t:
                real.append([SORT[label], ((a - x0) / cw * far, (t - y0) / ch * far, (c - a) / cw * far, (d - t) / ch * far),
                             bool(any(group) or c - a <= .5 * bw * w0 or d - t <= .5 * bh * h0)])
        cut = im.crop((x0, y0, x0 + cw, y0 + ch)).resize((int(W * far), int(H * far)), Image.LANCZOS)
        if poor:
            cut = rough(cut, name, [[v / far for v in b] for s, b, _ in real if s != "person"])
        pic = np.full((H, W, 3), 114, np.uint8)
        cut = np.asarray(cut)[..., ::-1]
        pic[:cut.shape[0], :cut.shape[1]] = cut
        pic = cv2.imdecode(cv2.imencode(".jpg", pic, [cv2.IMWRITE_JPEG_QUALITY, 55])[1], 1)
        out.append({"id": name, "set": "photo", "real": real, "judges": eyes.look(pic), **{k: [[i["label"], i["box"]] for i in r.glance(eyes._run(m, pic, 1024, .1))] for k, m in phones.items()}})
        print(len(out), flush=True)
    Path(root).mkdir(parents=True, exist_ok=True)
    (Path(root) / f"photos-{part}.json").write_text(json.dumps(out))


def rows(root):
    """One row per picture: {id, set, learn, real: [[sort, box, does not count]], judges, yolo26l, yolo26s: [[label, box]]}"""
    for f in sorted(root.rglob("photos-*.json")):
        for x in json.loads(f.read_text()):
            yield {**x, "learn": zlib.crc32(x["id"].encode()) % 2 == 0}
    for f in sorted(root.rglob("judges.json")):
        d = f.parent
        real, judges = json.loads((d / "real.json").read_text()), json.loads(f.read_text())
        shown = {m: json.loads((root / m / "mot" / d.name / "shown.json").read_text()) for m in ("yolo26l", "yolo26s")}
        for k, v in judges.items():
            n = int(k)
            if n >= 12 and n < min(len(shown["yolo26l"]), len(real["frames"])):              # nothing can be shown in the first moments
                yield {"id": f"{d.name}/{k}", "set": "video", "learn": d.name[:2] in TUNE, "judges": v, "real": [["person", p["rect"], not p["count"]] for p in real["frames"][n]],
                       **{m: [[i["label"], i["rect"]] for i in s[n]["shown"]] for m, s in shown.items()}}


def cases(x, phone):
    """For each kind: what the big models suspect (log odds, framed?, real?, size), the phone's frames (log odds, real?), and what is there (framed?, size)."""
    judges = [[(l, c, tuple(b)) for l, c, b in j] for j in x["judges"]]
    asked = {s for s, *_ in x["real"]} | ({"person"} if x["set"] == "video" else set())
    big = lambda b: b[3] * H >= q.LEAST[1] and b[2] * W >= q.LEAST[0]
    real, skip = [(s, tuple(b)) for s, b, no in x["real"] if not no and big(b)], [(s, tuple(b)) for s, b, no in x["real"] if no or not big(b)]
    frames = q.frames_of([{"label": l, "kind": "", "box": b} for l, b in x[phone]])
    out = {k: ([], [], []) for k in q.KINDS}
    there = q.things(judges, W, H)
    has, true = q.pairs([(s, b) for s, b, _ in there], frames), q.pairs([(s, b) for s, b, _ in there], real)
    free = lambda s, b: any(t == s and (w.overlap(b, c) >= .3 or w.inside(b, c) > .5) for t, c in skip)
    for n, (s, b, o) in enumerate(there):
        if s in asked and (n in true or not free(s, b)):
            out[q.kind_of(s)][0].append((o, n in has, n in true, q.size_of(b[3] * H)))
    for s, b in frames:
        ok = any(t == s and w.touch(c, b) for t, c in real)
        if s in asked and big(b) and (ok or not free(s, b)):
            out[q.kind_of(s)][1].append((q.seen_at(judges, s, b), ok))
    got = q.pairs(real, frames)
    for n, (s, b) in enumerate(real):
        out[q.kind_of(s)][2].append((n in got, q.size_of(b[3] * H)))
    return out


def regress(X, y, weight):
    b, X = np.zeros(X.shape[1]), X.astype(float)
    for _ in range(60):                                             # logistic regression, Newton's way
        p = 1 / (1 + np.exp(-X @ b))
        b += np.linalg.solve((X * (weight * p * (1 - p))[:, None]).T @ X + .1 * np.eye(len(b)), X.T @ (weight * (y - p)) - .1 * b)
    return b


def fit(root):
    data = [(x["set"], x["learn"], phone, cases(x, phone)) for x in rows(root) for phone in ("yolo26l", "yolo26s")]
    print(len(data) // 2, "pictures")
    for kind in q.KINDS:
        found = {}
        for which, name in ((0, "CHANCE"), (1, "REAL")):
            X, y, g = [], [], []
            for s, learn, phone, c in data:
                if learn and (which or phone == "yolo26l"):         # what the big models see does not depend on the phone
                    for z in c[kind][which]:
                        X.append([1, *z[0]]); y.append(z[2] if which == 0 else z[1]); g.append(s)
            g = np.array(g); weight = np.where(g == "video", 1 / max(1, (g == "video").sum()), 1 / max(1, (g == "photo").sum())); weight *= len(g) / weight.sum()     # both count the same
            found[name] = regress(np.array(X), np.array(y, float), weight)
            print(f'{name} "{kind}": ({", ".join(f"{v:.2f}" for v in found[name])})   from {len(y)}')
        some = lambda s, learn, phone, which: [z for a, l, p, c in data if a == s and l == learn and p == phone for z in c[kind][which]]
        missed = {}
        for size, _ in q.SIZES:                                     # photos and videos count the same, if there are enough of both
            more = [len(m) / sum(q.chance(found["CHANCE"], z[0]) for z in some(s, True, "yolo26l", 0) if z[3] == size) - 1
                    for s in ("photo", "video") if len(m := [z for z in some(s, True, "yolo26l", 2) if z[1] == size]) >= 20]
            missed[size] = round(max(0, float(np.mean(more))) if more else 0, 2)
        print(f'MISSED "{kind}": {missed}')
        for s in ("photo", "video"):
            for learn in (True, False):
                for phone in ("yolo26l", "yolo26s"):
                    marked, Z, F = (some(s, learn, phone, k) for k in (2, 0, 1))
                    if not marked: continue
                    R, line = np.array([q.chance(found["REAL"], z[0]) for z in F]), []
                    for size in ("all", *(x for x, _ in q.SIZES)):
                        M, Y = [z for z in marked if size in ("all", z[1])], [z for z in Z if size in ("all", z[3])]
                        P = np.array([q.chance(found["CHANCE"], z[0]) for z in Y]); h = np.array([z[1] for z in Y]); more = np.array([1 + missed[z[3]] for z in Y])
                        sure = [z[1] for z in Y if min(z[0]) >= 0]
                        if len(M) and len(Y):
                            line.append(f"{size}: really {100 * np.mean([z[0] for z in M]):.0f} % of {len(M)}, hit rate {100 * (P * h).sum() / (P * more).sum():.0f} %"
                                        + (f" (without MISSED {100 * (P * h).sum() / P.sum():.0f}, only what both see clearly {100 * np.mean(sure):.0f})" if size == "all" and sure else ""))
                    print(f"  {s}, {'chosen on   ' if learn else 'only checked'}, {phone}: " + "; ".join(line) + f" || frames on nothing: really {100 * np.mean([not z[1] for z in F]):.1f} % of {len(F)}, hit rate {100 * (1 - R).mean():.1f} %")


if __name__ == "__main__":
    photos(*sys.argv[2:]) if sys.argv[1] == "photos" else fit(Path(sys.argv[2]))
