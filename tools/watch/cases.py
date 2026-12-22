"""Small made-up cases for the logic of the watchdog (server/watchdog.py), without any model or graphics card.   python tools/watch/cases.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server"))
import watchdog as w

A, B, SPOT = (.2, .3, .2, .4), (.6, .3, .2, .4), (.3, .5, .05, .05)


def person(box, i=1, conf=.7):
    return {"id": i, "kind": "person", "label": "person", "conf": conf, "sure": True, "box": box}


def see(*boxes):
    return [[("person", .9, b) for b in boxes], [("person", .85, b) for b in boxes]]


def run(steps, dt=.4, arms=(), strict=None, exact=True):
    memory, out = w.Memory(), []
    for n, (items, judges) in enumerate(steps):
        doubts = w.compare(items, judges, 540, 960, exact) + w.arms(arms, judges)
        out += [f["kind"] for f in memory.look(doubts, 100 + n * dt, strict, items, w.backed(items, judges))]
    return out


phone = [[("person", .9, A), ("cell phone", .7, SPOT)], [("person", .9, A)]]
knife = [[("person", .9, A), ("knife", .6, SPOT), ("cell phone", .5, SPOT)], [("person", .9, A)]]
unsure = [[("person", .9, A), ("person", .5, B)], [("person", .9, A), ("person", .4, B)]]
CASES = [
    ("everything is right", run([([person(A)], see(A))] * 15), []),
    ("one person is missed, and noted only once", run([([person(A)], see(A, B))] * 15), ["missed"]),
    ("missing for one picture is no mistake", run([([person(A), person(B, 2)], see(A, B))] * 4 + [([person(A)], see(A, B))] + [([person(A), person(B, 2)], see(A, B))] * 4), []),
    ("a busy graphics card, one look in 4 s", run([([person(A)], see(A, B))] * 8, 4), ["missed"]),
    ("a box on nothing", run([([person(A), person(B, 2, .6)], see(A))] * 15), ["false"]),
    ("a box that the big models have seen before is real", run([([person(A), person(B, 2, .6)], see(A, B))] * 2 + [([person(A), person(B, 2, .6)], see(A))] * 12), []),
    ("two boxes for one person", run([([person(A), person((.21, .3, .2, .4), 2)], see(A))] * 15), ["double"]),
    ("a mobile phone taken for a pistol", run([([person(A)], phone)] * 15, arms=[{"label": "pistol", "box": SPOT}]), ["weapon"]),
    ("a real knife is not doubted", run([([person(A)], knife)] * 15, arms=[{"label": "knife", "box": SPOT}]), []),
    ("a less certain one after five looks", run([([person(A)], unsure)] * 5), ["missed"]),
    ("the same after many wrong reports: not yet", run([([person(A)], unsure)] * 5, strict={"missed": .3}), []),
    ("an older app: boxes a little late", run([([person((.23, .3, .2, .4))], see(A))] * 15, exact=False), []),
]
bad = [(name, got, want) for name, got, want in CASES if got != want]
for name, got, want in bad:
    print("WRONG", name, "- got", got, "instead of", want)
print(f"{len(CASES) - len(bad)} of {len(CASES)} cases right")
sys.exit(bool(bad))
