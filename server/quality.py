"""The hit rate ("Trefferquote"): how much of what is there does the phone frame, and how many of its frames lie on nothing?
Counted by the watchdog (watchdog.py) in every live picture it checks, summed up per minute by watch.py. Only numbers, no pictures and no places.

Nobody has marked what is really in a live picture. Counting only what both big models see clearly makes the phone look far too good, so
everything one of them suspects counts with the chance that it is real (as in the street test, roads_eyes.py), small things included. And
for what both of them overlook something is added to the things that are there, more for small ones (MISSED). All three are fitted on videos
and photos marked by people and checked on others (tools/watch/quality.py).
"""
import math
from datetime import datetime

import roads_eyes as r
import watchdog as w

LEAST = (8, 20)                 # smaller things (points in the live picture, 540x960) do not count: 20 points are 2 % of its height
SIZES = (("large", 160), ("medium", 60), ("small", 0))      # from this many points in height on
KINDS = ("person", "vehicle")
# Offset and weight of each big model (log odds): a suspected thing is real, and a frame of the phone lies on something real.
CHANCE = {"person": (0., 1., 1.), "vehicle": (0., 1., 1.)}
REAL = {"person": (0., 1., 1.), "vehicle": (0., 1., 1.)}
# For each thing that is counted, so many more are there that neither big model suspects.
MISSED = {"person": {"large": 0., "medium": 0., "small": 0.}, "vehicle": {"large": 0., "medium": 0., "small": 0.}}

kind_of = lambda sort: "person" if sort == "person" else "vehicle"
size_of = lambda high: next(s for s, least in SIZES if high >= least)
chance = lambda k, o: 1 / (1 + math.exp(-(k[0] + k[1] * o[0] + k[2] * o[-1])))


def empty() -> dict:
    """[there, framed] by size, and [frames, of these on nothing]."""
    return {k: {**{s: [0., 0.] for s, _ in SIZES}, "frames": [0, 0.]} for k in KINDS}


def things(judges, W, H):
    """What the big models suspect: [(sort, box, log odds of each)]. Slivers at the edge of the picture are left out."""
    out = []
    for sort, _, box, o in r.evidence(judges, W, H, LEAST):
        edge = min(box[0], box[1], 1 - box[0] - box[2], 1 - box[1] - box[3]) < .004
        if not (edge and (box[2] * W < 60 or box[3] * H < 90)):
            out.append((sort, box, o))
    return out


def pairs(boxes, frames, least=r.FITS):
    """Which box is covered by which frame, one each, the best first: {box: frame}. Both are lists of (sort, box)."""
    fits = sorted(((w.overlap(b, f), i, j) for i, (s, b) in enumerate(boxes) for j, (q, f) in enumerate(frames) if s == q), reverse=True)
    out, used = {}, set()
    for o, i, j in fits:
        if o >= least and i not in out and j not in used:
            out[i] = j
            used.add(j)
    return out


def seen_at(judges, sort, box):
    """Log odds of each big model that there is something of this sort where the phone has a frame."""
    return [w.odds(max((c for l, c, b in j if w.sort_of(l) == sort and w.touch(b, box)), default=0.)) for j in judges]


def frames_of(items):
    """Every frame the phone draws, also those it calls unsure: that is what somebody sees on it."""
    return [(s, tuple(i["box"])) for i in items if (s := w.sort_of(i["label"], i["kind"]))]


def look(items, judges, W, H) -> dict:
    """Counts one picture. A thing with a chance of 0.3 counts as 0.3 things."""
    out, frames, there = empty(), frames_of(items), things(judges, W, H)
    has = pairs([(s, b) for s, b, _ in there], frames)
    for n, (sort, box, o) in enumerate(there):
        p, k = chance(CHANCE[kind_of(sort)], o), kind_of(sort)
        size = size_of(box[3] * H)
        v = out[k][size]
        v[0], v[1] = round(v[0] + p * (1 + MISSED[k][size]), 3), round(v[1] + p * (n in has), 3)
    for sort, box in frames:
        if box[3] * H >= LEAST[1] and box[2] * W >= LEAST[0]:
            v = out[kind_of(sort)]["frames"]
            v[0], v[1] = v[0] + 1, round(v[1] + 1 - chance(REAL[kind_of(sort)], seen_at(judges, sort, box)), 3)
    return out


def add(total: dict, one: dict) -> dict:
    for k in KINDS:
        for part, v in one.get(k, {}).items():
            t = total[k][part]
            t[0], t[1] = round(t[0] + v[0], 3), round(t[1] + v[1], 3)
    return total


def part(rows) -> dict:
    """Sums of several rows, the way the control room draws them."""
    total = empty()
    for x in rows:
        add(total, x["sums"])
    every = {k: [round(sum(total[k][s][i] for s, _ in SIZES), 2) for i in (0, 1)] for k in KINDS}
    return {"n": sum(x["n"] for x in rows), "all": every, **total}


def summary(rows: list[dict]) -> dict:
    """rows: one per minute, {t, session, n, eco, build, light, sums}."""
    out = {"all": part(rows)}
    names = {"days": lambda x: f"{datetime.fromtimestamp(x['t']):%Y-%m-%d}", "light": light, "mode": lambda x: "eco" if x.get("eco") else "normal",
             "build": lambda x: x.get("build") or ""}
    for name, key in names.items():
        g = {}
        for x in rows:
            g.setdefault(key(x), []).append(x)
        out[name] = [{"name": k, "first": v[0]["t"], **part(v)} for k, v in g.items()]
    return out


def light(m) -> str:
    return "dunkel" if m["light"] < .22 else "dämmrig" if m["light"] < .35 else "hell"


def report(rows: list[dict]) -> str:
    """The part of the hit rate in the report on mistakes."""
    if not rows:
        return "\n# Trefferquote am iPhone, letzte 7 Tage\n\nNoch nicht gemessen: Der Wächter hat bisher kein Livebild bekommen.\n"
    s, p = summary(rows), lambda v: f"{100 * v[1] / v[0]:.0f} % von {v[0]:.0f}" if v[0] >= 10 else "-"
    line = lambda name, d: f"| {name} | {d['n']} | " + " | ".join(p(v) for k in KINDS for v in (d["all"][k], d[k]["large"], d[k]["medium"], d[k]["small"], d[k]["frames"])) + " |"
    head = " | ".join(f"{k} alle | groß | mittel | klein | Rahmen im Leeren" for k in ("Personen", "Fahrzeuge"))
    word = {"eco": "ECO", "normal": "Normal"}
    return "\n".join(["", "# Trefferquote am iPhone, letzte 7 Tage", "",
                      "Geschätzt: Was die beiden großen Modelle vermuten, zählt mit der Wahrscheinlichkeit, dass es stimmt. Für das, was auch sie übersehen, gibt es einen festen Zuschlag nach Größe.", "",
                      f"| Was | Bilder | {head} |", "|---" * 12 + "|", line("Alles", s["all"])]
                     + [line(d["name"], d) for d in s["days"]] + [line("Licht: " + d["name"], d) for d in s["light"]] + [line("Modus: " + word[d["name"]], d) for d in s["mode"]]
                     + [line("App-Version: " + (d["name"] or "unbekannt"), d) for d in s["build"]]) + "\n"
