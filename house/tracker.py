"""Where is somebody, and is anybody there at all?

Particle filter: 1500 possible people walk through the plan; every reading makes some of them more likely.
Sequential test (Wald, CUSUM form): how much better do all readings fit "somebody is there" than "nobody is there"?
The evidence adds up over time. If the sensor model is right, a limit of ln(n) means on average at least n steps
between two false alarms, so the limit follows from the number of false alarms that is acceptable.
Real sensors are worse than their model. So one half second never counts for more than CAP (this only makes false alarms
rarer, the promise above still holds), and red needs a second sensor that adds evidence of its own.
"""
import math

import numpy as np

from sensors import DT, SIGMA


CAP, CONFIRM = 2.5, 5.0
BLOCK = 5          # the learned map of radar false reports has fields of 5 x 5 grid cells (half a metre)


class Normal:
    """What the sensors report while nobody is there: how often, and for radar also where (fan, plant, curtain).
    Learned from empty hours; before that the values from sensors.py count like the first hour.
    A fan runs only now and then, so the average says little: what counts is the busiest two minutes so far,
    but only where they are far beyond chance (otherwise every small cluster would make the house blind)."""
    FADE = 1 / 240
    def __init__(self, plan, sensors):
        self.plan, self.sensors, self.steps = plan, sensors, 3600 / DT
        self.hits = np.array([s.false for s in sensors]) * self.steps
        self.nb = plan.ny // BLOCK + 1
        self.where = {}
        for i, s in enumerate(sensors):
            if s.kind == "radar":
                m = np.bincount(self.block(plan.centres[s.seen]), minlength=(plan.nx // BLOCK + 1) * self.nb).astype(float)
                self.where[i] = m / m.sum() * self.hits[i]
        self.busy, self.peak = np.zeros(len(sensors)), np.zeros(len(sensors))
        self.busy_at = {i: np.zeros_like(m) for i, m in self.where.items()}
        self.peak_at = {i: np.zeros_like(m) for i, m in self.where.items()}

    def block(self, xy):
        c = np.clip((np.asarray(xy) / .1).astype(int), 0, (self.plan.nx - 1, self.plan.ny - 1)) // BLOCK
        return c[..., 0] * self.nb + c[..., 1]

    def learn(self, readings):
        self.steps += 1
        self.busy *= 1 - self.FADE
        for b in self.busy_at.values(): b *= 1 - self.FADE
        for i, z in enumerate(readings):
            if z is None: continue
            self.hits[i] += 1
            self.busy[i] += self.FADE
            self.peak[i] = max(self.peak[i], self.busy[i])
            if i in self.where:                        # blurred a little: the position is not exact
                for dx in (-.25, 0, .25):
                    for dy in (-.25, 0, .25):
                        b = self.block(z + np.array([dx, dy]))
                        self.where[i][b] += 1 / 9
                        self.busy_at[i][b] += self.FADE / 9
                        self.peak_at[i][b] = max(self.peak_at[i][b], self.busy_at[i][b])

    def worst(self, mean, peak):
        usual = mean / self.FADE                       # reports expected in two minutes
        return peak if peak / self.FADE > usual + 3 * math.sqrt(usual) + 4 else 0.0

    def rate(self, i):
        mean = self.hits[i] / self.steps
        return min(.9, max(mean, self.worst(mean, self.peak[i])))

    def density(self, i, z):
        """False radar reports per step and square metre at this place."""
        floor = .1 * self.hits[i] / self.steps / self.sensors[i].area
        b = self.block(z)
        mean = self.where[i][b] / self.steps
        return max(floor, max(mean, 1.5 * self.worst(mean, self.peak_at[i][b])) / (BLOCK * .1) ** 2)


def limit(days_between_false_alarms):
    return math.log(days_between_false_alarms * 86400 / DT)


class HouseTracker:
    def __init__(self, plan, sensors, days=365.0, n=1500, seed=0, normal=None):
        self.plan, self.sensors, self.n, self.rng = plan, sensors, n, np.random.default_rng(seed)
        self.red, self.yellow = limit(days), limit(min(days, 1.0))
        self.P = np.stack([s.p for s in sensors])                    # [sensor][walking][cell]
        self.normal = normal or Normal(plan, sensors)
        self.level = "quiet"
        self.entries = np.array(list(plan.entry.values()))
        self.inside = np.flatnonzero(plan.free)
        self.evidence, self.t, self.share = 0.0, 0, np.zeros(len(sensors))
        self.born(np.ones(n, bool), fresh=True)

    def born(self, who, fresh=False):
        """Most people come in through a door or window, a few could be anywhere already."""
        if fresh:
            self.xy, self.v = np.zeros((self.n, 2)), np.zeros((self.n, 2))
            self.walk, self.w = np.ones(self.n, bool), np.full(self.n, 1 / self.n)
        k = int(who.sum())
        p = self.entries[self.rng.integers(len(self.entries), size=k)]
        any_ = self.rng.random(k) < .1
        p[any_] = self.plan.centres[self.rng.choice(self.inside, int(any_.sum()))]
        self.xy[who], self.walk[who] = p, True
        a = self.rng.uniform(0, 2 * np.pi, k)
        self.v[who] = np.stack([np.cos(a), np.sin(a)], 1)

    def move(self):
        r = self.rng
        flip = r.random(self.n) < np.where(self.walk, .05, .08)
        self.walk ^= flip
        self.v = self.v * .8 + r.normal(0, .45, (self.n, 2))
        to = self.xy + self.v * DT * self.walk[:, None] + r.normal(0, .02, (self.n, 2))
        ok = self.plan.clear(self.xy, to)
        self.xy[ok] = to[ok]
        a = r.uniform(0, 2 * np.pi, int((~ok).sum()))                 # at a wall: turn
        self.v[~ok] = np.stack([np.cos(a), np.sin(a)], 1)

    def step(self, readings):
        self.t += 1
        self.move()
        self.born(self.rng.random(self.n) < .01)
        p = self.P[:, self.walk.astype(int), self.plan.cell(self.xy)]  # [sensor][particle]
        ratio, single = np.ones(self.n), np.empty(len(readings))
        for i, (s, z) in enumerate(zip(self.sensors, readings)):
            if z is None:
                r = 1 - p[i]                                           # (1-p)(1-f) / (1-f)
            elif s.kind == "radar":
                d2 = ((self.xy - z) ** 2).sum(1)
                r = p[i] * np.exp(-d2 / (2 * SIGMA ** 2)) / (2 * np.pi * SIGMA ** 2) / self.normal.density(i, z) + 1 - p[i]
            else:
                r = p[i] / self.normal.rate(i) + 1 - p[i]
            ratio *= r
            single[i] = min(CAP, math.log(max((self.w * r).sum(), 1e-300)))
        w = self.w * ratio
        total = w.sum()
        gain = min(math.log(max(total, 1e-300)), CAP)
        self.evidence = min(self.evidence + gain, self.red + 5)
        # The same test for every sensor on its own; silence where the person should be seen counts against it.
        self.share = np.clip(self.share * .99 + single, 0, 20)
        if self.evidence <= 0:
            self.evidence = 0.0
            self.share[:] = 0
            self.born(np.ones(self.n, bool), fresh=True)
            return self.state()
        self.w = w / total
        if 1 / (self.w ** 2).sum() < self.n / 2:
            i = np.minimum(np.searchsorted(np.cumsum(self.w), (np.arange(self.n) + self.rng.random()) / self.n), self.n - 1)
            self.xy, self.v, self.walk, self.w = self.xy[i], self.v[i], self.walk[i], np.full(self.n, 1 / self.n)
        return self.state()

    def rooms(self):
        r = self.plan.room[self.plan.cell(self.xy)]
        return np.bincount(np.maximum(r, 0), self.w, len(self.plan.rooms))

    def state(self, residents_home=False):
        """Red needs a lot of evidence and a second sensor that confirms it. At home: no alarm, only the view."""
        two = len(self.share) > 1 and np.sort(self.share)[-2] >= CONFIRM
        if self.evidence >= self.red and two: self.level = "red"
        elif self.evidence < self.yellow / 2: self.level = "quiet"         # an alarm stays until the evidence is gone
        elif self.level == "quiet" and self.evidence >= self.yellow: self.level = "yellow"
        level = self.level
        rooms = self.rooms()
        best = self.plan.room[self.plan.cell(self.xy)] == rooms.argmax()
        return {"level": "home" if residents_home and level != "quiet" else level, "evidence": self.evidence, "rooms": rooms,
                "xy": (self.xy[best] * self.w[best, None]).sum(0) / max(self.w[best].sum(), 1e-12)}
