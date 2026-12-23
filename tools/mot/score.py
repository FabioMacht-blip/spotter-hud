"""Tracker benchmark, step 2: runs the app's tracker on recorded detections and scores what it would show.

data/mot      MOT17 with people drawn in by hand: HOTA (Luiten et al. 2021), IDF1 (Ristani et al. 2016), MOTA (Bernardin 2008)
data/street   street videos with a bigger model as referee, people and vehicles
data/holdout  other street videos of the same kind
Settings are only ever chosen on the TUNE part of mot and on street, both together: settings found on MOT17 alone showed ten
points fewer people on the street. CHECK and holdout are looked at to see whether a gain is real, never to choose.
Usage: score.py <tracker program> data compare                      before, now, and one change each
       score.py <tracker program> data search <number> <minutes>    climbs from a random start, writes best-<number>.json
       score.py <tracker program> data final <folder with best-*.json>
       score.py <tracker program> data beats                        in which order to look at the whole picture and at enlarged parts
       score.py <tracker program> data power                        how sure this object finder really is (Tuning.confPower)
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
mode = sys.argv[3] if len(sys.argv) > 3 else "compare"
TUNE, CHECK = ("02", "04", "05", "09"), ("10", "11", "13")
scenes = lambda name: sorted(p for p in (root / name).iterdir() if (p / "in.json").exists()) if (root / name).exists() else []
part = {"tune": [d for d in scenes("mot") if d.name[:2] in TUNE], "check": [d for d in scenes("mot") if d.name[:2] in CHECK],
        "street": scenes("street"), "holdout": scenes("holdout")}
if mode == "search":                                      # the others are not even read here
    part["check"] = part["holdout"] = []
truth = {d: json.loads((d / "in.json").read_text())["frames"] for v in part.values() for d in v}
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


group = lambda l: "vehicle" if l in ("car", "truck", "bus") else l


def street(d, out):
    """Per kind: found, there, wrong, shown; and short-lived boxes, all boxes. The referee looked at every seventh or eighth picture."""
    st, life = {"person": np.zeros(4), "vehicle": np.zeros(4)}, {}
    for i, (f, r) in enumerate(zip(truth[d], out)):
        for x in r["shown"]:
            life[x["id"]] = life.get(x["id"], 0) + 1
        if "ref" not in f or i < 16:
            continue
        for g, v in st.items():
            ref, mine = [x for x in f["ref"] if group(x["label"]) == g], [x["rect"] for x in r["shown"] if group(x["label"]) == g]
            o = iou([x["rect"] for x in ref], mine)
            sure = [k for k, x in enumerate(ref) if x["conf"] >= .5 and x["rect"][3] >= .03]
            v += (sum(o[k].max() >= .5 for k in sure) if mine else 0, len(sure), sum(o[:, k].max() < .4 for k in range(len(mine))) if ref else len(mine), len(mine))
    return {**st, "short": np.array([sum(n < 15 for n in life.values()), len(life)], float)}


def one(job):
    n, cfg, d = job
    name = f"out-{n}-{os.getpid()}.json"
    subprocess.run([prog, str(d), name], env={**os.environ, **{k: str(v) for k, v in cfg.items()}}, check=True)
    out = json.loads((d / name).read_text())
    (d / name).unlink()
    return score(frames_of(d, out)) if d.parent.name == "mot" else street(d, out)


KEYS = ("HOTA", "IDF1", "MOTA", "found", "wrong", "blink")
SKEYS = ("p.found", "p.wrong", "v.found", "v.wrong", "short")


def runs(cfgs):
    ds = [d for v in part.values() for d in v]
    res = list(pool.map(one, [(n, c, d) for n, c in enumerate(cfgs) for d in ds]))
    return [dict(zip(ds, res[i * len(ds):(i + 1) * len(ds)])) for i in range(len(cfgs))]


def numbers(res, name):
    """All numbers of one part: mean over the scenes for MOT17, everything counted together for the street."""
    ds = part[name]
    if not ds:
        return {}
    if name in ("tune", "check"):
        return {k: float(np.mean([res[d][k] for d in ds])) for k in KEYS}
    t = {k: sum(res[d][k] for d in ds) for k in ("person", "vehicle", "short")}
    v = {}
    for k in ("person", "vehicle"):
        a, b, c, e = t[k]
        rec, pre = a / max(1, b), 1 - c / max(1, e)
        v |= {k[0] + ".found": 100 * rec, k[0] + ".wrong": 100 * (1 - pre), k[0] + ".f1": 200 * rec * pre / max(1e-9, rec + pre)}
    return {**v, "short": 100 * t["short"][0] / max(1, t["short"][1])}


def line(name, res):
    print(f"{name:30s}" + " |".join(" ".join(f"{numbers(res, p)[k]:7.1f}" for k in (KEYS if p in ("tune", "check") else SKEYS)) for p in part if part[p]), flush=True)


def head():
    print(f"{'':30s}" + " |".join(f"{ {'tune': 'MOT17, chosen on', 'check': 'MOT17, only checked', 'street': 'street, chosen on', 'holdout': 'street, only checked'}[p]:>{8 * len(KEYS if p in ('tune', 'check') else SKEYS) - 1}s}" for p in part if part[p]))
    print(f"{'':30s}" + " |".join(" ".join(f"{k:>7s}" for k in (KEYS if p in ("tune", "check") else SKEYS)) for p in part if part[p]), flush=True)


pool = ProcessPoolExecutor(os.cpu_count())
OLD = {"scaled": 0, "colours": 0, "firstConf": 0, "confNoise": 0, "keepShown": 2, "keepStill": 3, "sizeCoast": .5, "slowdown": .8, "agility": .4, "posNoise": .06,
       "sizeNoise": .1, "minHits": 4, "showScale": 1, "personStart": .22, "steadyShow": .28, "steadyHits": 10, "steadyRatio": .4, "keepLost": 2, "sameLook": .8}
NOW = {"scaled": 0, "colours": .3, "firstConf": .6, "confNoise": 2, "keepShown": 1, "keepStill": 2, "sizeCoast": .3, "slowdown": .9, "agility": .4, "posNoise": .06,
       "sizeNoise": .05, "minHits": 3, "showScale": .85, "personStart": .22, "steadyShow": .28, "steadyHits": 6, "steadyRatio": .3, "keepLost": 1, "sameLook": .9, "confPower": 1}
OLD["confPower"] = 1
GRID = {"confPower": [1, 1.05, 1.1, 1.15, 1.2, 1.3], "scaled": [0, 1], "agility": [.05, .1, .2, .4, .8, 1.6], "posNoise": [.03, .045, .06, .08, .11, .15], "sizeNoise": [.05, .1, .16, .22],
        "colours": [0, .1, .2, .3, .5], "firstConf": [0, .4, .5, .6], "confNoise": [0, .5, 1, 1.5, 2, 3], "keepLost": [1, 1.5, 2, 3], "sameLook": [.7, .75, .8, .85, .9],
        "keepShown": [1, 2, 3, 4], "keepStill": [2, 3, 5, 8], "slowdown": [.6, .8, .9, 1], "sizeCoast": [.3, .5, .8], "minHits": [3, 4, 5, 6],
        "showScale": [.85, .9, .95, 1, 1.05, 1.1], "personStart": [.22, .26, .3], "steadyShow": [.24, .28, .32, .36], "steadyHits": [6, 10, 16], "steadyRatio": [.3, .4, .5, .6]}


def points(res):
    """One number to compare object finders with each other; uses only the parts for choosing."""
    t, s = numbers(res, "tune"), numbers(res, "street")
    return (t["HOTA"] + .5 * t["IDF1"] - .3 * t["wrong"]) / 1.5 + s["p.f1"] + s["v.f1"] - .15 * s["short"]


if mode == "compare":
    head()
    tests = [("before", OLD), ("app now", {}), ("without noticing cuts", {"cut": 0}), ("cut .8 .5", {"cutLook": .8}), ("cut .8 .3", {"cutLook": .8, "cutOverlap": .3}), ("cut .7 .3", {"cutLook": .7, "cutOverlap": .3})] + [(f"{k} {v}", {k: v}) for k, v in (("showScale", .95), ("showScale", .8), ("minHits", 5), ("steadyRatio", .4), ("keepShown", 2), ("keepLost", 2), ("confNoise", 0))]
    for (name, _), res in zip(tests, runs([c for _, c in tests])):
        line(name, res)
    sys.exit()

if mode == "power":
    # One number per object finder, chosen by the points: they use only the parts for choosing and can be compared between finders.
    head()
    tests = [1, 1.1, 1.2, 1.3, 1.45, 1.6, 1.8]
    for p, res in zip(tests, runs([{"confPower": p} for p in tests])):
        line(f"power {p:<5} {points(res):7.2f} points", res)
    sys.exit()

if mode == "beats":
    # f whole picture, l c r enlarged part, - a look at something else (weapons, faces), which the app needs every fourth picture.
    head()
    # Round 1: a zoom that wanders (flf-frf-) is not better than one that stays in the centre (fcf-), but the whole picture in
    # every frame is much better than both, except for far people in the street videos only checked. So round 2 asks how often the
    # zoom is worth its frame. Decided before the results: of the orders with a "-" the one with the most points, both finders
    # together, if neither MOT17 nor the street gets more than a point worse where it is only checked.
    # Result (run 51168837494): "fff-" has the most points (450.9, before 441.1), but loses 6 of 100 people of the checked street
    # videos with YOLO26l; the first one that keeps the rule is fcf-fff-flf-fff-fcf-fff-frf-fff- (444.0), so the app looks this way.
    tests = ["fcf-", "fff-", "fcf-fff-", "fcf-fff-fff-fff-", "flf-fff-frf-fff-", "fcf-fff-flf-fff-fcf-fff-frf-fff-", "flf-fff-fcf-fff-frf-fff-",
             "fcfc", "fffc", "fffffffc", "ffflfffr", "ffflfffcfffr", "ffff"]
    for b, res in zip(tests, runs([{"beat": b} for b in tests])):
        line(f"{b[:21]:21s} {points(res):7.2f}", res)
    sys.exit()

if mode == "final":
    head()
base = runs([OLD])[0]
# Wrong boxes are what annoys on the screen, so they cost extra.
value = lambda v: (v["HOTA"] + .5 * v["IDF1"] - .3 * v["wrong"]) / 1.5
S0 = numbers(base, "street")


def goal(res):
    """Points better than before. The gain on MOT17 has to show in most scenes; on the street neither people nor vehicles may get worse."""
    g = [value(res[d]) - value(base[d]) for d in part["tune"]]
    s = numbers(res, "street")
    f = [s[k] - S0[k] for k in ("p.f1", "v.f1")]
    return float(np.mean(g) - .3 * np.std(g) + sum(f) + 2 * sum(min(0, x) for x in f) + .15 * (S0["short"] - s["short"]))


if mode == "search":
    number, until = int(sys.argv[4]), time.time() + 60 * float(sys.argv[5])
    rnd = random.Random(number)
    best = dict(OLD if number % 3 == 0 else NOW)
    for k in rnd.sample(sorted(GRID), 5):
        best[k] = rnd.choice(GRID[k])
    top, n = goal(runs([best])[0]), 0
    while time.time() < until:
        tries = []
        for _ in range(4):
            c = dict(best)
            for k in rnd.sample(sorted(GRID), rnd.choice((1, 1, 2, 3))):
                c[k] = rnd.choice(GRID[k])
            tries.append(c)
        for c, res in zip(tries, runs(tries)):
            n += 1
            if goal(res) > top + .02:
                top, best = goal(res), c
                print(f"{n:4d}  {top:6.2f}  {best}", flush=True)
    Path(f"best-{number}.json").write_text(json.dumps({"goal": top, "tries": n, "set": best}))
else:
    found = sorted((json.loads(p.read_text()) for p in Path(sys.argv[4]).rglob("best-*.json")), key=lambda x: -x["goal"])
    good = found[:max(3, len(found) // 2)]
    middle = {k: min(GRID[k], key=lambda v: abs(v - statistics.median(x["set"][k] for x in good))) for k in sorted(GRID)}
    line("before", base)
    res = runs([middle] + [x["set"] for x in found])
    line(f"middle: {points(res[0]):.2f} points", res[0])
    for x, v in zip(found, res[1:]):
        line(f"search {x['goal']:.2f}: {points(v):.2f} points", v)
    line(f"app now: {points(now := runs([{}])[0]):.2f} points", now)
    print("MIDDLE", json.dumps(middle))
    for x in found:
        print(json.dumps(x))
    keys = [k for k in middle if middle[k] != OLD[k]]     # what each part of the result is worth: left out one at a time
    for k, v in zip(keys, runs([{**middle, k: OLD[k]} for k in keys])):
        line(f"without {k} {middle[k]}  {goal(v):.2f}", v)
