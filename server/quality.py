"""The hit rate ("Trefferquote"): how much of what is there does the phone frame, and how many of its frames are wrong?
Counted by the watchdog (watchdog.py) in every live picture it checks, summed up per minute by watch.py. Only numbers, no pictures and no places.

Nobody has marked what is really in a live picture. Counting only what both big models see clearly makes the phone look far too good, so
nothing is taken for certain here. Each frame of the phone counts with the chance that it fits something real, and each thing that only the
big models suspect counts as missed with the chance that it is real, small things included. For what all of them overlook something is added
(MORE). All of this is fitted on videos and photos marked by people and checked on others (tools/watch/quality.py).
"""
import math
from datetime import datetime

import roads_eyes as r
import watchdog as w

LEAST = (8, 20)                 # smaller things (points in the live picture, 540x960) do not count: 20 points are 2 % of its height
SIZES = (("large", 160), ("medium", 60), ("small", 0))      # from this many points in height on
KINDS = ("person", "vehicle")
# Offset and weight of each big model (log odds):
FOUND = {"person": (0.97, 0.51, 0.87), "vehicle": (0.81, 0.24, 0.21)}       # a frame fits something real
REAL = {"person": (2.33, 0.46, 1.5), "vehicle": (2.06, 0.46, 0.83)}        # there is at least something real where the frame is
MISSED = {"person": (0.34, 0.51, 0.71), "vehicle": (0.01, 0.14, 0.65)}      # a thing without a frame is real
# For each thing that counts as missed there, so many are really missed. Applied to sums only (part), one picture says nothing about it.
MORE = {"person": {"large": 2.16, "medium": 2.05, "small": 1.63}, "vehicle": {"large": 1.32, "medium": 1.58, "small": 2.68}}

kind_of = lambda sort: "person" if sort == "person" else "vehicle"
size_of = lambda high: next(s for s, least in SIZES if high >= least)
chance = lambda k, o: 1 / (1 + math.exp(-(k[0] + k[1] * o[0] + k[2] * o[-1])))


def empty() -> dict:
    """[there, framed] by size, and [frames, wrong ones]."""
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


def frames_of(items, judges, W, H):
    """Every frame the phone draws, also those it calls unsure, because that is what somebody sees on it:
    [(sort, box, log odds that something fits it, log odds that something is there at all, second frame for the same thing?)]"""
    out = []
    for i in items:
        sort, box = w.sort_of(i["label"], i["kind"]), tuple(i["box"])
        if sort and box[3] * H >= LEAST[1] and box[2] * W >= LEAST[0]:
            best = lambda ok: [w.odds(max((c for l, c, b in j if w.sort_of(l) == sort and ok(b)), default=0.)) for j in judges]
            out.append((sort, box, best(lambda b: w.overlap(b, box) >= r.FITS), best(lambda b: w.touch(b, box)),
                        any(s == sort and w.overlap(b, box) >= .5 for s, b, *_ in out)))
    return out


def look(items, judges, W, H) -> dict:
    """Counts one picture. A thing with a chance of 0.3 counts as 0.3 things."""
    out, frames, there = empty(), frames_of(items, judges, W, H), things(judges, W, H)
    has = pairs([(s, b) for s, b, _ in there], [f[:2] for f in frames])

    def count(k, part, there, framed):
        v = out[k][part]
        v[0], v[1] = round(v[0] + there, 3), round(v[1] + framed, 3)
    for sort, box, fits, near, double in frames:
        k = kind_of(sort)
        count(k, "frames", 1, 1 - chance(REAL[k], near))
        if not double:
            p = chance(FOUND[k], fits)
            count(k, size_of(box[3] * H), p, p)
    for n, (sort, box, o) in enumerate(there):
        if n not in has:
            k = kind_of(sort)
            count(k, size_of(box[3] * H), chance(MISSED[k], o), 0)
    return out


def add(total: dict, one: dict) -> dict:
    for k in KINDS:
        for part, v in one.get(k, {}).items():
            t = total[k][part]
            t[0], t[1] = round(t[0] + v[0], 3), round(t[1] + v[1], 3)
    return total


def part(rows) -> dict:
    """Sums of several rows, the way the control room draws them. "all" leaves out the small ones: people who mark videos leave out many
    far away, too, so that nobody can say how good the estimate is there. They are shown on their own."""
    total = empty()
    for x in rows:
        add(total, x["sums"])
    for k in KINDS:
        for s, _ in SIZES:
            v = total[k][s]
            v[0] = round(v[1] + (v[0] - v[1]) * MORE[k][s], 3)
    every = {k: [round(sum(total[k][s][i] for s, _ in SIZES[:2]), 2) for i in (0, 1)] for k in KINDS}
    return {"n": sum(x["n"] for x in rows), "all": every, **total}


def light(m) -> str:
    return "dunkel" if m["light"] < .22 else "dämmrig" if m["light"] < .35 else "hell"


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


def report(rows: list[dict]) -> str:
    """The part of the hit rate in the report on mistakes."""
    if not rows:
        return "\n# Trefferquote am iPhone, letzte 7 Tage\n\nNoch nicht gemessen: Der Wächter hat bisher kein Livebild bekommen.\n"
    s, p = summary(rows), lambda v: f"{100 * v[1] / v[0]:.0f} % von {v[0]:.0f}" if v[0] >= 30 else "-"
    line = lambda name, d: f"| {name} | {d['n']} | " + " | ".join(p(v) for k in KINDS for v in (d["all"][k], d[k]["large"], d[k]["medium"], d[k]["small"], d[k]["frames"])) + " |"
    head = " | ".join(f"{k} groß und mittel | groß | mittel | klein | Rahmen falsch" for k in ("Personen", "Fahrzeuge"))      # "alle": without the small ones
    word = {"eco": "ECO", "normal": "Normal"}
    return "\n".join(["", "# Trefferquote am iPhone, letzte 7 Tage", "",
                      "Geschätzt, nicht gezählt (server/quality.py): Jeder Rahmen und jeder Verdacht der großen Modelle zählt mit der Wahrscheinlichkeit, dass er stimmt.", "",
                      f"| Was | Bilder | {head} |", "|---" * 12 + "|", line("Alles", s["all"])]
                     + [line(d["name"], d) for d in s["days"]] + [line("Licht: " + d["name"], d) for d in s["light"]] + [line("Modus: " + word[d["name"]], d) for d in s["mode"]]
                     + [line("App-Version: " + (d["name"] or "unbekannt"), d) for d in s["build"]]) + "\n"
