"""Tries tracker settings (TURNS=2) on the recorded detections of a street test. One line per setting; the score is the mean
of the F1 values of people and vehicles. Usage: tune.py <tracker program> <folder with the videos>"""
import json
import os
import subprocess
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

VEH = {"car", "truck", "bus"}
prog, root = os.path.abspath(sys.argv[1]), Path(sys.argv[2])
videos = sorted(p for p in root.iterdir() if (p / "in.json").exists())
src = {d: json.loads((d / "in.json").read_text())["frames"] for d in videos}
grp = lambda l: "vehicle" if l in VEH else l


def iou(a, b):
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]); h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    return 0 if w <= 0 or h <= 0 else w * h / (a[2] * a[3] + b[2] * b[3] - w * h)


def one(d, cfg, tag):
    w = Path("tune") / tag / d.name
    w.mkdir(parents=True)
    for f in ("in.json", "gray.bin"):
        os.symlink((d / f).resolve(), w / f)
    subprocess.run([prog, str(w)], env={**os.environ, **{k: str(v) for k, v in cfg.items()}}, check=True)
    res, st, life = json.loads((w / "out.json").read_text()), defaultdict(lambda: [0, 0, 0, 0]), defaultdict(int)
    for i, (f, r) in enumerate(zip(src[d], res)):
        for s in r["shown"]: life[s["id"]] += 1
        if "ref" not in f or i < 16: continue
        for x in f["ref"]:
            g = grp(x["label"])
            if g in ("person", "vehicle") and x["conf"] >= .5 and x["rect"][3] >= .03:
                st[g][1] += 1
                st[g][0] += any(grp(s["label"]) == g and iou(s["rect"], x["rect"]) >= .5 for s in r["shown"])
        for s in r["shown"]:
            g = grp(s["label"])
            if g in ("person", "vehicle"):
                st[g][3] += 1
                st[g][2] += not any(grp(x["label"]) == g and iou(s["rect"], x["rect"]) >= .4 for x in f["ref"])
    return st, sum(n < 15 for n in life.values()), len(life)


count = 0
def run(cfg):
    global count
    count += 1
    tag = str(count)
    tot, short, all_ = defaultdict(lambda: [0, 0, 0, 0]), 0, 0
    with ThreadPoolExecutor(4) as ex:
        for st, s, n in ex.map(lambda d: one(d, cfg, tag), videos):
            short += s; all_ += n
            for g, v in st.items():
                for j in range(4): tot[g][j] += v[j]
    f1, txt = [], []
    for g in ("person", "vehicle"):
        a, b, c, e = tot[g]
        r, p = a / max(1, b), 1 - c / max(1, e)
        f1.append(2 * r * p / max(1e-9, r + p)); txt.append(f"{g} found {100 * r:4.1f} wrong {100 * (1 - p):4.1f}")
    print(f"{100 * sum(f1) / 2:5.1f}  {'  '.join(txt)}  short {short}/{all_}  {cfg}", flush=True)
    return sum(f1) / 2


grid = {"keepStill": [2, 4, 8, 12], "sizeCoast": [.5, .8], "keepShown": [1, 3], "slowdown": [.6, .9], "agility": [.4, 2], "posNoise": [.04, .08],
        "sizeNoise": [.04, .1], "showScale": [.95, 1.05]}
best, top = {}, run({})
for turn in range(int(os.environ.get("TURNS", "0"))):                           # one setting after the other, twice
    for k, vals in grid.items():
        for v in vals:
            if best.get(k) == v: continue
            s = run({**best, k: v})
            if s > top + .001: top, keep = s, v; best = {**best, k: keep}
print("BEST", round(100 * top, 1), best)
