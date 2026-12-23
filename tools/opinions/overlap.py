"""How much of a real weapon lies inside the box of its person? People's boxes in Open Images V7 (annotations CC BY 4.0).
This decides how much of a find has to lie on a person before it counts as theirs (SecurityEngine.weighLooks)."""
import csv
import io
import urllib.request
from collections import defaultdict

ROOT = "https://storage.googleapis.com/openimages/"
read = lambda url: io.StringIO(urllib.request.urlopen(ROOT + url).read().decode())
name = {r[0]: r[1] for r in csv.reader(read("v5/class-descriptions-boxable.csv"))}
KINDS = {"firearm": {"Rifle", "Shotgun", "Handgun"}, "blade": {"Knife", "Kitchen knife", "Sword", "Dagger"}, "tool": {"Axe", "Hammer", "Baseball bat"}}
PEOPLE = {"Person", "Man", "Woman", "Boy", "Girl"}
for split in ("validation", "test"):
    pics = defaultdict(list)
    for r in csv.DictReader(read(f"v5/{split}-annotations-bbox.csv")):
        n = name[r["LabelName"]]
        if r["IsGroupOf"] != "1" and (n in PEOPLE or any(n in v for v in KINDS.values())):
            pics[r["ImageID"]].append((n, [float(r[k]) for k in ("XMin", "YMin", "XMax", "YMax")]))
    for kind, names in KINDS.items():
        share = []
        for things in pics.values():
            people = [b for n, b in things if n in PEOPLE and b[3] - b[1] > .2]
            for n, a in things:
                if n not in names: continue
                cx, cy, best = (a[0] + a[2]) / 2, (a[1] + a[3]) / 2, -1
                for p in people:                       # the middle of the weapon has to lie in the box or close to it, as before
                    w, h = p[2] - p[0], p[3] - p[1]
                    if p[0] - .2 * w < cx < p[2] + .2 * w and p[1] - .05 * h < cy < p[3] + .05 * h:
                        i = max(0, min(a[2], p[2]) - max(a[0], p[0])) * max(0, min(a[3], p[3]) - max(a[1], p[1]))
                        best = max(best, i / max(1e-9, (a[2] - a[0]) * (a[3] - a[1])))
                if best >= 0: share.append(best)
        print(split, kind, len(share), "at a person;", ", ".join(f"{100 * sum(x < t for x in share) / max(1, len(share)):.1f} % have less than {t} inside" for t in (.1, .25, .4, .5)))
