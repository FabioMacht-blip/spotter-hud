"""Distances against the laser measurements of KITTI (Geiger et al. 2012, CC BY-NC-SA 3.0): only the label files (5 MB).
Every box gets the error a detector makes (3 % of its size); the camera height (1.65 m there) must be found by itself.
Usage: kitti.py <range program>"""
import io, math, random, subprocess, sys, urllib.request, zipfile
import numpy as np
URL = "https://s3.eu-central-1.amazonaws.com/avg-kitti/data_object_label_2.zip"
z = zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(URL).read()))
W, H, F = 1242, 375, 721.5
name = {"Car": "car", "Truck": "truck", "Pedestrian": "person"}     # vans count as car or truck, cyclists are boxed with the rider: left out
rnd, rows, truth = random.Random(1), [], []
for i, f in enumerate(sorted(n for n in z.namelist() if n.endswith(".txt"))):
    for k, l in enumerate(z.read(f).decode().splitlines()):
        p = l.split()
        if p[0] not in name:
            continue
        cut, hidden = float(p[1]), int(p[2])
        x0, y0, x1, y1 = map(float, p[4:8])
        # The nearest corner of the 3D box: that is the side the camera sees, and what counts for a distance.
        wide, long, turn = float(p[9]), float(p[10]), float(p[14])
        dist = float(p[13]) - (abs(math.sin(turn)) * long + abs(math.cos(turn)) * wide) / 2
        if cut > .05 or hidden > 1 or dist < 3 or dist > 70 or y1 > 370:
            continue
        w, h = x1 - x0, y1 - y0
        x0, x1 = x0 + rnd.gauss(0, .03) * w, x1 + rnd.gauss(0, .03) * w
        y0, y1 = y0 + rnd.gauss(0, .03) * h, y1 + rnd.gauss(0, .03) * h
        # Pictures come from many drives; one second apart is as if one drive were watched for hours.
        rows.append(f"{i} {i * 100 + k} {name[p[0]]} {x0 / W} {(y0 + 187.5 - 172.85) / H} {(x1 - x0) / W} {(y1 - y0) / H} 1")
        truth.append((name[p[0]], dist, hidden))
out = subprocess.run([sys.argv[1], str(W), str(H), str(F), "0"], input="\n".join(rows), capture_output=True, text=True, check=True).stdout
v = np.array([[float(x) for x in l.split()] for l in out.splitlines()])
t = np.array([x[1] for x in truth]); kind = np.array([x[0] for x in truth])
print(f"{len(t)} objects; camera height found: {np.median(v[v[:, 3] > 0, 3]):.2f} m (real 1.65)")
print(f"{'':22s}{'number':>8s}{'size only':>20s}{'app':>20s}{'within 2 sd':>14s}")
print(f"{'':22s}{'':>8s}{'median   90 %':>20s}{'median   90 %':>20s}")
for k in ("person", "car", "truck"):
    for lo, hi in ((3, 15), (15, 30), (30, 70)):
        s = (kind == k) & (t >= lo) & (t < hi) & (v[:, 1] > 0)
        if s.sum() < 30:
            continue
        a, b = np.abs(v[s, 0] - t[s]) / t[s] * 100, np.abs(v[s, 1] - t[s]) / t[s] * 100
        ok = np.mean(np.abs(v[s, 1] - t[s]) < 2 * v[s, 2]) * 100
        print(f"{k + f' {lo}-{hi} m':22s}{s.sum():8d}{np.median(a):12.1f}{np.percentile(a, 90):8.1f}{np.median(b):12.1f}{np.percentile(b, 90):8.1f}{ok:13.0f}%")
