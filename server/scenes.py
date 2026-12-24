"""Where does the picture of a recording change its scene from one moment to the next? Somebody who films a film has a cut every few seconds,
and a frame that is followed across a cut ends up on something else. Used by the review place (review.py) only, on this PC."""
import io

import numpy as np

try:
    from PIL import Image
except ImportError:         # without it nothing is known about cuts, everything else works
    Image = None

W, H, COLS, ROWS = 54, 96, 6, 12            # the small grey picture, and the parts it is judged in
FAR = (6, 9)                                # so many points the phone may have moved between two pictures
LEAST, TIMES = 14, 2.5                      # a part is new if it differs by so much, and so many times more than it usually does


def grey(jpeg: bytes, w: int = W, h: int = H) -> np.ndarray:
    im = Image.open(io.BytesIO(jpeg))
    im.draft("L", (w, h))
    return np.asarray(im.convert("L").resize((w, h), Image.BOX), np.float32)


def change(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """How much every part of b differs from a, after the movement of the phone has been taken out."""
    best = (1e9, 0, 0)
    for sy in range(-FAR[1], FAR[1] + 1):
        for sx in range(-FAR[0], FAR[0] + 1):
            d = np.abs(b[max(0, sy):H + min(0, sy):2, max(0, sx):W + min(0, sx):2] - a[max(0, -sy):H - max(0, sy):2, max(0, -sx):W - max(0, sx):2]).mean()
            if d < best[0]:
                best = (d, sx, sy)
    _, sx, sy = best
    d = np.full((H, W), np.nan, np.float32)
    d[max(0, sy):H + min(0, sy), max(0, sx):W + min(0, sx)] = np.abs(b[max(0, sy):H + min(0, sy), max(0, sx):W + min(0, sx)] - a[max(0, -sy):H - max(0, sy), max(0, -sx):W - max(0, sx)])
    d = np.where(np.isnan(d), np.nanmean(d), d).reshape(ROWS, H // ROWS, COLS, W // COLS).mean((1, 3))
    e = np.pad(d, 1, mode="edge")           # with its neighbours: a single part is easily wrong
    return sum(e[y:y + ROWS, x:x + COLS] for y in range(3) for x in range(3)) / 9


def cuts(jpegs: list[bytes]) -> dict[str, list[int]]:
    """{picture: parts that show another scene than in the picture before}; the parts are counted row by row."""
    if Image is None or len(jpegs) < 5:
        return {}
    small = [grey(j) for j in jpegs]
    d = np.stack([change(a, b) for a, b in zip(small, small[1:])])
    new = d > np.maximum(LEAST, TIMES * np.median(d, 0))
    return {str(k + 1): [int(i) for i in np.flatnonzero(n)] for k, n in enumerate(new) if n.sum() >= 4}


def cut(found: dict, k: int, box: list[float]) -> bool:
    """Does another scene begin with picture k where this box is?"""
    new = set(found.get(str(k)) or ())
    if not new:
        return False
    x, y, w, h = box
    here = [r * COLS + c for r in range(ROWS) for c in range(COLS) if x - .5 / COLS < (c + .5) / COLS < x + w + .5 / COLS and y - .5 / ROWS < (r + .5) / ROWS < y + h + .5 / ROWS]
    return bool(here) and sum(i in new for i in here) * 2 >= len(here)


def again(a: bytes, box: list[float], b: bytes) -> tuple[float, list[float]]:
    """Is what is in the box of picture a still at nearly the same place in b? (how alike, -1 to 1, and where)"""
    n, (x, y, w, h) = 20, box
    def patch(im, x, y, w, h, size):
        return np.asarray(im.transform((size, size), Image.EXTENT, (x * im.width, y * im.height, (x + w) * im.width, (y + h) * im.height), Image.BILINEAR), np.float32)
    ims = [Image.open(io.BytesIO(j)) for j in (a, b)]
    for im in ims:
        im.draft("L", (180, 320))
    p, q = [im.convert("L") for im in ims]
    one = patch(p, x, y, w, h, n)
    one = one - one.mean()
    if one.std() < 6:                       # nothing to recognise in it
        return 0., box
    wide, best = patch(q, x - w / 2, y - h / 2, 2 * w, 2 * h, 2 * n), (-1., box)
    for j in range(0, n + 1, 1):
        for i in range(0, n + 1, 1):
            two = wide[j:j + n, i:i + n]
            two = two - two.mean()
            v = float((one * two).sum() / (np.sqrt((one ** 2).sum() * (two ** 2).sum()) + 1e-6))
            if v > best[0]:
                best = (v, [x + (i / n - .5) * w, y + (j / n - .5) * h, w, h])
    return best
