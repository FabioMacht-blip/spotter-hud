"""What each kind of sensor reports. The numbers are assumptions until real sensors are measured at home.

Every sensor is a map: chance per half second that it reports a person in a cell, walking or still.
"""
import numpy as np

DT = 0.5
KINDS = {   # range m, opening angle, chance walking, chance still (breathing), false reports per step, about €
    "radar": dict(reach=6, angle=120, walk=.85, still=.45, false=.002, price=20),
    "pir": dict(reach=6, angle=110, walk=.6, still=.0, false=.0005, price=8),
    "wifi": dict(reach=0, angle=360, walk=.4, still=.03, false=.01, price=10),
    "contact": dict(reach=.7, angle=360, walk=.7, still=.0, false=.00001, price=8),
}
SIGMA = 0.3     # radar position error in metres


class Sensor:
    def __init__(self, plan, kind, pos, look=0.0, name=""):
        k = KINDS[kind]
        self.kind, self.pos, self.look, self.false, self.price = kind, np.array(pos, float), look, k["false"], k["price"]
        d = plan.centres - self.pos
        dist = np.hypot(*d.T)
        room = plan.room[plan.cell(self.pos)]
        self.name = name or f"{kind} {plan.rooms[room]}"
        if kind == "wifi":                      # room level only, weaker through one wall
            zone = np.where(plan.room == room, 1.0, np.where(dist < 4, .2, 0)) * plan.free
        else:
            off = np.abs((np.degrees(np.arctan2(d[:, 1], d[:, 0])) - look + 180) % 360 - 180)
            zone = plan.visible(self.pos) * (dist < k["reach"]) * ((off < k["angle"] / 2) | (dist < .3)) * 1.0
        self.p = np.stack([zone * k["still"], zone * k["walk"]])     # [walking 0/1][cell]
        self.area = max(1.0, (zone > 0).sum() * .01)
        self.seen = np.flatnonzero(zone > 0)


def read(sensors, plan, rng, person=None, walking=True, worse=1.0, false=1.0):
    """One simulated reading per sensor: None, True, or a position (radar). worse < 1: sees less than assumed."""
    out = []
    c = None if person is None else int(plan.cell(person))
    for s in sensors:
        z = None
        if c is not None and rng.random() < s.p[int(walking), c] * worse:
            z = person + rng.normal(0, SIGMA / worse, 2) if s.kind == "radar" else True
        elif rng.random() < s.false * false:
            z = plan.centres[rng.choice(s.seen)] if s.kind == "radar" else True
        out.append(z)
    return out
