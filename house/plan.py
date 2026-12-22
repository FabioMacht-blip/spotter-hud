"""Floor plan as a 10 cm grid: where people can walk, which room a point is in, what a sensor can see."""
import json
from collections import deque
from pathlib import Path

import numpy as np

CELL, WALL, DOOR = 0.1, 0.08, 0.45          # metres: grid, half wall thickness, half door width


class Plan:
    def __init__(self, path=Path(__file__).with_name("example_house.json")):
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        self.data, self.rooms, self.doors, self.entrances = d, list(d["rooms"]), d["doors"], d["entrances"]
        self.nx, self.ny = (int(round(v / CELL)) for v in d["size"])
        X, Y = np.meshgrid((np.arange(self.nx) + .5) * CELL, (np.arange(self.ny) + .5) * CELL, indexing="ij")
        self.centres = np.stack([X.ravel(), Y.ravel()], 1)
        room, free = np.full(X.shape, -1), np.zeros(X.shape, bool)
        for i, (x0, y0, x1, y1) in enumerate(d["rooms"].values()):
            room[(X >= x0) & (X < x1) & (Y >= y0) & (Y < y1)] = i
            free |= (X > x0 + WALL) & (X < x1 - WALL) & (Y > y0 + WALL) & (Y < y1 - WALL)
        for x, y in self.doors:                  # a door is open along its wall, on both sides of it
            upright = any(abs(x - r[k]) < 1e-6 for r in d["rooms"].values() for k in (0, 2) if r[1] <= y <= r[3])
            dx, dy = (.25, DOOR) if upright else (DOOR, .25)
            free |= (abs(X - x) < dx) & (abs(Y - y) < dy)
        self.room, self.free = room.ravel(), free.ravel()
        mid = np.array(d["size"]) / 2
        self.entry = {}
        for name, p in self.entrances.items():   # the nearest walkable point just inside
            q = np.array(p, float) + np.sign(np.round(mid - p, 6)) * .3 * np.array([p[0] in (0, d["size"][0]), p[1] in (0, d["size"][1])])
            ok = np.flatnonzero(self.free)
            self.entry[name] = self.centres[ok[np.argmin(((self.centres[ok] - q) ** 2).sum(1))]]

    def cell(self, xy):
        i = np.clip((xy / CELL).astype(int), 0, (self.nx - 1, self.ny - 1))
        return i[..., 0] * self.ny + i[..., 1]

    def clear(self, a, b, steps=6):
        """Straight steps from a to b that do not go through a wall."""
        ok = np.ones(len(a), bool)
        for t in np.linspace(0, 1, steps + 1)[1:]:
            p = a + (b - a) * t
            ok &= (p >= 0).all(1) & (p < self.data["size"]).all(1) & self.free[self.cell(p)]
        return ok

    def visible(self, pos):
        """Cells in a straight line of sight from a point."""
        return self.clear(np.repeat([pos], len(self.centres), 0), self.centres, 120) & self.free

    def distance(self, goal):
        """Walking distance (in cells) from everywhere to a point."""
        dist = np.full(self.nx * self.ny, np.inf)
        s = int(self.cell(np.asarray(goal, float)))
        dist[s], todo = 0, deque([s])
        while todo:
            c = todo.popleft()
            x, y = divmod(c, self.ny)
            for u, v in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                n = u * self.ny + v
                if 0 <= u < self.nx and 0 <= v < self.ny and self.free[n] and dist[n] == np.inf:
                    dist[n] = dist[c] + 1
                    todo.append(n)
        return dist
