"""Makes a good photo look like a frame of a phone video: shaken, out of focus, far away, dark, grainy, or filmed from a screen.
For roads also: fog, lights that glare, and vehicles smeared because they drive (`road`: where they are in the picture).
The free pictures for learning and checking are nearly all sharp photos, the pictures the app gets are not.
Try it: rough.py <picture> <out.jpg>"""
import io
import random
import sys

import numpy as np
from PIL import Image, ImageFilter


def outside(im, seed, moving):
    """What happens on a road before any camera shakes. moving: boxes (x, y, w, h from 0 to 1) of the vehicles."""
    r = random.Random(f"{seed} road")
    W, H = im.size; unit = max(W, H) / 800
    a = np.asarray(im, np.float32).copy()
    for x, y, w, h in moving if r.random() < .5 else ():
        x0, y0, x1, y1 = int(max(0, x) * W), int(max(0, y) * H), int(min(1, x + w) * W), int(min(1, y + h) * H)
        if x1 - x0 < 8 or y1 - y0 < 8:
            continue
        far, tilt = r.uniform(.04, .16) * (x1 - x0), r.uniform(-.3, .3)               # it drives a part of its own length, mostly sideways
        steps = np.linspace(-far / 2, far / 2, min(15, max(3, int(far) + 1)))
        part = np.mean([a[np.clip(np.arange(y0, y1) + round(k * tilt), 0, H - 1)][:, np.clip(np.arange(x0, x1) + round(k), 0, W - 1)] for k in steps], axis=0)
        soft = lambda n: np.clip(np.minimum(np.arange(n), np.arange(n)[::-1]) / max(1, .08 * n), 0, 1)
        m = np.minimum(soft(y1 - y0)[:, None], soft(x1 - x0)[None])[..., None]        # no hard edge, or the model would learn the edge
        a[y0:y1, x0:x1] = a[y0:y1, x0:x1] * (1 - m) + part * m
    if r.random() < .35:                                                              # what is bright already glares
        glow = Image.fromarray(np.where(a.max(2, keepdims=True) > 225, a, 0).astype(np.uint8)).resize((max(1, W // 4), max(1, H // 4)), Image.BOX)
        glow = np.asarray(glow.filter(ImageFilter.GaussianBlur(r.uniform(2, 6) * unit)).resize((W, H), Image.BILINEAR), np.float32) * r.uniform(1, 2)
        a = 255 - (255 - a) * (255 - np.clip(glow, 0, 255)) / 255
    if r.random() < .4:                                                               # fog or spray: thicker further away, which is further up
        thick = r.uniform(.3, .8)
        m = np.linspace(thick, thick * r.uniform(.3, 1), H, dtype=np.float32)[:, None, None]
        a = a * (1 - m) + r.uniform(120, 215) * m
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


def rough(im, seed, road=None):
    r = random.Random(seed)
    im = im.convert("RGB"); W, H = im.size; unit = max(W, H) / 800                    # so that small and big pictures suffer alike
    if road is not None: im = outside(im, seed, road)
    if r.random() < .5:                                                               # far away or strongly enlarged
        k = r.uniform(.3, .8); im = im.resize((max(8, int(W * k)), max(8, int(H * k))), Image.BILINEAR).resize((W, H), Image.BICUBIC)
    if r.random() < .3:
        im = im.filter(ImageFilter.GaussianBlur(r.uniform(.8, 2.5) * unit))
    a = np.asarray(im, np.float32)
    if r.random() < .6:                                                               # the hand moves while the picture is taken
        n, w = max(2, int(r.uniform(3, 14) * unit)), r.uniform(0, np.pi)
        a = np.mean([np.roll(a, (round(np.sin(w) * k), round(np.cos(w) * k)), (0, 1)) for k in range(-(n // 2), n - n // 2)], axis=0)
    if r.random() < .3:                                                               # filmed from a screen: fine stripes, washed out, a tint
        y, x = np.mgrid[0:H, 0:W]; w, p = r.uniform(0, np.pi), r.uniform(2.5, 9) * unit
        a = a * (1 + r.uniform(.03, .12) * np.sin(2 * np.pi * (x * np.cos(w) + y * np.sin(w)) / p)[..., None])
        a = (a * r.uniform(.7, .95) + r.uniform(5, 35)) * np.array([r.uniform(.9, 1.1) for _ in range(3)])
    a = 255 * (np.clip(a, 0, 255) / 255) ** r.uniform(.6, 1.7)
    a = a + np.random.default_rng(r.randrange(1 << 30)).normal(0, r.uniform(0, 9), a.shape)
    out = io.BytesIO(); Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).save(out, "JPEG", quality=r.randint(35, 85))
    return Image.open(out).convert("RGB")


if __name__ == "__main__":
    rough(Image.open(sys.argv[1]), 1).save(sys.argv[2])
