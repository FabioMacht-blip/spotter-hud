"""Training pictures for the app's own weapon finder from the *train* part of Open Images V7 (annotations CC BY 4.0,
pictures CC BY 2.0). Its validation and test parts stay untouched: they are used to compare models (crops.py).
Goes through the official list twice instead of loading one class after the other, which took hours.
Every picture is used whole, and people with something in their hands also cut out the way the app looks at them.
Usage: data.py <out> <scale, 1 = everything>"""
import csv, io, json, random, subprocess, sys, urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from PIL import Image
from crops import roi

# Look-alikes are classes of their own, so the model learns the difference instead of only "not a weapon".
CLASSES = {
    "firearm": ["Handgun", "Rifle", "Shotgun"], "knife": ["Knife", "Kitchen knife", "Dagger", "Sword"], "axe": ["Axe"],
    "bat": ["Baseball bat"], "scissors": ["Scissors"], "phone": ["Mobile phone"], "camera": ["Camera"], "tripod": ["Tripod"],
    "umbrella": ["Umbrella"], "instrument": ["Guitar", "Violin", "Flute"], "tool": ["Drill (Tool)", "Hammer", "Screwdriver", "Wrench", "Flashlight"],
    "stick": ["Crutch", "Ski", "Tennis racket"], "small": ["Remote control", "Microphone", "Hair dryer", "Binoculars"]}
NAMES = list(CLASSES)
OF = {c: i for i, v in enumerate(CLASSES.values()) for c in v}
UNCLEAR = {"Weapon", "Cannon", "Bow and arrow", "Chainsaw", "Tank", "Missile"}
PEOPLE = {"Person", "Man", "Woman", "Boy", "Girl"}
MANY = {"Handgun": 2500, "Rifle": 3000, "Shotgun": 1500, "Knife": 500, "Kitchen knife": 300, "Dagger": 300, "Sword": 400, "Axe": 400}
LIST = "https://storage.googleapis.com/openimages/v6/oidv6-train-annotations-bbox.csv"
WORDS = "https://storage.googleapis.com/openimages/v5/class-descriptions-boxable.csv"
PICTURE = "https://open-images-dataset.s3.amazonaws.com/train/{}.jpg"


def main(out, scale):
    out, table = Path(out), Path("boxes.csv")
    if not table.exists():
        subprocess.run(["curl", "-sSf", "--retry", "3", "-o", "boxes.tmp", LIST], check=True)
        Path("boxes.tmp").rename(table)
    word = {r[0]: r[1] for r in csv.reader(io.StringIO(urllib.request.urlopen(WORDS).read().decode()))}
    code = {v: k for k, v in word.items()}
    missing = [c for c in OF if c not in code]
    assert not missing, missing
    want = {code[c]: c for c in OF}
    have = defaultdict(set)                                    # class → pictures that show a real one
    people = set()
    with table.open() as f:
        next(f)
        for l in f:
            p = l.split(",", 12)
            if p[2] in want:
                if p[11] != "1": have[want[p[2]]].add(p[0])    # no drawings and toys
            elif len(people) < 200000 and word.get(p[2]) in PEOPLE:
                people.add(p[0])
    rnd, chosen = random.Random(7), set()
    for c in OF:
        ids = sorted(have[c]); rnd.shuffle(ids)
        chosen.update(ids[:int(MANY.get(c, 260) * scale) + 3])
    armed = set().union(*have.values())
    empty = sorted(people - armed); rnd.shuffle(empty)
    chosen.update(empty[:int(1500 * scale) + 3])               # people with nothing special in their hands
    boxes = defaultdict(list)
    with table.open() as f:
        next(f)
        for l in f:
            if l[:16] in chosen:
                p = l.split(",", 12)
                boxes[p[0]].append((word.get(p[2], ""), float(p[4]), float(p[6]), float(p[5]) - float(p[4]), float(p[7]) - float(p[6]), p[11] == "1"))
    for s in ("train", "val"):
        (out / "images" / s).mkdir(parents=True, exist_ok=True); (out / "labels" / s).mkdir(parents=True, exist_ok=True)

    def one(i):
        b = boxes[i]
        if any(x[0] in UNCLEAR for x in b) and not any(OF.get(x[0]) == 0 for x in b): return []
        if any(OF.get(x[0]) == 0 and x[5] for x in b): return []
        for _ in range(3):
            try:
                im = Image.open(io.BytesIO(urllib.request.urlopen(PICTURE.format(i), timeout=20).read())).convert("RGB"); break
            except Exception: im = None
        if im is None: return []
        part = "val" if int(i[:6], 16) % 14 == 0 else "train"
        things = [(OF[x[0]], *x[1:5]) for x in b if x[0] in OF]

        def save(name, pic, items):
            lines = [f"{c} {x + w / 2:.5f} {y + h / 2:.5f} {w:.5f} {h:.5f}" for c, x, y, w, h in items]
            pic.save(out / "images" / part / f"{name}.jpg", quality=90)
            (out / "labels" / part / f"{name}.txt").write_text("\n".join(lines))
            return [(part, [int(l.split()[0]) for l in lines])]
        W, H = im.size
        whole = im.copy(); whole.thumbnail((640, 640))
        res = save(i, whole, things)
        big = sorted((x for x in b if x[0] in PEOPLE and x[4] * H >= 110), key=lambda x: -x[3] * x[4])[:2]
        for k, p in enumerate(big):
            x, y, w, h = roi(p[1:5], W, H)
            inside = []
            for c, a, d, bw, bh in things:
                x0, y0, x1, y1 = max(a, x), max(d, y), min(a + bw, x + w), min(d + bh, y + h)
                if x1 > x0 and y1 > y0 and (x1 - x0) * (y1 - y0) > .4 * bw * bh:
                    inside.append((c, (x0 - x) / w, (y0 - y) / h, (x1 - x0) / w, (y1 - y0) / h))
            if things and not inside: continue                  # its owner is somebody else
            res += save(f"{i}-{k}", im.crop((int(x * W), int(y * H), int((x + w) * W), int((y + h) * H))).resize((448, 800), Image.BILINEAR), inside)
        return res
    count = Counter()
    with ThreadPoolExecutor(48) as pool:
        for r in pool.map(one, sorted(chosen)):
            for part, cs in r:
                count[part] += 1; count.update(NAMES[c] for c in cs)
    (out / "data.yaml").write_text(json.dumps({"path": str(out.resolve()), "train": "images/train", "val": "images/val", "names": dict(enumerate(NAMES))}))
    print("in the list:", {c: len(have[c]) for c in OF})
    print(len(chosen), "pictures chosen;", dict(count)); assert count["firearm"] > 20 * min(1, scale) and count["val"]


if __name__ == "__main__":
    main(sys.argv[1], float(sys.argv[2]))
