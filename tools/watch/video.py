"""How good is the watchdog on videos in which every person was drawn in by people (MOT17, motchallenge.net, CC BY-NC-SA 3.0)?
  video.py fetch <folder> [scenes]   the pictures it would look at (one every 0.4 s, 960 points, JPEG 55) and the human boxes
  video.py look <folder> <models>     both big models look at them (graphics card)
  video.py score <folder>   what the app showed (shown.json of the workflow "Tracker check", unpacked as yolo26l/mot/<scene>/) against both
Borders are chosen on the scenes of TUNE, the others only tell whether that holds."""
import configparser
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server"))
import watchdog as w

URL, SEQ, TUNE, EVERY = "https://motchallenge.net/data/MOT17.zip", ("02", "04", "05", "09", "10", "11", "13"), ("02", "04", "05", "09"), 6
mode, root = sys.argv[1], Path(sys.argv[2])


def fetch(seq):
    import cv2
    import numpy as np
    from remotezip import RemoteZip
    with RemoteZip(URL) as z:
        base = f"MOT17/train/MOT17-{seq}-FRCNN/"
        ini = configparser.ConfigParser(); ini.read_string(z.read(base + "seqinfo.ini").decode()); i = ini["Sequence"]
        W, H, rate, length = int(i["imWidth"]), int(i["imHeight"]), float(i["frameRate"]), int(i["seqLength"])
        step = max(1, round(rate / 15)); numbers = list(range(1, length + 1, step))[:420]; cw = round(H * 9 / 16)
        gt = [[float(v) for v in l.split(",")[:9]] for l in z.read(base + "gt/gt.txt").decode().split()]
        for c in (.3, .7):
            x0 = int(min(max(c * W - cw / 2, 0), W - cw)); d = root / "mot" / f"{seq}-{c}"; d.mkdir(parents=True, exist_ok=True); real = {}
            for f, n, x, y, bw, bh, use, cls, vis in gt:           # as in tools/mot/detect.py
                a, e, b, g = max(x, x0), min(x + bw, x0 + cw), max(y, 0), min(y + bh, H)
                if e - a < bw * .3 or g - b < bh * .3 or cls not in (1, 2, 7, 8, 12): continue
                r = [(a - x0) / cw, b / H, (e - a) / cw, (g - b) / H]
                real.setdefault(int(f), []).append({"id": int(n), "rect": r, "count": use == 1 and cls == 1 and vis >= .25})
            (d / "real.json").write_text(json.dumps({"rate": rate / step, "frames": [real.get(k, []) for k in numbers]}))
        for n in range(0, len(numbers), EVERY):
            if all((root / "mot" / f"{seq}-{c}" / f"{n:04d}.jpg").exists() for c in (.3, .7)): continue
            img = cv2.imdecode(np.frombuffer(z.read(f"{base}img1/{numbers[n]:06d}.jpg"), np.uint8), 1)
            for c in (.3, .7):
                x0 = int(min(max(c * W - cw / 2, 0), W - cw))
                cv2.imwrite(str(root / "mot" / f"{seq}-{c}" / f"{n:04d}.jpg"), cv2.resize(img[:, x0:x0 + cw], (540, 960), interpolation=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 55])


def look():
    import time
    import cv2
    eyes, t, n = w.Eyes(Path(sys.argv[3])), time.time(), 0
    for d in sorted((root / "mot").iterdir()):
        if (d / "judges.json").exists(): continue
        res = {}
        for f in sorted(d.glob("*.jpg")):
            res[f.stem] = eyes.look(cv2.imread(str(f))); n += 1
        (d / "judges.json").write_text(json.dumps(res)); print(d.name, f"{(time.time() - t) / max(1, n) * 1000:.0f} ms per picture", flush=True)


def score(model="yolo26l", names=None, **change):
    """right, noted, caught, real mistakes: for people the app missed for at least 1.2 s, and boxes on nothing for as long."""
    tot = {"missed": [0, 0, 0, 0], "false": [0, 0, 0, 0]}
    for d in sorted((root / "mot").iterdir()):
        if names and d.name[:2] not in names: continue
        real, judges, shown = json.loads((d / "real.json").read_text()), json.loads((d / "judges.json").read_text()), json.loads((root / model / "mot" / d.name / "shown.json").read_text())
        mem, noted, miss, wrong = w.Memory(**change), [], {}, {}
        for k in range(12, len(shown), EVERY):
            items = [{"kind": x["label"], "label": x["label"], "conf": x["conf"], "sure": True, "box": x["rect"], "id": x["id"]} for x in shown[k]["shown"] if x["label"] == "person"]
            t, people = k / real["rate"], real["frames"][k]
            seen = [[tuple(x) for x in j] for j in judges[f"{k:04d}"]]
            for f in mem.look(w.compare(items, seen, 540, 960), t, None, items, w.backed(items, seen)):
                if f["label"] == "person": noted.append((k - EVERY if f["late"] else k, f))
            for p in people:                                    # what is really wrong, looked at just as often
                if p["count"] and p["rect"][3] * 960 >= w.HIGH and p["rect"][2] * 540 >= w.SIDE:
                    gone = not any(w.touch(i["box"], p["rect"], .3) for i in items)
                    miss.setdefault(p["id"], []).append((k, gone))
            for i in items:
                if i["box"][3] * 960 >= w.HIGH: wrong.setdefault(i["id"], []).append((k, not any(w.touch(i["box"], p["rect"], .3) for p in people)))
        def long(rows):                                        # stretches of three looks or more
            out, run = [], []
            for k, bad in rows + [(1e9, False)]:
                if bad: run.append(k)
                else:
                    if len(run) >= 3: out.append((run[0], run[-1]))
                    run = []
            return out
        M = {n: long(v) for n, v in miss.items()}; X = {n: long(v) for n, v in wrong.items()}
        tot["missed"][3] += sum(map(len, M.values())); tot["false"][3] += sum(map(len, X.values()))
        got = set()
        for k, f in noted:
            if f["kind"] == "missed":
                # Right if somebody is there; people who do not count are there, too. People were drawn whole, also where others hide them,
                # so in a crowd the visible part is enough, as long as the phone does not show this person.
                on = [x["rect"] for x in shown[k]["shown"] if x["label"] == "person"]
                hit = [p["id"] for p in real["frames"][k] if w.overlap(p["rect"], f["box"]) >= .5 or
                       w.inside(f["box"], p["rect"]) > .8 and not any(w.overlap(p["rect"], b) >= .4 for b in on)]
                tot["missed"][1] += 1; tot["missed"][0] += bool(hit)
                got |= {(n, s) for n in hit for s in M.get(n, []) if s[0] <= k <= s[1]}
            elif f["kind"] == "false":
                ok = not any(w.touch(f["box"], p["rect"], .3) for p in real["frames"][k])
                tot["false"][1] += 1; tot["false"][0] += ok; tot["false"][2] += ok
        tot["missed"][2] += len(got)
    return tot


if mode == "fetch":
    import urllib3.util.connection as net
    net.HAS_IPV6 = False                    # the server's address of the new kind does not answer
    with ThreadPoolExecutor(7) as ex: list(ex.map(fetch, sys.argv[3:] or SEQ))
elif mode == "look":
    look()
else:
    say = lambda n, r: print(f"{n:32}" + " | ".join(f"{k}: right {v[0]}/{v[1]} ({v[0] / max(1, v[1]):.0%}), caught {v[2]}/{v[3]} ({v[2] / max(1, v[3]):.0%})" for k, v in r.items()), flush=True)
    for m in ("yolo26l", "yolo26s"):
        say(m + " chosen on", score(m, TUNE)); say(m + " only checked", score(m, set(SEQ) - set(TUNE)))
