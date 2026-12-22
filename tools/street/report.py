"""Street test, step 3: compares what the app would show with the referee model and draws overview pictures.

The referee is a bigger model, not the truth: read the numbers as a comparison between versions of the app.
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

from PIL import Image, ImageDraw

VEH, TWO = {"car", "truck", "bus"}, {"motorcycle", "bicycle"}
COUNT = VEH | TWO | {"person", "traffic light"}


def group(l):
    return "vehicle" if l in VEH else "two-wheeler" if l in TWO else l


def iou(a, b):
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]); h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    return 0 if w <= 0 or h <= 0 else w * h / (a[2] * a[3] + b[2] * b[3] - w * h)


total = defaultdict(lambda: [0, 0, 0, 0])
for d in sorted(p for p in Path(sys.argv[1]).iterdir() if (p / "out.json").exists()):
    src, res = json.loads((d / "in.json").read_text()), json.loads((d / "out.json").read_text())
    st, life, odd_true, odd_all, sheet = defaultdict(lambda: [0, 0, 0, 0]), defaultdict(int), 0, 0, []
    for i, (f, r) in enumerate(zip(src["frames"], res)):
        for s in r["shown"]:
            life[s["id"]] += 1
        if "ref" not in f or i < 16:
            continue
        ref = [x for x in f["ref"] if x["label"] in COUNT]
        used, bad = set(), []
        for x in ref:                           # found? only what the referee is sure of and what is not tiny
            if x["conf"] < .5 or x["rect"][3] < .03:
                continue
            g = group(x["label"])
            st[g][1] += 1
            st[g][0] += any(group(s["label"]) == g and iou(s["rect"], x["rect"]) >= .5 for s in r["shown"])
        for s in r["shown"]:                    # wrong? the referee sees nothing like it, not even weakly
            if s["label"] not in COUNT:
                continue
            g = group(s["label"])
            st[g][3] += 1
            if not any(group(x["label"]) == g and iou(s["rect"], x["rect"]) >= .4 for x in ref):
                st[g][2] += 1
                bad.append(s["id"])
        for o in r["odd"]:
            odd_all += 1
            odd_true += any(group(x["label"]) == group(o["label"]) and x["conf"] >= .5 and iou(o["rect"], x["rect"]) >= .5 for x in ref)
        im = Image.open(d / f"{i:04d}.jpg"); dr = ImageDraw.Draw(im)
        def box(b, c, text=None, width=2):
            x, y, w, h = b[0] * 360, b[1] * 640, b[2] * 360, b[3] * 640
            dr.rectangle([x, y, x + w, y + h], outline=c, width=width)
            if text: dr.text((x + 2, max(0, y - 11)), text, fill=c)
        for x in ref:
            if x["conf"] >= .5 and x["rect"][3] >= .03: box(x["rect"], "white", width=1)
        for s in r["shown"]: box(s["rect"], "red" if s["id"] in bad else "lime", s["label"])
        for o in r["odd"]: box(o["rect"], "yellow", "odd " + o["label"])
        sheet.append((len(bad), im))
    print(f"\n{d.name}  ({src['license']}, {src['url']})")
    for g, v in sorted(st.items()):
        for j in range(4): total[g][j] += v[j]
        print(f"   {g:14s} found {v[0]:4d}/{v[1]:<4d} = {100 * v[0] / max(1, v[1]):5.1f} %    wrong {v[2]:4d}/{v[3]:<4d} = {100 * v[2] / max(1, v[3]):5.1f} %")
    print(f"   objects shown {len(life)}, shorter than 1 s: {sum(1 for n in life.values() if n < 15)};  hidden by shape rules: {odd_all}, of these real: {odd_true}")
    if sheet:
        pick = [sheet[j * (len(sheet) - 1) // 5][1] for j in range(6)]
        big = Image.new("RGB", (360 * 6, 640))
        for j, im in enumerate(pick): big.paste(im, (360 * j, 0))
        big.save(Path(sys.argv[1]) / f"{d.name}.jpg", quality=85)
print("\nALL VIDEOS")
for g, v in sorted(total.items()):
    print(f"   {g:14s} found {100 * v[0] / max(1, v[1]):5.1f} % of {v[1]}    wrong {100 * v[2] / max(1, v[3]):5.1f} % of {v[3]}")
