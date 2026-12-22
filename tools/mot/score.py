"""Tracker benchmark with human ground truth, step 2: runs the app's tracker and scores what it would show.

HOTA (Luiten et al. 2021), IDF1 (Ristani et al. 2016) and MOTA (Bernardin 2008), written from the papers' formulas.
Settings are only ever chosen on the TUNE sequences. CHECK is looked at to see whether a gain is real, never to choose.
Usage: score.py <tracker program> <folder with the sequences> ablation
       score.py <tracker program> <folder> search <number> <minutes>    (climbs from a random start, writes best-<number>.json)
       score.py <tracker program> <folder> final <folder with best-*.json>
       score.py <tracker program> <folder> compare    (a few hand-made sets, with how often a box flickers)
"""
import json
import os
import random
import statistics
import subprocess
import sys
import time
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
    there, blink = {}, 0                                  # box gone for less than about a second and back: flicker
    for step, (g, t, o) in enumerate(F):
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
                    blink += 1 < step - there.get(g[x], step) <= 10
                    there[g[x]] = step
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
            "switch": 1000 * sw / max(1, N), "blink": 1000 * blink / max(1, N)}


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
KEYS = ("HOTA", "DetA", "AssA", "IDF1", "MOTA", "found", "wrong", "switch", "blink")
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
elif mode == "compare":
    M = {"agility": .2, "colours": .3, "confNoise": 3, "direction": 0, "firstConf": .4, "keepLost": 1, "keepShown": 1, "keepStill": 2, "minHits": 3, "posNoise": .08,
         "recover": 0, "reupdate": 0, "sameLook": .9, "scaled": 1, "showScale": 1.1, "sizeCoast": .8, "sizeNoise": .05, "slowdown": 1, "steadyHits": 10,
         "steadyRatio": .6, "steadyShow": .24, "wholeInTile": 0, "optimal": 0}
    tests = [("before", OLD), ("middle, no direction", M)] + [
        (f"shown {a}, still {b}, lost {c}", {**M, "keepShown": a, "keepStill": b, "keepLost": c})
        for a, b, c in ((1, 3, 2), (2, 2, 1), (2, 3, 1), (2, 3, 2), (3, 3, 2), (3, 5, 2), (4, 5, 2))] + [
        ("shown 2, still 3, 4 finds", {**M, "keepShown": 2, "keepStill": 3, "minHits": 4}), ("shown 2, still 3, not scaled", {**M, "keepShown": 2, "keepStill": 3, "scaled": 0, "posNoise": .06}),
        ("shown 2, still 3, slowdown .9", {**M, "keepShown": 2, "keepStill": 3, "slowdown": .9}), ("shown 2, still 3, agility .4", {**M, "keepShown": 2, "keepStill": 3, "agility": .4}),
        ("shown 2, still 3, showScale 1", {**M, "keepShown": 2, "keepStill": 3, "showScale": 1}), ("shown 2, still 3, all at once", {**M, "keepShown": 2, "keepStill": 3, "firstConf": 0}),
        ("shown 2, still 3, confNoise 1.5", {**M, "keepShown": 2, "keepStill": 3, "confNoise": 1.5})]
    for (name, _), r in zip(tests, runs([c for _, c in tests])):
        line(name, r)
else:
    grid = {"wholeInTile": [0, 1], "scaled": [0, 1], "agility": [.05, .1, .2, .4, .8, 1.6], "posNoise": [.03, .045, .06, .08, .11, .15], "sizeNoise": [.05, .1, .16, .22],
            "reupdate": [0, 2, 3, 5], "recover": [0, 1], "direction": [0, .1, .2, .3], "colours": [0, .1, .2, .3, .5], "firstConf": [0, .4, .5, .6],
            "confNoise": [0, .5, 1, 1.5, 2, 3], "keepLost": [1, 2, 3, 5], "sameLook": [.7, .75, .8, .85, .9], "keepShown": [1, 2, 3, 4],
            "keepStill": [2, 3, 5, 8], "slowdown": [.6, .8, .9, 1], "sizeCoast": [.3, .5, .8], "minHits": [3, 4, 5, 6], "showScale": [.8, .9, 1, 1.1],
            "personStart": [.22, .26, .3, .35], "steadyShow": [.24, .28, .32, .36, .4], "steadyHits": [6, 10, 16], "steadyRatio": [.3, .4, .5, .6]}
    # Wrong boxes are what annoys on the screen, so they cost extra. The gain has to show in most of the scenes, not in one.
    base = run(OLD)
    value = lambda v: v["HOTA"] + .5 * v["IDF1"] - .3 * v["wrong"]

    def goal(res):
        g = [value(v) - value(base[d]) for d, v in res.items() if d.name[:2] in TUNE]
        return float(np.mean(g) - .3 * np.std(g))

    if mode == "search":
        number, until = int(sys.argv[4]), time.time() + 60 * float(sys.argv[5])
        rnd = random.Random(number)
        best = {**OLD, "scaled": 1, "confNoise": 1, "reupdate": 3, "wholeInTile": number % 2}
        best.pop("optimal")
        for k in rnd.sample(sorted(grid), 5):
            best[k] = rnd.choice(grid[k])
        seqs_all = seqs
        seqs = [d for d in seqs if d.name[:2] in TUNE]    # the others are not even computed here
        top, n = goal(run(best)), 0
        while time.time() < until:
            tries = []
            for _ in range(4):
                c = dict(best)
                for k in rnd.sample(sorted(grid), rnd.choice((1, 1, 2, 3))):
                    c[k] = rnd.choice(grid[k])
                tries.append(c)
            for c, r in zip(tries, runs(tries)):
                n += 1
                if goal(r) > top + .02:
                    top, best = goal(r), c
                    print(f"{n:4d}  {top:6.2f}  {best}", flush=True)
        Path(f"best-{number}.json").write_text(json.dumps({"goal": top, "set": best}))
    else:
        found = sorted((json.loads(p.read_text()) for p in Path(sys.argv[4]).rglob("best-*.json")), key=lambda x: -x["goal"])
        keys = sorted(grid)
        default = lambda k: OLD.get(k)
        good = found[:max(3, len(found) // 2)]
        middle = {k: min(grid[k], key=lambda v: abs(v - statistics.median(x["set"][k] for x in good if k in x["set"])))
                  for k in keys if sum(k in x["set"] for x in good) > len(good) / 2}
        line("before", base)
        res = runs([middle] + [x["set"] for x in found])
        line("middle of the best", res[0])
        for x, r in zip(found, res[1:]):
            line(f"search {x['goal']:.2f}", r)
        print("MIDDLE", json.dumps(middle), f"{goal(res[0]):.2f}")
        for x in found:
            print(json.dumps(x))
        for d in seqs:
            print(d.name, "before", {k: round(v, 1) for k, v in base[d].items()}, "after", {k: round(v, 1) for k, v in res[0][d].items()})
        # What each part of the result is worth: left out one at a time.
        parts = [k for k in middle if k in OLD and middle[k] != OLD[k]]
        for k, r in zip(parts, runs([{**middle, k: OLD[k]} for k in parts])):
            line(f"without {k}", r)
