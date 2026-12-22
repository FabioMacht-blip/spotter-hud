"""How good are tracking and alarm? Made-up intruders and empty nights, never used for choosing any setting.

"worse" = sensors see 30 % less and report nonsense three times as often as the tracker believes.
"disturbed" = also a curtain in front of a motion sensor and a fan in front of a radar, both on and off for minutes.
"""
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor

import numpy as np

from people import walk
from plan import Plan
from sensors import DT, Sensor, read
from tracker import HouseTracker, Normal, limit


def kit(plan):
    """A mixed set for about 90 €."""
    return [Sensor(plan, "radar", (5.4, .3), 95), Sensor(plan, "radar", (3.8, .3), 130), Sensor(plan, "pir", (3.8, 7.8), 215),
            Sensor(plan, "pir", (9.8, .3), 140), Sensor(plan, "pir", (9.8, 7.8), 215), Sensor(plan, "wifi", (4.8, 4)),
            Sensor(plan, "contact", plan.entry["Haustür"], name="contact Haustür")]


WORLDS = {"as assumed": (1.0, 1.0), "worse": (.7, 3.0), "disturbed": (.7, 3.0)}
PLAN = [("as assumed", 0), ("worse", 12), ("disturbed", 0), ("disturbed", 12)]     # world, hours of learning before
SEED = 17000       # new numbers after every change of the method


def intruders(job):
    seed, world, n, learn = job
    plan, rng = Plan(), np.random.default_rng(seed)
    sensors, (worse, false) = kit(plan), WORLDS[world]
    normal, night, res = learned(plan, sensors, world, seed + 50000, learn), Night(plan, sensors, world, seed), []
    for i in range(n):
        xy, mov = walk(plan, rng, 60)
        t, last, red, yellow, right, simple, err = HouseTracker(plan, sensors, seed=seed + i, normal=normal), None, None, None, [], [], []
        for k in range(len(xy)):
            z = read(sensors, plan, rng, xy[k], mov[k], worse, false)
            if world == "disturbed":                              # curtain and fan go on while somebody is there
                z = [v if v is not None else o for v, o in zip(z, night.step())]
            s = t.step(z)
            for sen, v in zip(sensors, z):                      # simple method: the room of the sensor that reported last
                if v is not None: last = plan.room[plan.cell(v if sen.kind == "radar" else sen.pos)]
            if yellow is None and s["level"] != "quiet": yellow = k * DT
            if red is None and s["level"] == "red": red = k * DT
            if k >= 20:
                room = plan.room[plan.cell(xy[k])]
                right.append(s["rooms"].argmax() == room); simple.append(last == room); err.append(np.hypot(*(s["xy"] - xy[k])))
        res.append((red, yellow, np.mean(right), np.mean(simple), np.median(err)))
    return world, res


class Night:
    """Readings of an empty house."""
    def __init__(self, plan, sensors, world, seed):
        self.plan, self.sensors, self.world, self.false = plan, sensors, world, WORLDS[world][1]
        self.rng, self.curtain, self.fan = np.random.default_rng(seed), False, False

    def step(self):
        rng = self.rng
        z = read(self.sensors, self.plan, rng, None, False, 1, self.false)
        if self.world == "disturbed":
            self.curtain ^= rng.random() < (1 / 240 if self.curtain else 1 / 2400)      # 2 minutes on, 20 minutes off
            self.fan ^= rng.random() < (1 / 600 if self.fan else 1 / 3600)              # 5 minutes on, 30 minutes off
            if self.curtain and rng.random() < .3: z[2] = True
            if self.fan and rng.random() < .5: z[1] = np.array([1.5, 3.0]) + rng.normal(0, .15, 2)
        return z


def learned(plan, sensors, world, seed, hours):
    normal, night = Normal(plan, sensors), Night(plan, sensors, world, seed)
    for _ in range(int(hours * 3600 / DT)): normal.learn(night.step())
    return normal


def empty(job):
    """Walk forward: learn from earlier empty nights, count false alarms in a later one."""
    seed, world, hours, learn = job
    plan = Plan(); sensors = kit(plan)
    t = HouseTracker(plan, sensors, seed=seed, normal=learned(plan, sensors, world, seed + 50000, learn))
    night, count, before, top = Night(plan, sensors, world, seed), {"yellow": 0, "red": 0}, "quiet", 0.0
    for _ in range(int(hours * 3600 / DT)):
        st = t.step(night.step())
        top = max(top, st["evidence"])
        if st["level"] != before and (st["level"] == "red" or before == "quiet"): count[st["level"]] += 1
        before = st["level"]
    return world, learn, hours, count, top


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    n, hours, t0 = int(sys.argv[1]) if len(sys.argv) > 1 else 60, float(sys.argv[2]) if len(sys.argv) > 2 else 1, time.time()
    cpu = max(2, min(8, (os.cpu_count() or 4) - 2))
    with ProcessPoolExecutor(cpu) as ex:
        a = [ex.submit(intruders, (SEED + 100 * s + 7, w, n // 6, 12)) for w in WORLDS for s in range(6)]
        b = [ex.submit(empty, (SEED + 100 * s + 13, w, hours, l)) for w, l in PLAN for s in range(6)]
        a, b = [f.result() for f in a], [f.result() for f in b]
    print(f"limits: yellow {limit(1):.1f}, red {limit(365):.1f}")
    for w, l in PLAN:
        e = [x for x in b if x[:2] == (w, l)]
        print(f"empty house, {w:10s} learned {l:2d} h, tested {sum(x[2] for x in e):.0f} h: false yellow {sum(x[3]['yellow'] for x in e)}, "
              f"false red {sum(x[3]['red'] for x in e)}, highest evidence {max(x[4] for x in e):.1f}")
    for w in WORLDS:
        r = [x for ww, xs in a if ww == w for x in xs]
        red, yel = [x[0] for x in r if x[0] is not None], [x[1] for x in r if x[1] is not None]
        print(f"intruders, {w:10s} {len(r)}: red {100 * len(red) / len(r):.0f} % after {np.median(red):.1f} s (90 % within {np.percentile(red, 90):.1f} s), "
              f"yellow {100 * len(yel) / len(r):.0f} % after {np.median(yel):.1f} s; right room {100 * np.mean([x[2] for x in r]):.0f} % "
              f"(simple method {100 * np.mean([x[3] for x in r]):.0f} %), typical distance {np.median([x[4] for x in r]):.2f} m")
    print(f"{time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()
