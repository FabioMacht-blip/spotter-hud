"""Made-up intruders: come in somewhere, walk to a few rooms, stand still for a while in between."""
import numpy as np

from sensors import DT

_fields = {}


def walk(plan, rng, seconds=60, entrance=None):
    """Positions and walking yes/no, one per half second. Turns are smooth-ish, walls are respected."""
    names = list(plan.entry)
    p = plan.entry[entrance or names[rng.integers(len(names))]].copy()
    path, moving, speed = [], [], rng.uniform(.7, 1.4)
    inside = np.flatnonzero(plan.free)
    while len(path) < seconds / DT:
        goal = int(rng.choice(inside[::37]))                       # few goals, so the distance maps can be reused
        key = (plan.data["name"], goal)
        if key not in _fields:
            _fields[key] = plan.distance(plan.centres[goal])
        field = _fields[key]
        for _ in range(int(40 / DT)):
            here = field[plan.cell(p)]
            if here < 4:
                break
            a = np.linspace(0, 2 * np.pi, 24, endpoint=False) + rng.uniform(0, .26)
            to = p + speed * DT * np.stack([np.cos(a), np.sin(a)], 1)
            ok = plan.clear(np.repeat([p], 24, 0), to)
            if not ok.any():
                to, ok = p + (to - p) * .3, plan.clear(np.repeat([p], 24, 0), p + (to - p) * .3)
                if not ok.any(): break
            p = to[ok][np.argmin(field[plan.cell(to[ok])] + rng.normal(0, 1.0, int(ok.sum())))]
            path.append(p); moving.append(True)
        for _ in range(int(rng.exponential(8) / DT)):
            path.append(p); moving.append(False)
    n = int(seconds / DT)
    return np.array(path[:n]), np.array(moving[:n])
