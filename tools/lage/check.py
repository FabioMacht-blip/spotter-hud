"""Compares the app's grid references with the mgrs package on random places. Usage: check.py <program>"""
import random, subprocess, sys
import mgrs
m, r = mgrs.MGRS(), random.Random(3)
pts = [(r.uniform(-79, 83), r.uniform(-179.9, 179.9)) for _ in range(3000)] + [(r.uniform(47, 55), r.uniform(6, 15)) for _ in range(2000)]
out = subprocess.run([sys.argv[1], "grid"], input="\n".join(f"{a} {b}" for a, b in pts), capture_output=True, text=True, check=True).stdout.split("\n")
wrong = []
for (a, b), got in zip(pts, out):
    want = m.toMGRS(a, b, MGRSPrecision=5)
    want = want.decode() if isinstance(want, bytes) else want
    want = want.zfill(15)
    g, w = got.replace(" ", ""), want[:5] + want[5:9] + want[10:14]
    if g[:5] != w[:5] or abs(int(g[5:9]) - int(w[5:9])) > 1 or abs(int(g[9:]) - int(w[9:])) > 1:
        wrong.append((a, b, got, want))
print(f"{len(pts)} places, {len(wrong)} differ", *wrong[:8], sep="\n")
sys.exit(1 if wrong else 0)
