"""The review place ("Prüfplatz"): short recordings that a person can wind back, correct and finish. What people mark here is the only
truth in this project that no model had a say in, so the real figures come from here.

What is kept, and only after somebody has switched it on in the control room (off by default, phone and street test separately):
- phone: the masked live picture, never all of it. The last seconds are held in memory; a piece is written to the disk around an alarm
  or a noted mistake, when somebody presses the button, and now and then at a random moment.
- street test: a masked clip or a few pictures now and then.
Nothing leaves this PC. Recordings nobody has worked on are deleted after a few days; finished ones stay until somebody deletes them.

Two piles that never mix, so that the figures stay honest:
- "test":  chosen at random, whatever is in them. Only these make the figures. Nothing may ever be learned from them.
- "learn": chosen because something went wrong. They show mistakes and are material for the training, but as figures they would look too bad.
For the street test the camera decides which pile, because the same street in both would give the test away.

A finished recording is not used at once. First somebody looks over it a second time (page "Prüfplatz", "Zu kontrollieren"): `doubts` lists the
places that do not fit what the models saw, and whoever looks over it releases it or gives it back with a note. Only what was released gets
`material`: the pictures and frames the night training may use (tools/nightly/own.py) - "learn" to learn from, "test" to measure new models.

Two things only a person can say about a finished recording, both off unless somebody says so:
- "full": everything to be seen has a frame, also what the system overlooked. Without it only the frames that are there were judged. Then
  nobody knows what was overlooked: it says how many frames were right, but not how much was found, and the training sees nothing but the
  judged places, because an empty place in the rest would teach it "nobody is there".
- "film": a film, series or advert somebody owns, filmed from a screen. It is not free to use, so nothing is ever learned from it. Videos
  under a free licence are fine, also filmed from a screen.

One recording is four files: <id>.cuts (where the scene changes, scenes.py), <id>.json (line 1: what it is, line 2: the frames with what the system showed), <id>.bin (the pictures
one after the other) and <id>.marks.json (what people say is there).
"""
import base64
import json
import logging
import math
import random
import re
import secrets
import statistics
import threading
import time
import zlib
from collections import Counter, deque
from datetime import datetime

import config
import scenes
import watch
from watchdog import inside, overlap

log = logging.getLogger("spotter")
FOLDER = config.DATA / "review"
BEFORE, AFTER, LONGEST = 10., 10., 40.      # seconds around something that was noted
PIECE, PAUSE = 20., (60., 240.)             # a random piece, and the seconds until the next one
CALM = 60.                                  # after a piece about a mistake, so long none for the next mistake (alarms always get one)
ROAD_GAP = 20 * 60                          # from one clip of the same source and pile to the next
OPEN = {"phone": 30, "road": 12}            # so many wait in each pile, then the oldest makes room
DAYS = {"phone": 3, "road": 7}              # recordings that nobody has worked on
FULL = 6e9                                  # bytes of everything together
ID = re.compile(r"\d{8}-\d{6}-(phone|london|finland)-[0-9a-f]{4}")
LABELS = ("person", "car", "truck", "bus", "motorcycle", "bicycle", "train", "weapon", "other")
VEHICLES = ("car", "truck", "bus", "motorcycle", "bicycle", "train")
GROUPS = ("person", "vehicle", "weapon", "other")

# The rule for the figures. Change RULE with it, then everything is counted again.
RULE = 2
SOON = 1.0          # framed within a second after it came into view: recognised. Later: too late, with the seconds.
SHORT = 1.0         # in view for a shorter time and never framed: does not count, nobody could have reacted to it
FIT, FIT_SMALL, SMALL = .5, .3, .08         # how much a frame has to cover the thing; less for what is smaller than SMALL of the picture
FLASH = .4          # a frame has to stay that long: a shorter one neither recognises a thing nor is it a wrong one
GONE = 1.6          # the same number after a longer gap is another thing: it may have been out of sight
SIZES = (("large", 1 / 6), ("medium", 1 / 16), ("small", 0.))


def group(label: str, kind: str = "") -> str:
    if kind == "arm" or label == "weapon":
        return "weapon"
    return "person" if label == "person" or kind == "person" else "vehicle" if label in VEHICLES or kind == "vehicle" else "other"


# ---- frames between two moments --------------------------------------------------------------------------
def box_at(o: dict, k: int):
    """Where a marked thing is in picture k: set by hand in some, straight in between."""
    if not o["from"] <= k <= o["to"]:
        return None
    keys = o["keys"]
    if str(k) in keys:
        return keys[str(k)]
    before, after = max((int(i) for i in keys if int(i) < k), default=None), min((int(i) for i in keys if int(i) > k), default=None)
    if before is None or after is None:
        return keys[str(after if before is None else before)]
    p = (k - before) / (after - before)
    return [a + (b - a) * p for a, b in zip(keys[str(before)], keys[str(after)])]


def thin(boxes: dict, tol: float = .07) -> dict:
    """Leaves out the pictures whose frame lies on the way between its neighbours anyway, so that there is little to correct by hand."""
    ks = sorted(boxes)
    keep, todo = {ks[0], ks[-1]}, [(0, len(ks) - 1)]
    while todo:
        a, b = todo.pop()
        worst, at = tol, None
        for i in range(a + 1, b):
            p, box = (ks[i] - ks[a]) / (ks[b] - ks[a]), boxes[ks[i]]
            off = [abs(box[n] - (boxes[ks[a]][n] * (1 - p) + boxes[ks[b]][n] * p)) / max(box[2 + n % 2], .01) for n in range(4)]
            if max(off) > worst:
                worst, at = max(off), i
        if at is not None:
            keep.add(ks[at])
            todo += [(a, at), (at, b)]
    return {str(k): [round(v, 4) for v in boxes[k]] for k in sorted(keep)}


# ---- suggestions ----------------------------------------------------------------------------------------
def suggest(head: dict, frames: list[dict]) -> list[dict]:
    """What is probably there, from what the system showed and what the big models saw. "ask" marks what a person has to decide."""
    still, chains = head["still"], []         # chain: {group, by, id, boxes {picture: box}, labels, ask}
    s = lambda k: frames[k]["s"]
    ids = {}
    for k, f in enumerate(frames):
        for i in f["shown"]:
            if i["kind"] == "arm":
                continue
            c = ids.get((k if still else 0, i["id"]))
            if c is None or c["group"] != group(i["label"], i["kind"]) or s(k) - s(max(c["boxes"])) > GONE:
                c = ids[(k if still else 0, i["id"])] = {"group": group(i["label"], i["kind"]), "by": "system", "boxes": {}, "labels": [], "ask": False}
                chains.append(c)
            c["boxes"][k] = i["box"]
            c["labels"].append(i["label"])

    def follow(k, things):
        """Boxes without a number (big models, possible weapons): the next one in nearly the same place is the same thing."""
        for g, label, box, ask in things:
            best, at = None, 0
            for c in loose:
                last = max(c["boxes"])
                if c["group"] == g and last < k and s(k) - s(last) < GONE and not still:
                    o, b = overlap(box, c["boxes"][last]), c["boxes"][last]
                    near = math.hypot(box[0] + box[2] / 2 - b[0] - b[2] / 2, box[1] + box[3] / 2 - b[1] - b[3] / 2) < .5 * max(box[2], box[3], b[2], b[3])
                    if (o >= .3 or near and s(k) - s(last) > .5) and o + .01 > at:
                        best, at = c, o + .01
            if best is None:
                best = {"group": g, "by": "big", "boxes": {}, "labels": [], "ask": True}
                loose.append(best)
                chains.append(best)
            best["boxes"][k] = box
            best["labels"].append(label)
            best["ask"] = best["ask"] and ask

    loose, looks = [], [k for k, f in enumerate(frames) if f.get("big") is not None]
    for k, f in enumerate(frames):
        seen = [i["box"] for i in f["shown"] if i["kind"] in ("person", "vehicle")]
        big = [(group(l), l, b, c < .7) for l, c, b in f.get("big") or [] if not any(overlap(b, x) >= .3 or inside(b, x) > .7 for x in seen)]
        lost = [(group(m["label"]), m["label"], m["box"], not m["sure"]) for m in f.get("missed") or []]
        arms = [("weapon", "weapon", i["box"], True) for i in f["shown"] if i["kind"] == "arm"]
        follow(k, big + lost + arms)
    chains = [c for c in chains if still or c["by"] == "system" or c["group"] == "weapon" or len(c["labels"]) > 1 or not c["ask"]]

    # First overlooked, a moment later framed (or the other way round) is one thing, not two.
    chains.sort(key=lambda c: min(c["boxes"]))
    whole = []
    for c in chains:
        k = min(c["boxes"])
        for o in whole:
            last = max(o["boxes"])
            if not still and o["group"] == c["group"] and last < k and s(k) - s(last) < GONE and overlap(o["boxes"][last], c["boxes"][k]) >= .25:
                o["boxes"].update(c["boxes"])
                o["labels"] += c["labels"]
                o["ask"], o["by"] = o["ask"] and c["ask"], "system" if "system" in (o["by"], c["by"]) else "big"
                break
        else:
            whole.append(c)

    out = []
    for n, c in enumerate(whole):
        if c["by"] == "system" and c["group"] in ("person", "vehicle"):         # nobody else ever saw anything there: ask
            there = [any(overlap(b, near) >= .3 or inside(near, b) > .7 for l, q, b in frames[k]["big"]) for k in looks for near in [c["boxes"].get(k)] if near]
            c["ask"] = len(there) >= 2 and not any(there) or any(
                m["kind"] == "false" and m.get("box") and min(c["boxes"]) <= m["at"] <= max(c["boxes"]) + 2 and any(overlap(m["box"], b) >= .4 for b in c["boxes"].values()) for m in head["notes"])
        label = Counter(c["labels"]).most_common(1)[0][0]
        out.append({"id": f"s{n}", "label": label if label in LABELS else "other", "from": min(c["boxes"]), "to": max(c["boxes"]), "keys": thin(c["boxes"]), "by": c["by"],
                    **({"name": label[:24]} if label not in LABELS else {}), **({"ask": True} if c["ask"] else {})})
    return out


# ---- the rule --------------------------------------------------------------------------------------------
def score(head: dict, frames: list[dict], marks: dict) -> dict:
    """Compares what the system showed with what a person says is there. Suggestions nobody has decided on are left out on both sides."""
    still, s = head["still"], [f["s"] for f in frames]
    ks = list(range(len(frames)))           # everything is compared, but of single pictures only the finished ones are counted
    ready = set(marks["checked"]) & set(ks) if still else set(ks)
    real = [o for o in marks["objects"] if not o.get("ask") and not o.get("skip")]
    skip = [o for o in marks["objects"] if o.get("skip") or o.get("ask")]
    hits, named, wrong, tracks = {o["id"]: [] for o in real}, {o["id"]: [] for o in real}, {}, {}
    every = []
    for k in ks:
        shown, there = frames[k]["shown"], [(o, b) for o in real for b in [box_at(o, k)] if b]
        fits = sorted(((overlap(b, i["box"]) + (.05 if i["label"] == o["label"] else 0), o["id"], n) for o, b in there for n, i in enumerate(shown)
                       if group(i["label"], i["kind"]) == group(o["label"]) and overlap(b, i["box"]) >= (FIT if b[3] >= SMALL else FIT_SMALL)), key=lambda x: -x[0])
        used, found = set(), set()
        for _, oid, n in fits:
            if oid not in found and n not in used:
                found.add(oid)
                used.add(n)
                hits[oid].append(k)
                named[oid].append(shown[n]["label"])
        away = [b for o in skip for b in [box_at(o, k)] if b]
        for n, i in enumerate(shown):
            key = (k if still else 0, i["kind"], i["label"] if i["id"] is None else i["id"])
            t = tracks.get(key)
            if t is None or s[k] - s[t["at"][-1]] > GONE:
                t = tracks[key] = {"id": i["id"], "label": i["label"], "kind": i["kind"], "at": [], "wrong": [], "double": 0, "away": 0}
                every.append(t)
            t["at"].append(k)
            if n in used:
                continue
            if any(overlap(i["box"], b) >= .3 or inside(i["box"], b) > .6 for b in away):
                t["away"] += 1
                continue
            g = group(i["label"], i["kind"])
            again = any(group(o["label"]) == g and o["id"] in found and overlap(b, i["box"]) >= FIT_SMALL for o, b in there)
            t["wrong"].append(k)
            t["double"] += again
            wrong.setdefault(str(k), []).append(n)

    out = {}
    for o in real:
        ok = [k for k in ks if o["from"] <= k <= o["to"]]
        if not ok:
            continue
        at, high = hits[o["id"]], statistics.median(b[3] for b in o["keys"].values())
        stays = [k for k in at if still or all(j in at for j in ok if k < j and s[j] - s[k] <= FLASH + 1e-6)]
        first = s[stays[0]] - s[ok[0]] if stays else None
        late = [] if still else [k for k in ok if s[k] - s[ok[0]] >= SOON]
        state = "missed" if first is None else "hit" if still or first <= SOON + 1e-6 else "late"
        if state == "missed" and not still and s[ok[-1]] - s[ok[0]] < SHORT:
            state = "short"
        most = Counter(named[o["id"]]).most_common(1)
        out[o["id"]] = {"state": state, "after": None if first is None else round(first, 2), "hits": at, "group": group(o["label"]), "size": next(n for n, h in SIZES if high >= h),
                        "cover": [len(set(at) & set(late or ok)), len(late or ok)], "called": most[0][0] if most else "",
                        "misnamed": bool(most and group(o["label"]) == "vehicle" and most[0][0] != o["label"])}
    bad = []
    for t in every:
        long = s[t["wrong"][-1]] - s[t["wrong"][0]] if t["wrong"] else 0
        if t["wrong"] and len(t["wrong"]) * 2 >= len(t["at"]) and (still or long >= FLASH):
            bad.append({"id": t["id"], "label": t["label"], "group": group(t["label"], t["kind"]), "from": t["wrong"][0], "to": t["wrong"][-1], "seconds": round(long, 1),
                        "double": t["double"] * 2 > len(t["wrong"])})

    sums = {g: {"n": 0, "hit": 0, "late": 0, "missed": 0, "short": 0, "misnamed": 0, "false": 0, "double": 0, "frames": 0, "cover": [0, 0], "delays": [], "size": {n: [0, 0] for n, _ in SIZES}} for g in GROUPS}
    for oid, r in out.items():
        if next(o for o in real if o["id"] == oid)["from"] not in ready and still:
            continue
        g = sums[r["group"]]
        g[r["state"]] += 1
        if r["state"] == "short":
            continue
        g["n"] += 1
        g["misnamed"] += r["misnamed"]
        g["cover"] = [a + b for a, b in zip(g["cover"], r["cover"])]
        g["size"][r["size"]] = [g["size"][r["size"]][0] + (r["state"] == "hit"), g["size"][r["size"]][1] + 1]
        if r["state"] == "late":
            g["delays"].append(r["after"])
    for b in bad:
        if b["from"] in ready:
            sums[b["group"]]["double" if b["double"] else "false"] += 1
    for t in every:             # how many frames the system had at all, so that one can tell how many of them were right
        if t["at"][0] in ready and t["away"] * 2 <= len(t["at"]) and (still or s[t["at"][-1]] - s[t["at"][0]] >= FLASH):
            sums[group(t["label"], t["kind"])]["frames"] += 1
    return {"rule": RULE, "objects": out, "bad": bad, "wrong": wrong, "sums": sums, "pictures": len(ready), "seconds": 0 if still or not s else round(s[-1] - s[0], 1)}


def verdicts(head: dict, frames: list[dict], marks: dict) -> dict:
    """Was the watchdog right with what it noted? {number of the mistake: "right" / "wrong"}"""
    out, real = {}, [o for o in marks["objects"] if not o.get("ask") and not o.get("skip")]
    for m in head["notes"]:
        if not m.get("mid") or not m.get("box") or head["still"] and m["at"] not in marks["checked"]:
            continue
        here = [o for o in real for b in [box_at(o, m["at"])] if b and overlap(b, m["box"]) >= .3]
        if m["kind"] == "missed":
            out[m["mid"]] = "right" if any(group(o["label"]) == group(m["label"]) for o in here) else "wrong"
        elif m["kind"] == "false":
            out[m["mid"]] = "wrong" if any(group(o["label"]) == group(m["label"]) for o in here) else "right"
        elif m["kind"] == "mixup" and here:
            out[m["mid"]] = "right" if any(o["label"] == m["label"] for o in here) else "wrong"
    return out


def likely(hit: int, n: int) -> list[int] | None:
    """Between which two shares (percent) the true one lies in 19 of 20 cases, by Wilson."""
    if not n:
        return None
    z, p = 1.96, hit / n
    mid, half, all_ = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)), 1 + z * z / n
    return [round(100 * max(0., (mid - half) / all_)), round(100 * min(1., (mid + half) / all_))]


def part(done: list[dict], whole: list[dict] | None = None) -> dict:
    """The figures of several finished recordings together. whole: those of them in which a person has marked everything there is; only they
    say how much was found or overlooked. How many frames were right is told by all of them."""
    whole = done if whole is None else whole
    out = {"recordings": len(done), "whole": len(whole), "pictures": sum(d["pictures"] for d in done), "seconds": round(sum(d["seconds"] for d in whole))}
    for g in GROUPS:
        v = {k: sum(d["sums"][g][k] for d in done) for k in ("misnamed", "false", "double", "frames")} | {k: sum(d["sums"][g][k] for d in whole) for k in ("n", "hit", "late", "missed", "short")}
        delays = [x for d in whole for x in d["sums"][g]["delays"]]
        v.update(cover=[sum(d["sums"][g]["cover"][i] for d in whole) for i in (0, 1)], delay=round(statistics.median(delays), 1) if delays else None, likely=likely(v["hit"], v["n"]),
                 size={n: [sum(d["sums"][g]["size"][n][i] for d in whole) for i in (0, 1)] for n, _ in SIZES})
        out[g] = v
    faults = lambda ds: sum(d["sums"][g][k] for d in ds for g in GROUPS for k in ("late", "missed", "misnamed", "false", "double"))
    films = [d for d in whole if d["seconds"]]
    seconds = sum(d["seconds"] for d in films)
    out["faults"] = faults(whole)
    out["per15"] = round(faults(films) * 900 / seconds) if seconds else None        # "how many mistakes would I see in 15 minutes?"
    return out


# ---- the second look -----------------------------------------------------------------------------------
CHECK = 3                   # change it together with doubts() or material(), then finished recordings are gone through again
SAME = .8                   # so much alike the place has to stay (-1 to 1) before somebody is asked why the frame ends there
STEP, MOST = 1., 20         # out of a clip one picture a second is used, and not more than so many
LOOKS = ("film", "weapon", "left", "gone", "name", "double", "cut", "maybe", "drift", "jump", "alone")          # the most important first


def doubts(head: dict, frames: list[dict], marks: dict, cuts: dict | None = None, picture=None) -> list[dict]:
    """Places a second person should look at, because the marks do not fit what the system or the big models saw. None of them has to be wrong.
    cuts: where the scene changes (scenes.py). picture: gives the JPEG of a picture; with it a frame that ends although nothing changes is found."""
    cuts, full = cuts or {}, bool(marks.get("full"))
    still, s, n, out = head["still"], [f["s"] for f in frames], len(frames), []
    real, away = [o for o in marks["objects"] if not o.get("skip")], [o for o in marks["objects"] if o.get("skip")]
    at = {o["id"]: {k: b for k in range(o["from"], o["to"] + 1) for b in [box_at(o, k)] if b} for o in real}
    was = lambda label: "Waffe" if label == "weapon" else watch.name(label)

    def tell(kind, k, text, box=None, o=None, label=""):
        out.append({"key": f"{kind}-{o['id'] if o else ''}-{k}", "kind": kind, "at": k, "text": text, "box": box and [round(v, 4) for v in box], **({"id": o["id"]} if o else {"label": label if label in LABELS else "other"})})
    finds = [[(group(l), l, b, q, True) for l, q, b in f.get("big") or []] + [(group(m["label"]), m["label"], m["box"], .8 if m["sure"] else .4, True) for m in f.get("missed") or []]
             + [(group(i["label"], i["kind"]), i["label"], i["box"], i.get("conf") or .5, False) for i in f["shown"]] for f in frames]

    # Somebody saw something, and nothing is marked there. The big model does not look at every picture of the phone: up to two of its looks may lie between.
    chains, looks = [], [k for k, f in enumerate(frames) if f.get("big") is not None]
    joins = lambda a, b, big: s[b] - s[a] < GONE or big and s[b] - s[a] < 6 and sum(a < k < b for k in looks) < 2
    for k in range(n):
        here, off = [(group(o["label"]), at[o["id"]][k]) for o in real if k in at[o["id"]]], [b for o in away for b in [box_at(o, k)] if b]
        for g, label, b, q, big in finds[k]:
            if g == "other" or big and q < (.6 if still else .3) or any(g == x and (overlap(b, y) >= .3 or inside(b, y) > .7) for x, y in here) or any(overlap(b, y) >= .3 or inside(b, y) > .6 for y in off):
                continue
            c = next((c for c in chains if c["g"] == g and (c["ks"][-1] == k if still else joins(c["ks"][-1], k, big)) and overlap(b, c["box"]) >= .25), None)
            if c is None:
                c = {"g": g, "ks": [], "boxes": [], "labels": [], "big": set(), "weak": set(), "q": 0}
                chains.append(c)
            c["ks"].append(k)
            c["boxes"].append(b)
            c["labels"].append(label)
            c["box"], c["q"] = b, max(c["q"], q) if not big else c["q"]
            if big:
                c["big" if q >= .6 else "weak"].add(k)
    for c in chains:
        m, long = len(c["ks"]) // 2, s[c["ks"][-1]] - s[c["ks"][0]]
        label = Counter(c["labels"]).most_common(1)[0][0]
        if c["g"] == "weapon":
            tell("weapon", c["ks"][m], "Das System hat eine mögliche Waffe gemeldet, eingetragen ist keine", c["boxes"][m], label="weapon")
        elif len(c["big"]) >= (1 if still else 2):
            tell("left", c["ks"][m], f"Das große Modell sieht hier etwas ({was(label)}), eingetragen ist nichts", c["boxes"][m], label=label)
        elif full and len(c["big"] | c["weak"]) >= 3 and long >= 1.5:
            tell("maybe", c["ks"][m], f"Das große Modell war nicht sicher, sieht hier aber immer wieder etwas ({was(label)})", c["boxes"][m], label=label)
        elif not still and c["q"] >= .7 and long >= 2:
            tell("left", c["ks"][m], f"Das System hatte hier {long:.0f} s lang einen Rahmen ({was(label)}), eingetragen ist nichts", c["boxes"][m], label=label)

    for o in real:
        g, mine, near, off, told, called = group(o["label"]), at[o["id"]], 0, [], False, []
        for k, b in mine.items():
            fits = [(overlap(b, x), label, q, big) for y, label, x, q, big in finds[k] if y == g]
            best = max((f[0] for f in fits), default=0)
            near += best >= .1
            if best >= (FIT if b[3] >= SMALL else FIT_SMALL):
                off = []
            elif best >= .1:
                off.append(k)
            if len(off) >= (1 if still else 3) and not told:            # once is enough
                told = True
                tell("drift", off[len(off) // 2], f"{was(o['label'])}: Der Rahmen sitzt hier vielleicht nicht genau", mine[off[len(off) // 2]], o)
            called += [label for f, label, q, big in fits if big and f >= .5 and q >= .6]
        if g in ("person", "vehicle") and not near:
            k = list(mine)[len(mine) // 2]
            tell("alone", k, f"{was(o['label'])}: Kein Modell hat das gesehen, nur ein Mensch. Bitte bestätigen", mine[k], o)
        if g == "vehicle" and len(called) >= (1 if still else 2):
            most, times = Counter(called).most_common(1)[0]
            if most != o["label"] and times * 2 > len(called):
                tell("name", next(k for k in mine if any(label == most and big and overlap(mine[k], x) >= .5 for _, label, x, q, big in finds[k])), f"Eingetragen ist {was(o['label'])}, das große Modell sagt {was(most)}", None, o)
        ks = list(mine)
        for a, b in zip(ks, ks[1:]) if not still else ():
            p, q = mine[a], mine[b]
            edge = any(x[0] < .01 or x[1] < .01 or x[0] + x[2] > .99 or x[1] + x[3] > .99 for x in (p, q))
            if s[b] - s[a] <= .6 and not edge and (math.hypot(p[0] + p[2] / 2 - q[0] - q[2] / 2, p[1] + p[3] / 2 - q[1] - q[3] / 2) > max(p[2], p[3]) or not .4 < p[2] * p[3] / (q[2] * q[3]) < 2.5):
                tell("jump", b, f"{was(o['label'])}: Der Rahmen springt hier", q, o)
                break
        # A film cut in the middle: whoever was in the frame is hardly there any more, and nobody else saw anything there either.
        for k in ks[1:] if not still and o["by"] == "hand" else ():
            if scenes.cut(cuts, k, mine[k - 1]) and not any(y == g and overlap(mine[j], x) >= .2 for j in ks if k <= j < k + 4 for y, _, x, _, _ in finds[j]):
                tell("cut", k, f"{was(o['label'])}: Hier wechselt das Bild, der Rahmen läuft aber weiter", mine[k], o)
                break
        # The frame ends or begins, and yet the picture there stays the same.
        for end, way in ((ks[-1], 1), (ks[0], -1)) if picture and full and not still and g != "other" else ():
            b = mine[end]
            later = [next((k for k in range(end, n if way > 0 else -1, way) if abs(s[k] - s[end]) >= t - .05), None) for t in (.4, .8)]
            if None in later or min(b[0], b[1]) < .015 or max(b[0] + b[2], b[1] + b[3]) > .985 or any(scenes.cut(cuts, k if way > 0 else k + 1, b) for k in range(end + way, later[1] + way, way)):
                continue
            like, there = min((scenes.again(picture(end), b, picture(k)) for k in later), key=lambda x: x[0])
            if like >= SAME and not any(group(x["label"]) == g and later[1] in at[x["id"]] and overlap(at[x["id"]][later[1]], there) >= .3 for x in real) and not any(
                    overlap(b2, there) >= .3 or inside(there, b2) > .6 for x in away for b2 in [box_at(x, later[1])] if b2):
                tell("gone", later[1], f"{was(o['label'])}: Der Rahmen {'hört vorher auf' if way > 0 else 'beginnt erst später'}, das Bild sieht hier aber noch gleich aus", there, o)
    if not still and not marks.get("film"):
        turns = [int(k) for k, v in cuts.items() if len(v) >= scenes.COLS * scenes.ROWS / 4]
        turns = [k for i, k in enumerate(turns) if not i or s[k] - s[turns[i - 1]] > .5]
        if len(turns) >= 3:
            tell("film", turns[0], f"Das Bild wechselt {len(turns)}-mal schlagartig. Ist das ein geschützter Film (Kino, Serie, YouTube, Werbung)?")
    for i, a in enumerate(real):
        for b in real[i + 1:]:
            both = [k for k in at[a["id"]] if k in at[b["id"]]] if group(a["label"]) == group(b["label"]) else []
            same = [k for k in both if overlap(at[a["id"]][k], at[b["id"]][k]) >= .7]
            if same and len(same) * 2 >= len(both):
                tell("double", same[0], f"{was(a['label'])}: Hier liegen zwei Rahmen übereinander", at[a["id"]][same[0]], a)
    return sorted(out, key=lambda d: (LOOKS.index(d["kind"]), d["at"]))[:30]


def wider(b: list[float], by: float) -> list[float]:
    """The box with so much more around it, inside the picture."""
    x, y = max(0., b[0] - by * b[2]), max(0., b[1] - by * b[3])
    return [round(v, 4) for v in (x, y, min(1., b[0] + (1 + by) * b[2]) - x, min(1., b[1] + (1 + by) * b[3]) - y)]


def material(head: dict, frames: list[dict], marks: dict) -> list[dict]:
    """The pictures of a released recording for the night training: {k, at, len, size, items [[name, x, y, w, h]], hide [box], alarms [box], weapon}.
    Where only the frames were judged ("full" is missing), "keep" lists the judged places, and everything else is covered.
    hide: what must be painted over, because the picture would teach something wrong there: things that do not count or are too small to
    be told, and in street pictures all people, of whom only blocks of pixels are left. alarms: possible weapons that were none."""
    wrong, hits = marks["score"]["wrong"], {i: set(o["hits"]) for i, o in marks["score"]["objects"].items()}
    phone, rows, full = head["src"] == "phone", [], bool(marks.get("full"))
    if marks.get("film") and head["use"] == "learn" or not full and head["use"] == "test":
        return []               # films are never learned from, and nobody can measure with samples in which something may be missing
    for k, f in enumerate(frames):
        high, items, hide, weapon, faults = (f.get("size") or head["size"])[1], [], [], False, len(wrong.get(str(k), []))
        for o in marks["objects"]:
            b, g = box_at(o, k), group(o["label"])
            if not b:
                continue
            x, y = max(0., b[0]), max(0., b[1])
            cut = [x, y, min(1., b[0] + b[2]) - x, min(1., b[1] + b[3]) - y]
            if min(cut[2:]) <= 0:
                continue
            if g == "weapon":           # also one nobody is sure of: then no alarm in this picture is a warning example. Nothing is painted over, it may lie on a person
                weapon = True
            elif o.get("skip") or g == "person" and not phone or g in ("person", "vehicle") and (cut[2] * cut[3] < .25 * b[2] * b[3] or cut[3] * high < 8):
                hide.append(cut)
            elif g in ("person", "vehicle"):
                items.append([o["label"], *cut])
                faults += k not in hits.get(o["id"], ())
        if not phone:
            hide += [i["box"] for i in f["shown"] if i["kind"] == "person"]
        gone = [i for i in items if any(inside(i[1:], h) > .6 for h in hide)]          # hardly anything of it would be left
        arms = [i["box"] for i in f["shown"] if i["kind"] == "arm" and not any(overlap(i["box"], h) >= .3 or inside(i["box"], h) > .6 for h in hide)]
        row = {"k": k, "at": f["at"], "len": f["len"], "size": f.get("size") or head["size"], "items": [[i[0], *(round(v, 4) for v in i[1:])] for i in items if i not in gone],
               "hide": [[round(v, 4) for v in h] for h in hide + [i[1:] for i in gone]], "alarms": [] if weapon else arms, "weapon": weapon, "faults": faults}
        if not full:
            none = [f["shown"][n]["box"] for n in wrong.get(str(k), []) if f["shown"][n]["kind"] in ("person", "vehicle")]
            row["keep"] = [wider(i[1:], .12) for i in row["items"]] + [wider(b, .05) for b in none]
            if not row["keep"] and not row["alarms"]:
                continue
        rows.append(row)
    if head["still"]:
        return rows
    chosen = []             # neighbours look the same: a second apart. To learn from, those with a mistake come first; to measure, as they come.
    for r in sorted(rows, key=lambda r: (-min(r["faults"], 3) if head["use"] == "learn" else 0, r["k"])):
        if len(chosen) < MOST and all(abs(frames[r["k"]]["s"] - frames[x["k"]]["s"]) >= STEP - .01 for x in chosen):
            chosen.append(r)
    return sorted(chosen, key=lambda r: r["k"])


# ---- keeping -------------------------------------------------------------------------------------------
USED = config.DATA / "review_used.json"         # written by the night training: what it has learned from, and how the new model did on the samples


class Review:
    def __init__(self, hub, db):
        self.hub, self.db = hub, db
        self.phone, self.roads = db.setting("review_phone", "0") == "1", db.setting("review_roads", "0") == "1"
        self.lock = threading.RLock()
        self.tapes: dict[str, dict] = {}        # the last seconds of each phone, in memory only
        self.heads: dict[str, dict] = {}
        self.where: dict[str, str] = {}         # "m12" (mistake) or "a3" (alarm) -> recording
        self.last_road: dict[tuple, float] = {}
        for f in FOLDER.glob("*.json") if FOLDER.is_dir() else []:
            if f.name.endswith(".marks.json"):
                continue
            try:
                with open(f, encoding="utf-8") as file:
                    self.enter(json.loads(file.readline()))
            except (OSError, ValueError, KeyError):
                log.warning("review: %s cannot be read", f.name)

    # state -------------------------------------------------------------------------------------
    def enter(self, head: dict):
        """Puts a recording into the list, together with what people have done with it."""
        m = self.marks(head["id"])
        if m and (m["score"].get("rule") != RULE or m["done"] and m.get("check") != CHECK):
            _, frames = self.load(head["id"])
            m["score"] = score(head, frames, m)
            self.look_over(head, frames, m)
            self.write(head["id"], m)
        head.update(done=m["done"] if m else 0, checked=len(m["checked"]) if m else 0, begun=bool(m), score=m["score"] if m else None, ok=m.get("ok", 0) if m else 0,
                    full=bool(m and m.get("full")), film=bool(m and m.get("film")), back=m.get("back", "") if m else "", doubts=len(m.get("doubts", [])) if m else 0, used=len(m.get("material", [])) if m else 0)
        self.heads[head["id"]] = head
        for n in head["notes"]:
            for key in ("mid", "aid"):
                if n.get(key):
                    self.where[f"{key[0]}{n[key]}"] = head["id"]

    def scene(self, head: dict, frames: list[dict]) -> dict:
        """Where the scene changes; worked out once, when the recording is kept (or first opened, for older ones). Street cameras do not move or cut."""
        if head["src"] != "phone" or head["still"]:
            return {}
        f = FOLDER / f"{head['id']}.cuts"
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        try:
            raw = (FOLDER / f"{head['id']}.bin").read_bytes()
            found = scenes.cuts([raw[x["at"]:x["at"] + x["len"]] for x in frames])
        except (OSError, ValueError):               # pictures that cannot be read: nothing is known
            found = {}
        f.write_text(json.dumps(found), encoding="utf-8")
        return found

    def look_over(self, head: dict, frames: list[dict], m: dict):
        """Adds to the marks what the second look needs, and after the release what the training needs."""
        def picture(k):
            with open(FOLDER / f"{head['id']}.bin", "rb") as f:
                f.seek(frames[k]["at"])
                return f.read(frames[k]["len"])
        found = []
        if m["done"]:
            try:
                found = doubts(head, frames, m, self.scene(head, frames), picture if scenes.Image else None)
            except OSError:                         # a picture that cannot be read
                found = doubts(head, frames, m)
        m.update(check=CHECK, doubts=found, ok=m.get("ok", 0) if m["done"] else 0)
        m.pop("material", None)
        if m["ok"]:
            m["material"] = material(head, frames, m)

    @property
    def size(self) -> int:
        return sum(h["bytes"] for h in list(self.heads.values()))

    def info(self) -> dict:
        now = time.time()
        return {"phone": self.phone, "roads": self.roads, "size": self.size, "full": self.size >= FULL, "days": DAYS, "around": [BEFORE, AFTER], "piece": PIECE,
                "live": sum(now - t["frames"][-1]["t"] < 3 for t in list(self.tapes.values()) if t["frames"]), "n": len(self.heads), "open": sum(not h["done"] for h in list(self.heads.values())),
                "check": sum(h["done"] and not h["ok"] for h in list(self.heads.values()))}

    def overview(self) -> list[dict]:
        keep = ("id", "t", "seconds", "pictures", "src", "still", "place", "why", "use", "done", "checked", "begun", "bytes", "ok", "back", "doubts", "used", "full", "film")
        return [{**{k: h[k] for k in keep}, "notes": [n["label"] if n["kind"] == "alarm" else n["text"] for n in h["notes"]][:4], "noted": len(h["notes"]), "sums": h["score"]["sums"] if h["done"] else None}
                for h in sorted(self.heads.values(), key=lambda h: -h["t"])]

    def stats(self) -> dict:
        done = [h for h in list(self.heads.values()) if h["done"]]
        test, learn = [[h for h in done if h["use"] == u] for u in ("test", "learn")]
        both = lambda hs: part([h["score"] for h in hs], [h["score"] for h in hs if h["full"]])
        out = {"test": both(test), "learn": both(learn), "sources": {},
               "released": {u: [sum(bool(h["ok"]) for h in hs), sum(h["used"] for h in hs)] for u, hs in (("test", test), ("learn", learn))}, "trained": self.trained()}
        for src in ("phone", "london", "finland"):
            mine = [h for h in test if h["src"] == src]
            if mine:
                out["sources"][src] = both(mine)
                if src != "phone":          # what the models themselves had guessed for the very same pictures
                    out["sources"][src]["guess"] = [round(sum(h["guess"][i] for h in mine if h["full"] and h.get("guess")), 1) for i in (0, 1)]
        return out

    @staticmethod
    def trained() -> dict:
        """What the last night training of each specialist did with the released recordings: {subject: {...}}"""
        try:
            return json.loads(USED.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def set(self, phone: bool | None = None, roads: bool | None = None):
        if phone is not None:
            self.phone = phone
            self.db.set_setting("review_phone", "1" if phone else "0")
            if not phone:
                with self.lock:
                    self.tapes.clear()
        if roads is not None:
            self.roads = roads
            self.db.set_setting("review_roads", "1" if roads else "0")

    # phone ----------------------------------------------------------------------------------------
    def frame(self, session: str, jpeg: bytes, items: list[dict], arms: list[dict], how: dict):
        """Every masked live picture with what the phone showed at that moment. Most of them are forgotten after a few seconds."""
        if not self.phone or self.size >= FULL:
            return
        t = time.time()
        shown = [{k: i.get(k) for k in ("id", "code", "kind", "label", "conf", "box")} for i in items] + [{"id": None, "kind": "arm", "label": a["label"], "conf": a.get("conf"), "box": a["box"]} for a in arms]
        with self.lock:
            tape = self.tapes.setdefault(session, {"frames": deque(), "takes": [], "next": t + random.uniform(5, PAUSE[0]), "calm": 0., "how": how})
            tape["how"] = how
            tape["frames"].append({"t": t, "jpeg": jpeg, "shown": shown, "big": None})
            if t >= tape["next"]:               # the random moment comes whatever is going on, otherwise the figures would look too good
                for x in tape["takes"]:
                    x["until"] = min(x["until"], t)
                tape["takes"].append({"t0": t, "until": t + PIECE, "why": "random", "notes": []})
                tape["next"] = t + PIECE + random.uniform(*PAUSE)
            self.finish(session, tape, t)
            first = min([t - BEFORE] + [x["t0"] for x in tape["takes"]])
            while tape["frames"][0]["t"] < first - .01:
                tape["frames"].popleft()

    def second(self, session: str, t: float, big: list):
        """What the big model saw in one of these pictures: [[name, how sure, x, y, w, h], ...]"""
        with self.lock:
            tape = self.tapes.get(session)
            near = min(tape["frames"], key=lambda f: abs(f["t"] - t), default=None) if tape else None
            if near and abs(near["t"] - t) < .15:
                near["big"] = [[l, q, box] for l, q, *box in big]

    def note(self, session: str, why: str, note: dict, t: float | None = None):
        """Something was noted or somebody pressed the button: keep the seconds around it. why: mistake, alarm or hand."""
        now = time.time()
        with self.lock:
            tape = self.tapes.get(session)
            if not self.phone or not tape or not tape["frames"] or now - tape["frames"][-1]["t"] > 3:
                return False
            note = {**note, "t": t or now}
            running = tape["takes"][-1] if tape["takes"] else None
            if running:
                if note.get("aid") and any(n.get("aid") == note["aid"] for n in running["notes"]):
                    return True                         # the same alarm goes on
                running["notes"].append(note)
                if running["why"] != "random":          # a random piece keeps its length
                    running["until"] = min(running["t0"] + LONGEST, max(running["until"], now + AFTER))
                    running["why"] = max(running["why"], why, key=("mistake", "alarm", "hand").index)
            elif why != "mistake" or now >= tape["calm"]:
                tape["takes"].append({"t0": now - BEFORE, "until": now + AFTER, "why": why, "notes": [note]})
                tape["calm"] = now + AFTER + CALM
            else:
                return False
            return True

    def finish(self, session: str, tape: dict, t: float, ended=False):
        for x in [x for x in tape["takes"] if ended or t >= x["until"]]:
            tape["takes"].remove(x)
            frames = [f for f in tape["frames"] if x["t0"] - .01 <= f["t"] <= x["until"]]
            if len(frames) >= 5 and frames[-1]["t"] - frames[0]["t"] >= 2:
                threading.Thread(target=self.guarded, args=(self.keep_phone, session, x, frames, dict(tape["how"])), daemon=True).start()

    def tick(self):
        """Once a second: a phone that stopped sending gets its running piece written down and its memory cleared."""
        with self.lock:
            now = time.time()
            for session, tape in list(self.tapes.items()):
                if now - tape["frames"][-1]["t"] > 3:
                    self.finish(session, tape, now, ended=True)
                    del self.tapes[session]

    def keep_phone(self, session: str, take: dict, frames: list[dict], how: dict):
        t0 = frames[0]["t"]
        nearest = lambda t: min(range(len(frames)), key=lambda k: abs(frames[k]["t"] - t))

        def meant(n):
            """The thing an alarm is about: named in its text, or the possible weapon that was framed at that moment."""
            for f in sorted(frames, key=lambda f: abs(f["t"] - n["t"])) if n.get("aid") else []:
                if abs(f["t"] - n["t"]) > 2:
                    break
                for i in f["shown"]:
                    if i["kind"] == "arm" if n["label"] == "WEAPON" else i.get("code") and re.search(rf"\b{re.escape(i['code'])}\b", n["text"]):
                        return {"box": i["box"], "t": f["t"]}
            return {}
        size = jpeg_size(frames[0]["jpeg"])
        self.keep({"src": "phone", "still": False, "t": t0, "place": "iPhone", "why": take["why"], "use": "test" if take["why"] == "random" else "learn", "session": session, "size": size,
                   "how": how, "notes": [{**{k: v for k, v in n.items() if k != "t"}, "at": nearest(n["t"])} for n in ({**n, **meant(n)} for n in take["notes"])]},
                  [{"s": round(f["t"] - t0, 2), "jpeg": f["jpeg"], "shown": f["shown"], "big": f["big"]} for f in frames])

    # street test -------------------------------------------------------------------------------------
    def road(self, src: str, cams: list[dict], a: dict, rows: list[dict]):
        """A clip from London or the pictures from Finland, right after the test has looked at them. rows: what was noted, beside a["found"]."""
        if not self.roads or self.size >= FULL:
            return
        frames, now, still = a["frames"], time.time(), src == "finland"
        cam = lambda k: cams[frames[k]["n"]] if still else cams[0]
        for use in ("test", "learn"):
            ks = [k for k in range(len(frames)) if pile(cam(k)["id"]) == use]
            if use == "learn":              # only what is in doubt; the rest teaches nothing
                doubt = {f["at"] for f in a["found"]} | {k for k in ks if frames[k]["missed"]}
                ks = [k for k in ks if k in doubt] if still else ks if a["found"] else []
            if not ks or now - self.last_road.get((src, use), 0) < ROAD_GAP:
                continue
            self.last_road[(src, use)] = now
            sums = [frames[k]["sums"]["vehicle"] for k in ks] if still else [a["sums"]["vehicle"]]
            self.keep({"src": src, "still": still, "t": now, "place": f"{len(ks)} Kameras in Finnland" if still else cam(0)["place"], "why": "random" if use == "test" else "mistake", "use": use,
                       "session": "", "size": frames[ks[0]].get("size") or a["size"], "how": {}, "guess": [round(sum(x[i] for x in sums), 2) for i in (0, 1)],
                       "notes": [{**watch.noted(r), "at": ks.index(f["at"])} for r, f in zip(rows, a["found"]) if f["at"] in ks]},
                      [{"s": 0. if still else round(k / a["fps"], 2), "jpeg": base64.b64decode(frames[k]["jpeg"]), "shown": frames[k]["shown"], "missed": frames[k]["missed"],
                        **({"size": frames[k]["size"], "place": cam(k)["place"]} if still else {})} for k in ks])

    # files --------------------------------------------------------------------------------------------
    def guarded(self, what, *args):
        try:
            what(*args)
        except Exception:
            log.exception("review: a recording could not be kept")

    def keep(self, head: dict, frames: list[dict]) -> str:
        FOLDER.mkdir(exist_ok=True)
        rid = f"{datetime.fromtimestamp(head['t']):%Y%m%d-%H%M%S}-{head['src']}-{secrets.token_hex(2)}"
        at, rows = 0, []
        with open(FOLDER / f"{rid}.bin", "wb") as f:
            for x in frames:
                f.write(x["jpeg"])
                rows.append({**{k: v for k, v in x.items() if k != "jpeg"}, "at": at, "len": len(x["jpeg"])})
                at += len(x["jpeg"])
        head = {"id": rid, **head, "pictures": len(rows), "seconds": 0 if head["still"] else rows[-1]["s"], "bytes": at}
        (FOLDER / f"{rid}.json").write_text(json.dumps(head) + "\n" + json.dumps(rows), encoding="utf-8")
        self.scene(head, rows)
        with self.lock:
            self.enter(head)
            self.make_room(head)
        log.info("PRÜFPLATZ Aufnahme %s (%s, %s Bilder, %.1f MB)", rid, head["why"], len(rows), at / 1e6)
        return rid

    def make_room(self, new: dict):
        kind = "phone" if new["src"] == "phone" else "road"
        same = sorted((h for h in self.heads.values() if h["src"] == new["src"] and h["use"] == new["use"] and not h["begun"] and h["why"] != "hand"), key=lambda h: h["t"])
        for h in same[:max(0, len(same) - OPEN[kind])]:
            self.delete(h["id"])

    def cleanup(self, hours: int = 0) -> int:
        """Recordings nobody has begun with. hours: the limit from the page "System", if there is one."""
        n = 0
        for h in list(self.heads.values()):
            days = DAYS["phone" if h["src"] == "phone" else "road"]
            if not h["begun"] and time.time() - h["t"] > min(days * 86400, hours * 3600 if hours else 1e12):
                self.delete(h["id"])
                n += 1
        return n

    def delete(self, rid: str):
        with self.lock:
            head = self.heads.pop(rid, None)
            self.where = {k: v for k, v in self.where.items() if v != rid}
            if head:
                for end in (".bin", ".cuts", ".marks.json", ".json"):
                    (FOLDER / (rid + end)).unlink(missing_ok=True)

    def load(self, rid: str) -> tuple[dict, list[dict]]:
        head, frames = (FOLDER / f"{rid}.json").read_text(encoding="utf-8").split("\n", 1)
        return json.loads(head), json.loads(frames)

    def marks(self, rid: str) -> dict | None:
        try:
            return json.loads((FOLDER / f"{rid}.marks.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def write(self, rid: str, marks: dict):
        new = FOLDER / f"{rid}.marks.new"
        new.write_text(json.dumps(marks), encoding="utf-8")
        new.replace(FOLDER / f"{rid}.marks.json")

    # work ---------------------------------------------------------------------------------------------
    def open(self, rid: str) -> dict | None:
        if rid not in self.heads:
            return None
        head, frames = self.load(rid)
        marks = self.marks(rid)
        if not marks:
            marks = {"objects": suggest(head, frames), "checked": [], "done": 0}
            marks["score"] = score(head, frames, marks)
        return {**head, "frames": frames, "cuts": self.scene(head, frames), "marks": {k: v for k, v in marks.items() if k != "material"}}

    def save(self, rid: str, raw: dict) -> dict:
        """What somebody has marked, checked before it is written down. Raises ValueError if it makes no sense."""
        head, frames = self.load(rid)
        n = len(frames)
        old = self.marks(rid) or {}
        checked = sorted({k for k in raw.get("checked") or [] if type(k) is int and 0 <= k < n})
        objects = clean(raw.get("objects"), n)
        done = raw.get("done") is True and (not head["still"] or len(checked) == n) and not any(o.get("ask") for o in objects)
        # ok: somebody has looked over it a second time and releases it. back: it goes back to whoever marked it, with a note.
        marks = {"objects": objects, "checked": checked, "done": (old.get("done") or time.time()) if done else 0, "changed": time.time(),
                 "ok": (old.get("ok") or time.time()) if done and raw.get("ok") is True else 0, "back": "" if done else str(raw.get("back") or "")[:300],
                 "full": raw.get("full") is True, "film": raw.get("film") is True}
        marks["score"] = score(head, frames, marks)
        if raw.get("look") is True:             # only asked how it would count
            return marks
        self.look_over(head, frames, marks)
        with self.lock:
            if rid not in self.heads:
                raise ValueError("Die Aufnahme wurde gelöscht")
            self.write(rid, marks)
            self.enter({k: v for k, v in head.items()})
        if done:
            for mid, verdict in verdicts(head, frames, marks).items():
                if self.db.mistake(mid):
                    self.db.judge_mistake(mid, verdict)
        return {k: v for k, v in marks.items() if k != "material"}


def clean(raw, n: int) -> list[dict]:
    if not isinstance(raw, list) or len(raw) > 400:
        raise ValueError("Zu viele Rahmen")
    out, ids = [], set()
    for o in raw:
        if not isinstance(o, dict) or o.get("label") not in LABELS or not isinstance(o.get("keys"), dict) or not re.fullmatch(r"[a-z]\d{1,6}", str(o.get("id"))) or o["id"] in ids:
            raise ValueError("Ungültiger Rahmen")
        a, b, keys = o.get("from"), o.get("to"), {}
        if type(a) is not int or type(b) is not int or not 0 <= a <= b < n:
            raise ValueError("Ungültiger Zeitraum")
        for k, box in o["keys"].items():
            if not re.fullmatch(r"\d{1,4}", k) or int(k) >= n or not isinstance(box, list) or len(box) != 4 or not all(isinstance(v, (int, float)) and math.isfinite(v) and -.5 <= v <= 1.5 for v in box) or min(box[2:]) <= 0:
                raise ValueError("Ungültiger Rahmen")
            keys[k] = [round(float(v), 4) for v in box]
        if not keys:
            raise ValueError("Ungültiger Rahmen")
        ids.add(o["id"])
        out.append({"id": o["id"], "label": o["label"], "from": a, "to": b, "keys": keys, "by": o["by"] if o.get("by") in ("system", "big") else "hand",
                    **({"name": str(o["name"])[:24]} if o.get("name") else {}), **{k: True for k in ("ask", "skip") if o.get(k) is True}})
    return out


def pile(cam: str) -> str:
    """The same camera always lands in the same pile."""
    return "test" if zlib.crc32(cam.encode()) % 2 else "learn"


def jpeg_size(b: bytes) -> list[int]:
    """[width, height] out of the head of a JPEG."""
    i = 2
    while i + 9 < len(b) and b[i] == 0xFF:
        if 0xC0 <= b[i + 1] <= 0xCF and b[i + 1] not in (0xC4, 0xC8, 0xCC):
            return [b[i + 7] * 256 + b[i + 8], b[i + 5] * 256 + b[i + 6]]
        i += 2 + b[i + 2] * 256 + b[i + 3]
    return [540, 960]
