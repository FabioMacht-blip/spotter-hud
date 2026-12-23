"""A film on a screen jumps from one scene to the next: how long do boxes of the old scene stay on things that are no longer there?
Joins two recorded videos at a time (whole picture, or both on a screen above a dark desk; every second time with a mixed picture in
between, as a camera catches it) and counts, in the second after the cut, the shown boxes that fit to nothing in the new scene.
Usage: cuts.py <tracker program> <folder with recorded videos>"""
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

prog, W, H, BEFORE, AFTER = os.path.abspath(sys.argv[1]), 108, 192, 30, 15
videos = [d for d in sorted(Path(sys.argv[2]).glob("*/*/")) if (d / "in.json").exists()]
load = lambda d: (json.loads((d / "in.json").read_text())["frames"], np.fromfile(d / "gray.bin", np.uint8).reshape(-1, H, W).astype(np.float32))
data = {d.name: load(d) for d in videos}
rng = np.random.default_rng(11)


def place(r, s):
    return [s[0] + r[0] * s[2], s[1] + r[1] * s[3], r[2] * s[2], r[3] * s[3]]


def overlap(a, b):
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]); h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    return 0 if w <= 0 or h <= 0 else w * h / (a[2] * a[3] + b[2] * b[3] - w * h)


def scene(n):
    a, b = rng.choice(list(data), 2, replace=False)
    ka, kb = (int(rng.integers(0, len(data[x][0]) - BEFORE - AFTER)) for x in (a, b))
    screen = n % 4 >= 2
    s = (float(rng.uniform(0, .1)), float(rng.uniform(.08, .3)), float(rng.uniform(.8, .9)), float(rng.uniform(.35, .5))) if screen else (0, 0, 1, 1)
    frames, grey, mixed = [], [], rng.uniform(.2, .8) if n % 2 else None
    for i in range(BEFORE + AFTER):
        name, k = (a, ka + i) if i < BEFORE else (b, kb + i - BEFORE)
        f, g = data[name][0][k], data[name][1][k]
        if i == BEFORE and mixed is not None:
            g = mixed * data[a][1][ka + i] + (1 - mixed) * g
        if screen:
            y0, x0, h, w = round(s[1] * H), round(s[0] * W), round(s[3] * H), round(s[2] * W)
            c = np.full((H, W), 24, np.float32); c[::9] += 9; c[:, ::13] += 7; c += rng.normal(0, 2, (H, W))
            c[y0:y0 + h, x0:x0 + w] = g[np.linspace(0, H - 1, h).astype(int)][:, np.linspace(0, W - 1, w).astype(int)]
            g = c
        # On a mixed picture the finder sees next to nothing for sure: take the new scene's finds with little confidence.
        dets = [{**d, "rect": place(d["rect"], s), "conf": d["conf"] * (.5 if i == BEFORE and mixed is not None else 1)} for d in f["views"]["f"]]
        frames.append({"t": i / 15, "full": True, "dets": dets})
        grey.append(np.clip(g, 0, 255).astype(np.uint8))
    d = Path("cuts") / str(n); d.mkdir(parents=True, exist_ok=True)
    (d / "in.json").write_text(json.dumps({"frames": frames})); np.stack(grey).tofile(d / "gray.bin")
    return d, screen


jobs = [scene(n) for n in range(160)]


def run(job, name, env):
    d, _ = job
    out = f"out-{name}.json"
    subprocess.run([prog, str(d), out], env={**os.environ, **env}, check=True)
    r, f = json.loads((d / out).read_text()), json.loads((d / "in.json").read_text())["frames"]
    old, new, found, there, seen = 0, 0, 0, 0, any(x["cut"] for x in r[BEFORE:BEFORE + 2])
    for i in range(BEFORE, BEFORE + AFTER):
        for x in r[i]["shown"]:
            ghost = not any(y["conf"] >= .1 and overlap(x["rect"], y["rect"]) >= .3 for y in f[i]["dets"])
            old += ghost; new += not ghost
        if i >= BEFORE + 6:
            sure = [y for y in f[i]["dets"] if y["conf"] >= .7 and y["label"] in ("person", "car")]
            there += len(sure); found += sum(any(overlap(x["rect"], y["rect"]) >= .5 for x in r[i]["shown"]) for y in sure)
    usual = [sum(not any(y["conf"] >= .1 and overlap(x["rect"], y["rect"]) >= .3 for y in f[i]["dets"]) for x in r[i]["shown"]) for i in range(BEFORE - AFTER, BEFORE)]
    calm = sum(bool(x["cut"]) for x in r[4:BEFORE])
    # A number of the old scene that goes on in the new one: somebody else would inherit its alarms.
    same = {x["id"] for x in r[BEFORE - 1]["shown"]} & {x["id"] for x in r[-1]["shown"]}
    return old, new, found, there, seen, calm, len(same), sum(usual)


with ThreadPoolExecutor(os.cpu_count()) as pool:
    for kind in (False, True):
        for name, env in (("without", {"cut": "0"}), ("cuts noticed", {}), ("look .8", {"cutLook": ".8"}), ("look .8 fit .3", {"cutLook": ".8", "cutOverlap": ".3"}), ("look .7 fit .3", {"cutLook": ".7", "cutOverlap": ".3"})):
            part = [j for j in jobs if j[1] == kind]
            v = np.array(list(pool.map(lambda j: run(j, name.replace(" ", "-"), env), part)), float).sum(0)
            print(f"{'on a screen' if kind else 'whole picture'}, {name:14}: boxes on nothing in the second after a cut {v[0] / len(part):5.1f} per cut, before it {v[7] / len(part):.1f}"
                  f" ({100 * v[0] / max(1, v[0] + v[1]):4.1f} % of all shown), sure things found again {100 * v[2] / max(1, v[3]):4.1f} %, numbers kept by mistake {v[6] / len(part):.2f} per cut,"
                  f" cuts seen {100 * v[4] / len(part):3.0f} %, by mistake {v[5]:.0f} in {len(part) * (BEFORE - 4)} pictures", flush=True)
