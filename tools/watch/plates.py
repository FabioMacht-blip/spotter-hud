"""Where is the border between a plate that can be read and one that the app has masked?   plates.py <folder with images/ and labels/ (YOLO)>
Every plate is masked here the way the app does it (PrivacyMask.swift), then both pictures go the way of the live picture (960 points, JPEG 55).
Half of the pictures chooses the border, the other half tells how good it is."""
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server"))
from watchdog import readable, stripes

root, rows = Path(sys.argv[1]), []
rng = np.random.default_rng(4)
for f in sorted((root / "images").rglob("*.jpg")):
    lab = root / "labels" / f.relative_to(root / "images").with_suffix(".txt")
    im = cv2.imread(str(f))
    H, W = im.shape[:2]
    for line in lab.read_text().split("\n"):
        if not line: continue
        c, x, y, w, h = map(float, line.split())
        if c != 0 or w * W < 60: continue
        x0, y0, pw, ph = (x - w / 2) * W, (y - h / 2) * H, w * W, h * H
        # masked: about seven blocks across, a bit larger than the plate, blocks start anywhere
        mx0, my0, mx1, my1 = (int(max(0, v)) for v in (x0 - .08 * pw, y0 - .15 * ph, min(W, x0 + 1.08 * pw), min(H, y0 + 1.15 * ph)))
        b = int(max(8, (mx1 - mx0) / 7)); masked = im.copy()
        for yy in range(my0 - int(rng.integers(b)), my1, b):
            for xx in range(mx0 - int(rng.integers(b)), mx1, b):
                a = (slice(max(my0, yy), min(my1, yy + b)), slice(max(mx0, xx), min(mx1, xx + b)))
                if masked[a].size: masked[a] = masked[a].mean((0, 1))
        got = []
        want = float(rng.uniform(36, 110)) / pw                # as wide as plates are in the live picture
        for p in (im, masked):
            s = cv2.imdecode(cv2.imencode(".jpg", cv2.resize(p, None, fx=min(1, want), fy=min(1, want), interpolation=cv2.INTER_AREA), [1, 55])[1], 1)
            k = s.shape[1] / W
            part = s[int(max(0, y0) * k):int((y0 + ph) * k) + 1, int(max(0, x0) * k):int((x0 + pw) * k) + 1]
            g = cv2.cvtColor(part, cv2.COLOR_BGR2GRAY); got.append((stripes(g), readable(g)))
        rows.append(got); break
print(len(rows), "plates, each open and masked")
X = np.array([[np.r_[1, o[0]], np.r_[1, m[0]]] for o, m in rows]); y = np.tile([1., 0.], (len(rows), 1))
A, B = X[::2].reshape(-1, X.shape[2]), X[1::2]
w, t = np.zeros(X.shape[2]), y[::2].reshape(-1)
for _ in range(30):                                                   # logistic regression, Newton steps, slightly held back
    p = 1 / (1 + np.exp(-A @ w)); w += np.linalg.solve((A * (p * (1 - p))[:, None]).T @ A + np.eye(len(w)) * .5, A.T @ (t - p) - .5 * w)
sa = X[::2, 1] @ w
for wrong in (.005, .01, .02, .05):
    lim = np.quantile(sa, 1 - wrong)
    print(f"{wrong:.1%}: other half: open plates noticed {np.mean(B[:, 0] @ w > lim):.0%}, masked ones wrongly reported {np.mean(B[:, 1] @ w > lim):.1%}")
lim = np.quantile(sa, .99); v = w.copy(); v[0] -= lim
print("READ =", tuple(round(float(x), 3) for x in v))
now = np.array([[o[1] > 0, m[1] > 0] for o, m in rows[1::2]]).mean(0)
print(f"in the watchdog now: open plates noticed {now[0]:.0%}, masked ones wrongly reported {now[1]:.1%}")
