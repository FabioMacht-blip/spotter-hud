"""Rules the tracker and the alarms must keep, on made-up scenes: who is shown, when a watch zone or a weapon raises an alarm.
Usage: rules.py <tracker program>   (stops with an error when a rule is broken)
"""
import json
import os
import subprocess
import sys

prog = os.path.abspath(sys.argv[1])
os.makedirs("try", exist_ok=True)
open("try/gray.bin", "wb").write(bytes(108 * 192 * 30))
json.dump({"frames": [{"t": i / 15, "full": i % 2 == 0, "dets": [{"label": "car", "conf": 0.8, "rect": [0.4, 0.5, 0.3, 0.12]}]} for i in range(30)]}, open("try/in.json", "w"))
subprocess.run([prog, "try"], check=True)
r = json.load(open("try/out.json"))
assert len(r) == 30 and len(r[-1]["shown"]) == 1, r[-1]
# Two scenes: somebody close to the camera with small people behind (all count), and a box around a pair (does not).
near = [[0.3, 0.3, 0.3, 0.6], [0.32, 0.32, 0.06, 0.15], [0.48, 0.32, 0.06, 0.15]]
pair = [[0.3, 0.3, 0.4, 0.3], [0.31, 0.31, 0.12, 0.28], [0.56, 0.31, 0.12, 0.28]]
for name, rects, want in (("near", near, 3), ("pair", pair, 2)):
    dets = [{"label": "person", "conf": 0.8, "rect": r} for r in rects]
    json.dump({"frames": [{"t": i / 15, "full": True, "dets": dets} for i in range(30)]}, open("try/in.json", "w"))
    subprocess.run([prog, "try"], check=True)
    n = len(json.load(open("try/out.json"))[-1]["shown"])
    print(name, "shown", n, "expected", want)
    assert n == want
# People the detector is unsure about: steady ones are shown, flickering ones are not. Alarms in a watch zone.
# The limit is a find in 30 % of the pictures (it was 40 %): on the street videos kept for checking that finds 3 points more
# people for 0.1 points more wrong boxes.
for name, conf, every, extra, want, alarms in (
        ("steady", .35, 1, {}, 1, []), ("flicker", .35, 4, {}, 0, []),
        ("appears in zone", .8, 1, {"zone": [.2, .2, .8, .8]}, 1, ["red"]),
        ("unsure in zone", .35, 1, {"zone": [.2, .2, .8, .8], "unconfirmed": True}, 1, ["yellow"]),
        ("outside zone", .8, 1, {"zone": [.7, .7, .9, .9]}, 1, [])):
    det = [{"label": "person", "conf": conf, "rect": [0.4, 0.4, 0.06, 0.15]}]
    json.dump({**extra, "frames": [{"t": i / 15, "full": True, "dets": det if i % every == 0 else []} for i in range(45)]}, open("try/in.json", "w"))
    open("try/gray.bin", "wb").write(bytes(108 * 192 * 45))
    subprocess.run([prog, "try"], check=True)
    r = json.load(open("try/out.json"))
    n, a = max(len(f["shown"]) for f in r), [x for f in r for x in f["alerts"]]
    print(name, "shown", n, "expected", want, "alarms", a, "expected", alarms)
    assert (n, a) == (want, alarms)
# Weapons: several looks must agree; one mix-up is no alarm; an "axe" next to a rifle is the rifle; the neighbour stays clean.
def look(i, found, person=0, model="h"):
    return {"person": person, "model": model, "dets": [{"label": l, "conf": c, "rect": [0.38, 0.45, 0.08, 0.08]} for l, c in found]}
one, two = [[0.35, 0.3, 0.12, 0.4]], [[0.35, 0.3, 0.12, 0.4], [0.47, 0.3, 0.12, 0.4]]
rifle, axe = [("rifle", .6)], [("axe", .6)]
for name, people, plan, want in (
        ("rifle", one, lambda n: look(n, rifle), ["RIFLE"]),
        ("one mix-up", one, lambda n: look(n, rifle if n == 3 else []), []),
        ("nothing", one, lambda n: look(n, [("smartphone", .8)]), []),
        ("rifle also called axe", one, lambda n: look(n, rifle + axe), ["RIFLE"]),
        ("every second look", one, lambda n: look(n, rifle if n % 2 else []), ["RIFLE"]),
        ("person next to a rifle", two, lambda n: look(n, rifle, person=1), []),
        # Two finders in turn: "w" learned weapons from pictures, "h" searches by words.
        ("both sure", one, lambda n: look(n, [("gun", .8)] if n % 2 else rifle, model="wh"[n % 2 == 0]), ["FIREARM"]),
        ("only the trained one, sure", one, lambda n: look(n, [("gun", .8)] if n % 2 else [], model="wh"[n % 2 == 0]), ["FIREARM"]),
        ("only the other one, unsure", one, lambda n: look(n, [] if n % 2 else [("gun", .2)], model="wh"[n % 2 == 0]), []),
        ("both hardly", one, lambda n: look(n, [("gun", .1)], model="wh"[n % 2 == 0]), [])):
    frames = [{"t": i / 15, "full": True, "dets": [{"label": "person", "conf": .8, "rect": r} for r in people],
               "looks": [plan(i // 6)] if i % 6 == 0 and i > 12 else []} for i in range(75)]
    json.dump({"frames": frames}, open("try/in.json", "w")); open("try/gray.bin", "wb").write(bytes(108 * 192 * 75))
    subprocess.run([prog, "try"], check=True)
    got = [t.split("POSSIBLE ")[1].split(" //")[0] for f in json.load(open("try/out.json")) for t in f["texts"]]
    print("weapon:", name, got, "expected", want)
    assert got == want
# A firearm without a person: alarm once, and only when both finders see it ("w" confirms what "h" noticed); a single find, a column that
# only one of them takes for a rifle, a knife on a table and nothing at all: none.
for name, dets, own, frames, want in (
        ("rifle on a bed", [("rifle", .4)], [("gun", .3)], range(0, 75, 4), 1), ("weak but steady", [("gun", .17)], [("gun", .17)], range(0, 75, 4), 1),
        ("column of a church", [("rifle", .4)], [], range(0, 75, 4), 0), ("only the own finder", [], [("gun", .8)], range(0, 75, 4), 0),
        ("seen once", [("gun", .5)], [("gun", .5)], [16], 0), ("knife on a table", [("knife", .8)], [("knife", .8)], range(0, 75, 4), 0)):
    fr = [{"t": i / 15, "full": True, "dets": [], "looks": [look(i, (own if i % 8 else dets) if i in frames else [], person=-1, model="w" if i % 8 else "h")] if i % 4 == 0 else []} for i in range(75)]
    json.dump({"frames": fr}, open("try/in.json", "w")); open("try/gray.bin", "wb").write(bytes(108 * 192 * 75))
    subprocess.run([prog, "try"], check=True)
    o = json.load(open("try/out.json")); n = sum("NO PERSON" in t for f in o for t in f["texts"])
    print("scene:", name, n, "expected", want, "shown", max(len(f["loose"]) for f in o))
    assert n == want and max(len(f["loose"]) for f in o) == want
# A weapon mostly next to somebody, or on somebody who is not shown yet, is not theirs.
for name, box, want in (("in the hands", [0.38, 0.45, 0.08, 0.08], ["RIFLE"]), ("beside the person", [0.455, 0.45, 0.06, 0.08], [])):
    fr = [{"t": i / 15, "full": True, "dets": [{"label": "person", "conf": .8, "rect": one[0]}],
           "looks": [{"person": 0, "model": "h", "dets": [{"label": "rifle", "conf": .6, "rect": box}]}] if i % 6 == 0 and i > 12 else []} for i in range(75)]
    json.dump({"frames": fr}, open("try/in.json", "w")); open("try/gray.bin", "wb").write(bytes(108 * 192 * 75))
    subprocess.run([prog, "try"], check=True)
    got = [t.split("POSSIBLE ")[1].split(" //")[0] for f in json.load(open("try/out.json")) for t in f["texts"]]
    print("weapon:", name, got, "expected", want)
    assert got == want
# Size and place: the phone looks 35 degrees down at a desk (a "car" there would be 90 m away: 50 m below the phone), 6 degrees down on a
# street, or from a tower at many cars.
from math import cos, radians, sin
tilt = lambda a: [0, -cos(radians(a)), -sin(radians(a))]
small = [[.2, .5, .06, .013], [.45, .55, .06, .013], [.7, .6, .06, .013]]
for name, angle, rects, want in (("bottle cap on the desk", 35, small[:1], 0), ("car on the street", 6, small[:1], 1), ("cars seen from a tower", 35, small, 3)):
    fr = [{"t": i / 15, "full": True, "dets": [{"label": "car", "conf": .8, "rect": r} for r in rects]} for i in range(30)]
    json.dump({"gravity": tilt(angle), "frames": fr}, open("try/in.json", "w")); open("try/gray.bin", "wb").write(bytes(108 * 192 * 30))
    subprocess.run([prog, "try"], check=True)
    n = len(json.load(open("try/out.json"))[-1]["shown"])
    print("size:", name, "shown", n, "expected", want)
    assert n == want
