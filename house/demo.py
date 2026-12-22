"""Writes out/demo.html: a made-up break-in in the example house, seen by the tracker. Open it in a browser.

Usage: demo.py [plan.json]
"""
import json
import sys
from pathlib import Path

import numpy as np

from evaluate import Night, kit, learned
from people import walk
from plan import Plan
from sensors import DT, read
from tracker import HouseTracker

plan = Plan(sys.argv[1]) if len(sys.argv) > 1 else Plan()
sensors, rng = kit(plan), np.random.default_rng(21)
t = HouseTracker(plan, sensors, seed=4, normal=learned(plan, sensors, "worse", 1, 2))
night = Night(plan, sensors, "worse", 5)
xy, mov = walk(plan, rng, 75, "Terrassentür")
frames = []
for k in range(int(8 / DT) + len(xy)):
    i = k - int(8 / DT)
    z = night.step() if i < 0 else read(sensors, plan, rng, xy[i], mov[i], .7, 3)
    s = t.step(z)
    some = rng.choice(t.n, 160, p=t.w)
    frames.append({"true": None if i < 0 else xy[i].round(2).tolist(), "xy": s["xy"].round(2).tolist(), "level": s["level"],
                   "evidence": round(s["evidence"], 1), "rooms": s["rooms"].round(2).tolist(), "cloud": t.xy[some].round(2).tolist(),
                   "on": [j for j, v in enumerate(z) if v is not None]})
data = {"size": plan.data["size"], "rooms": plan.data["rooms"], "doors": plan.doors, "entrances": plan.entrances, "dt": DT, "red": round(t.red, 1),
        "yellow": round(t.yellow, 1), "sensors": [{"name": s.name, "kind": s.kind, "pos": s.pos.tolist()} for s in sensors], "frames": frames}
out = Path(__file__).with_name("out")
out.mkdir(exist_ok=True)
page = Path(__file__).with_name("view.html").read_text(encoding="utf-8").replace("/*DATA*/null", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))
(out / "demo.html").write_text(page, encoding="utf-8")
print(out / "demo.html")
