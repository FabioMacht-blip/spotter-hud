"""Which few sensors catch the most break-ins? Thousands of made-up intruders, sensors chosen one after the other.

Usage: placement.py [plan.json] [budget €]
"""
import sys

import numpy as np

from people import walk
from plan import Plan
from sensors import DT, Sensor


def candidates(plan):
    out = []
    for name, (x0, y0, x1, y1) in plan.data["rooms"].items():
        for x, y, look in ((x0 + .2, y0 + .2, 45), (x1 - .2, y0 + .2, 135), (x1 - .2, y1 - .2, 225), (x0 + .2, y1 - .2, 315)):
            mid = np.degrees(np.arctan2((y0 + y1) / 2 - y, (x0 + x1) / 2 - x))
            out += [Sensor(plan, k, (x, y), mid) for k in ("radar", "pir")]
        out.append(Sensor(plan, "wifi", ((x0 + x1) / 2, (y0 + y1) / 2)))
    return out + [Sensor(plan, "contact", p, name="contact " + n) for n, p in plan.entry.items()]


def missed(plan, sensors, rng, people, seconds=20):
    """[person][sensor]: chance that the sensor does not report the person even once in the first seconds."""
    m = np.empty((people, len(sensors)))
    P = np.stack([s.p for s in sensors])
    for i in range(people):
        xy, mov = walk(plan, rng, seconds)
        m[i] = np.prod(1 - P[:, mov.astype(int), plan.cell(xy)], axis=1)
    return m


def caught(m):
    """Share of intruders seen by at least one, and by at least two sensors (needed for a red alarm)."""
    none = m.prod(1)
    one = sum((1 - m[:, i]) * np.delete(m, i, 1).prod(1) for i in range(m.shape[1]))
    return 1 - none.mean(), 1 - (none + one).mean()


def choose(m, prices, budget, spots):
    """Never the same kind twice in one room: the same thing would fool both."""
    picked = []
    while True:
        base = sum(caught(m[:, picked])) if picked else 0
        left = budget - sum(prices[j] for j in picked)
        options = [((sum(caught(m[:, picked + [j]])) - base) / prices[j], j) for j in range(m.shape[1]) if spots[j] not in {spots[i] for i in picked} and prices[j] <= left]
        if not options or max(options)[0] <= 1e-5:
            return picked
        picked.append(max(options)[1])


def main():
    args = [a for a in sys.argv[1:] if not a.isdigit()]
    plan = Plan(args[0]) if args else Plan()
    budgets = [int(a) for a in sys.argv[1:] if a.isdigit()] or [30, 60, 100, 150]
    sys.stdout.reconfigure(encoding="utf-8")
    c = candidates(plan)
    prices = np.array([s.price for s in c])
    learn, check = missed(plan, c, np.random.default_rng(1), 1500), missed(plan, c, np.random.default_rng(2), 1500)
    rng = np.random.default_rng(3)
    for b in budgets:
        pick = choose(learn, prices, b, [s.name for s in c])
        rand = []
        for _ in range(200):                                       # the same money, placed without thinking
            r, left = [], b
            for j in rng.permutation(len(c)):
                if prices[j] <= left: r.append(j); left -= prices[j]
            rand.append(caught(check[:, r]))
        a, z = caught(learn[:, pick]), caught(check[:, pick])
        print(f"{b:4d} €  one sensor {100 * z[0]:5.1f} %  two sensors {100 * z[1]:5.1f} %  (while choosing {100 * a[1]:5.1f} %, "
              f"random places {100 * np.mean(rand, 0)[1]:5.1f} %)  " + ", ".join(sorted(c[j].name for j in pick)))


if __name__ == "__main__":
    main()
