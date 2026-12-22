"""Tracker benchmark with human ground truth, step 2: runs the app's tracker and scores what it would show.

HOTA (Luiten et al. 2021), IDF1 (Ristani et al. 2016) and MOTA (Bernardin 2008), written from the papers' formulas.
Settings are only ever chosen on the TUNE sequences. CHECK is looked at to see whether a gain is real, never to choose.
Usage: score.py <tracker program> <folder with the sequences> [ablation|search]
"""
import json
import os
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from scipy.optimize import linear_sum_assignment as lsa

prog, root = os.path.abspath(sys.argv[1]), Path(sys.argv[2])
mode = sys.argv[3] if len(sys.argv) > 3 else "ablation"
TUNE, CHECK = ("02", "04", "05", "09"), ("10", "11", "13")
seqs = sorted(p for p in root.iterdir() if (p / "in.json").exists())
truth = {d: json.loads((d / "in.json").read_text())["frames"] for d in seqs}
ALPHA = np.arange(.05, .96, .05)


def iou(a, b):
    a, b = np.asarray(a, float).reshape(-1, 4), np.asarray(b, float).reshape(-1, 4)
    w = np.minimum(a[:, None, 0] + a[:, None, 2], b[None, :, 0] + b[None, :, 2]) - np.maximum(a[:, None, 0], b[None, :, 0])
    h = np.minimum(a[:, None, 1] + a[:, None, 3], b[None, :, 1] + b[None, :, 3]) - np.maximum(a[:, None, 1], b[None, :, 1])
    i = np.clip(w, 0, None) * np.clip(h, 0, None)
    return i / np.maximum(a[:, None, 2] * a[:, None, 3] + b[None, :, 2] * b[None, :, 3] - i, 1e-12)


def frames_of(d, out):
    """Per picture: numbers of the real people, numbers of the shown boxes, overlap of all pairs."""
    res = []
    for i, (f, r) in enumerate(zip(truth[d], out)):
        if i < 8:
            continue                                      # nothing can be shown in the first moments
        s = [x for x in r["shown"] if x["label"] == "person"]
        g = f["gt"]
        o = iou([x["rect"] for x in g], [x["rect"] for x in s])
        keep = np.ones(len(s), bool)
        if len(g) and len(s):                             # boxes on people who do not count are neither right nor wrong
            a, b = lsa(-np.where(o >= .5, o + [[.001 * x["count"]] for x in g], 0))
            for x, y in zip(a, b):
                if o[x, y] >= .5 and not g[x]["count"]:
                    keep[y] = False
        rows = [k for k, x in enumerate(g) if x["count"]]
        res.append(([g[k]["id"] for k in rows], [x["id"] for x, k in zip(s, keep) if k], o[rows][:, keep]))
    return res


def score(frames):
    gi = {v: k for k, v in enumerate(sorted({x for f in frames for x in f[0]}))}
    ti = {v: k for k, v in enumerate(sorted({x for f in frames for x in f[1]}))}
    G, T = len(gi), max(1, len(ti))
    pot, gc, tc, same = np.zeros((G, T)), np.zeros(G), np.zeros(T), np.zeros((G, T))
    F = [([gi[x] for x in a], [ti[x] for x in b], o) for a, b, o in frames]
    for g, t, o in F:
        gc[g] += 1; tc[t] += 1
        if g and t:
            d = o.sum(0)[None] + o.sum(1)[:, None] - o
            pot[np.ix_(g, t)] += np.where(d > 1e-9, o / np.maximum(d, 1e-9), 0)
            same[np.ix_(g, t)] += o >= .5
    align = pot / np.maximum(gc[:, None] + tc[None] - pot, 1e-9)
    hit = np.zeros((len(ALPHA), G, T))
    tp, fp, fn, sw, last = 0, 0, 0, 0, {}
    for g, t, o in F:
        if g and t:
            a, b = lsa(-align[np.ix_(g, t)] * o)
            for x, y in zip(a, b):
                hit[:, g[x], t[y]] += o[x, y] >= ALPHA - 1e-9
            prev = np.array([[last.get(x) == y for y in t] for x in g])
            q = np.where(o >= .5, o + 10 * prev, 0)
            a, b = lsa(-q)
            n = 0
            for x, y in zip(a, b):
                if o[x, y] >= .5:
                    n += 1
                    sw += last.get(g[x], t[y]) != t[y]
                    last[g[x]] = t[y]
        else:
            n = 0
        tp += n; fp += len(t) - n; fn += len(g) - n
    TP = hit.sum((1, 2)); N, M = gc.sum(), tc.sum()
    ass = (hit * hit / np.maximum(gc[None, :, None] + tc[None, None] - hit, 1)).sum((1, 2)) / np.maximum(TP, 1)
    det = TP / np.maximum(N + M - TP, 1)
    c = np.zeros((G + T, G + T))                          # IDF1: one shown number per person, as good as possible
    c[:G, :T] = gc[:, None] + tc[None] - 2 * same
    c[:G, T:] = np.where(np.eye(G, dtype=bool), gc[:, None], 1e9); c[G:, :T] = np.where(np.eye(T, dtype=bool), tc[None], 1e9)
    a, b = lsa(c)
    idtp = (N + M - c[a, b].sum()) / 2
    return {"HOTA": 100 * np.sqrt(det * ass).mean(), "DetA": 100 * det.mean(), "AssA": 100 * ass.mean(), "IDF1": 100 * 2 * idtp / max(1, N + M),
            "MOTA": 100 * (1 - (fp + fn + sw) / max(1, N)), "found": 100 * tp / max(1, N), "wrong": 100 * fp / max(1, tp + fp),
            "switch": 1000 * sw / max(1, N)}


def one(job):
    n, cfg, d = job
    name = f"out-{n}-{os.getpid()}.json"
    subprocess.run([prog, str(d), name], env={**os.environ, **{k: str(v) for k, v in cfg.items()}}, check=True)
    out = json.loads((d / name).read_text())
    (d / name).unlink()
    return score(frames_of(d, out))


def runs(cfgs):
    res = list(pool.map(one, [(n, c, d) for n, c in enumerate(cfgs) for d in seqs]))
    return [dict(zip(seqs, res[i * len(seqs):(i + 1) * len(seqs)])) for i in range(len(cfgs))]


run = lambda cfg: runs([cfg])[0]
pool = ProcessPoolExecutor(os.cpu_count())
KEYS = ("HOTA", "DetA", "AssA", "IDF1", "MOTA", "found", "wrong", "switch")
mean = lambda res, part, k: float(np.mean([v[k] for d, v in res.items() if d.name[:2] in part]))
def line(name, res):
    t = "  |  ".join(" ".join(f"{mean(res, p, k):6.1f}" for k in KEYS) for p in (TUNE, CHECK))
    print(f"{name:34s} {t}", flush=True)


OLD = {"wholeInTile": 0, "scaled": 0, "reupdate": 0, "recover": 0, "direction": 0, "colours": 0, "firstConf": 0, "optimal": 0, "confNoise": 0}
print(f"{'':34s} TUNE {TUNE}{'':28s}  |  CHECK {CHECK}", flush=True)
print(f"{'':34s} " + "  |  ".join([" ".join(f"{k:>6s}" for k in KEYS)] * 2), flush=True)
if mode == "ablation":
    tests = (("+ whole box in tile", {"wholeInTile": 1}), ("+ noise by box size", {"scaled": 1}), ("+ re-update after gap", {"reupdate": 3}),
                    ("+ last place seen", {"recover": 1}), ("+ direction 0.2", {"direction": .2}), ("+ colours 0.3", {"colours": .3}),
                    ("+ sure finds first 0.5", {"firstConf": .5}), ("+ best assignment", {"optimal": 1}), ("+ unsure moves less", {"confNoise": 1}))
    names = ["before"] + [n for n, _ in tests] + ["all defaults of the app"]
    for name, r in zip(names, runs([OLD] + [{**OLD, **c} for _, c in tests] + [{}])):
        line(name, r)
else:
    grid = {"wholeInTile": [0, 1], "scaled": [0, 1], "agility": [.1, .2, .4, .8, 1.6], "posNoise": [.03, .045, .06, .08, .11], "sizeNoise": [.05, .1, .16],
            "reupdate": [0, 2, 3, 5], "recover": [0, 1], "direction": [0, .1, .2, .3], "colours": [0, .15, .3, .5], "firstConf": [0, .4, .5, .6],
            "optimal": [0, 1], "confNoise": [0, .7, 1.4], "keepLost": [1, 2, 3, 5], "sameLook": [.7, .75, .8, .85, .9], "keepShown": [1, 2, 3, 4],
            "keepStill": [2, 3, 5, 8], "slowdown": [.6, .8, .9, 1], "sizeCoast": [.3, .5, .8], "minHits": [3, 4, 5], "showScale": [.8, .9, 1, 1.1],
            "personStart": [.22, .26, .3], "steadyShow": [.24, .28, .32, .36], "steadyHits": [6, 10, 16], "steadyRatio": [.3, .4, .5]}
    # HOTA alone would accept wrong boxes for more finds; wrong boxes are what annoys on the screen.
    goal = lambda r: mean(r, TUNE, "HOTA") + .5 * mean(r, TUNE, "IDF1") - .2 * mean(r, TUNE, "wrong")
    best = {}
    res = run(best); top = goal(res); line("start", res)
    for turn in range(int(os.environ.get("TURNS", "2"))):
        changed = False
        for k, vals in grid.items():
            tries = [(goal(r), v, r) for v, r in zip(vals, runs([{**best, k: v} for v in vals]))]
            g, v, r = max(tries, key=lambda x: x[0])
            if g > top + .05:                             # smaller gains are noise
                top, best, changed = g, {**best, k: v}, True
                line(f"{k} = {v}", r)
        if not changed:
            break
    print("BEST", best)
