"""What a specialist is doing right now, as pictures for the page "Agents" of the control room (server/crew.py).

With the setting SHOW=<folder> the training (night.py) leaves a "moment" there again and again, <folder>/<subject>.json: the picture it is
busy with, what people have marked in it, what the model finds, and which details of the picture made it decide that way. As long as
somebody has the page open (it touches <folder>/watched) every few seconds, otherwise once a minute. Every few minutes one is kept in
<folder>/<subject>/, so that the page can show the day again; those go when the same specialist starts the next time.

- It must not slow the training down: finding out what the model looks at happens beside it, on the processor, with a copy of the model.
  The graphics card is only asked for one picture, and once a minute for the newest state of the model.
- It must not take the training's memory: the first look sets 1.8 GB aside for good (1.4 of them the library for large products of
  matrices). With less than NEED left on the PC there are pictures, but not what the model looks at.
- It must not change the training: no random numbers from the shared generators, nothing written into the model or the pictures.
- It must never stop a training: whatever goes wrong in here is noted, and after three times there are only words and no more pictures.
- In pictures for the finders of faces and plates, the faces and plates are masked. That is what these two are for.

"What it looks at" is LayerCAM (Jiang and others 2021, doi.org/10.1109/TIP.2021.3089943): calculates back from the decision which places
in the picture spoke for it. It explains one decision, it does not prove that the model will always look there.
"""
import base64
import copy
import ctypes
import io
import json
import os
import random
import threading
import time
from pathlib import Path

import numpy as np
import torch
from PIL import Image

WIDE, LAYER = 720, 6                        # points of a picture on the page; the layer whose view is shown (16 points of the picture per value)
WATCHED, ALONE, KEPT, MOST = 3, 60, 240, 60  # seconds between two moments with and without somebody watching, and between two kept ones; how many are kept
THREADS = 3                                 # of the processor
NEED = 6                                    # GB


def overlap(a, b):
    w, h = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]), min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    i = max(0, w) * max(0, h)
    return i / max(1e-9, a[2] * a[3] + b[2] * b[3] - i)


def spare():
    """GB of memory that the PC can still hand out to programs."""
    if os.name != "nt": return 99
    d = (ctypes.c_ulonglong * 8)()
    ctypes.cast(d, ctypes.POINTER(ctypes.c_ulong))[0] = ctypes.sizeof(d)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(d)
    return d[4] / 2 ** 30


class Eye:
    """A copy of the model on the processor that also tells why."""

    def __init__(self, net):
        net = copy.deepcopy(getattr(net, "student_model", net))
        self.net = net.cpu().float().eval()
        for p in self.net.parameters():
            p.requires_grad_(False)

    def learn(self, net):
        """Takes over what the model has learned since."""
        self.net.load_state_dict({k: v.detach().to("cpu", torch.float32 if v.is_floating_point() else v.dtype) for k, v in getattr(net, "student_model", net).state_dict().items()})

    def look(self, pic, kinds):
        """Finds [(class, how sure, box)] and the places that spoke for them, {w, h, v: 0…99}. kinds: the classes that count."""
        from ultralytics.utils.nms import non_max_suppression
        small = pic.copy(); small.thumbnail((640, 640), Image.BILINEAR)
        W, H = small.size
        x = np.full((640, 640, 3), 114, np.uint8)          # always the same shape: for every new one the library sets memory aside
        x[:H, :W] = np.asarray(small)
        x = torch.from_numpy(x.transpose(2, 0, 1).copy())[None].float() / 255
        seen = []

        def from_here(module, given, out):  # calculating back ends at this layer; doing it for the whole model would take 1.5 GB more
            seen.append(out.detach().requires_grad_(True))
            return seen[0]
        hook = self.net.model[LAYER].register_forward_hook(from_here)
        try:
            with torch.enable_grad():
                out, raw = self.net(x)
                said = raw.get("one2many", raw)["scores"][0][list(kinds)]
                sure = said.sigmoid()
                top = float(sure.detach().max())
                (said * sure.detach())[sure > .25 if top > .25 else sure >= .5 * top].sum().backward()
        finally:
            hook.remove()
        finds = [(int(c), float(q), (x0 / W, y0 / H, (x1 - x0) / W, (y1 - y0) / H)) for x0, y0, x1, y1, q, c in non_max_suppression(out.detach(), .25, .5)[0].tolist()]
        a, step = seen[0], x.shape[2] // seen[0].shape[2]
        a = (a.grad.clamp(min=0) * a.detach()).clamp(min=0).sum(1)[0].numpy()[:-(-H // step), :-(-W // step)]
        # Every find has its own brightest place, or one would outshine all the others.
        h, w = a.shape
        light = a / (np.percentile(a, 99.7) + 1e-9)
        for c, _, (bx, by, bw, bh) in finds:
            if c in kinds:
                at = np.s_[max(0, int(by * h)):int(np.ceil((by + bh) * h)), max(0, int(bx * w)):int(np.ceil((bx + bw) * w))]
                if a[at].size: light[at] = np.maximum(light[at], a[at] / (np.percentile(a[at], 98) + 1e-9))
        light = np.clip(light, 0, 1) * min(1, top / .25) ** .5          # hardly any suspicion: hardly any light
        return finds, {"w": w, "h": h, "v": (light * 99).round().astype(int).flatten().tolist()}


class Show:
    def __init__(self, folder, subject, names, kind, trial=False):
        """names: of the classes; kind: class -> the target it belongs to, only for those that count."""
        self.on = self.pictures = bool(folder)
        self.names, self.kind, self.cover, self.subject = names, kind, subject in ("faces", "plates"), subject
        self.now = {"subject": subject, "trial": trial, "began": time.time(), "t": 0, "seen": 0, "step": "start", "text": "Fängt an", "n": 0, "of": 0, "log": [], "facts": {}, "marks": {}, "views": []}
        self.lock, self.wake, self.job, self.errors = threading.RLock(), threading.Event(), None, 0
        self.last = self.kept = self.fresh = self.spent = self.cost = 0.
        self.shown = 0
        self.eyes, self.sample, self.dice = {}, None, random.Random(7)
        if not self.on:
            return
        self.folder, self.pace = Path(folder), (1, 1, 4) if trial else (WATCHED, ALONE, KEPT)
        try:
            (self.folder / subject).mkdir(parents=True, exist_ok=True)
            for f in (self.folder / subject).glob("*.json"):
                f.unlink()
        except OSError as e:
            self.fail(e)
        threading.Thread(target=self.work, name="show", daemon=True).start()

    def fail(self, e):
        self.errors += 1
        print(f"show: {type(e).__name__}: {e}", flush=True)
        if self.errors >= 3: self.pictures = False

    # words and numbers ---------------------------------------------------------------
    def step(self, step, text, of=0):
        """A new part of the work begins."""
        if not self.on: return
        with self.lock:
            self.now.update(step=step, text=text, n=0, of=of)
            self.now.pop("round", None); self.now.pop("rounds", None)
            self.now["log"].append([round(time.time()), text])
            self.kept = 0                   # the first picture of every part is kept
        self.write()

    def count(self, n=1):
        with self.lock: self.now["n"] += n

    def facts(self, **numbers):
        with self.lock: self.now["facts"].update(numbers)

    def hold(self, why=""):
        """Rests, or goes on again."""
        if not self.on: return
        with self.lock: self.now["rests"] = why
        self.write()

    def write(self, keep=False):
        with self.lock:
            self.now["t"] = time.time()
            text = json.dumps(self.now)
            files = [self.folder / f"{self.subject}.json"] + ([self.folder / self.subject / f"{round(self.now['seen'])}.json"] if keep else [])
            for f in files:
                new = f.with_suffix(".new")
                for _ in range(5):
                    try:
                        new.write_text(text); os.replace(new, f)
                        break
                    except OSError:         # somebody is reading it at this moment
                        time.sleep(.02)
            if keep:
                for f in sorted((self.folder / self.subject).glob("*.json"))[:-MOST]:
                    f.unlink(missing_ok=True)

    # pictures --------------------------------------------------------------------------
    def due(self):
        """Is it time for a new picture?"""
        t = time.time()
        if not self.pictures or self.job or t - self.last < self.pace[0]: return False
        if t - self.last >= self.pace[1]: return True
        try:
            return t - (self.folder / "watched").stat().st_mtime < 20
        except OSError:
            return False

    def eye(self, name, net):
        """From now on this model is looked at; "old" stays beside the others, for comparing."""
        if not self.pictures: return
        if not self.eyes and spare() < NEED:
            print(f"show: only {spare():.1f} GB of memory left, so no view of what the model looks at", flush=True)
            return
        try:
            self.eyes = {k: v for k, v in self.eyes.items() if k == "old"}
            self.eyes[name] = Eye(net)
        except Exception as e:
            self.fail(e)

    def put(self, *views):
        """views: {pic: file or picture, real: [[class, x, y, w, h]], finds: [(class, sure, box)] or None = ask the eye, eye, title, all: is everything marked}"""
        with self.lock:
            if self.job: return
            self.last, self.job = time.time(), (views, [self.now["step"], self.now["text"]])
        self.wake.set()

    def work(self):
        torch.set_num_threads(THREADS)      # counts for this thread
        while True:
            self.wake.wait(); self.wake.clear()
            try:
                views, part = self.job
                views = [self.view(**v) for v in views]
                with self.lock:             # the work may have gone on meanwhile: the picture belongs to the part it comes from
                    self.now["views"], self.now["part"], self.now["seen"] = views, part, time.time()
                    keep = time.time() - self.kept >= self.pace[2]
                    if keep and part[1] == self.now["text"]: self.kept = time.time()
                self.write(keep)
            except Exception as e:
                self.fail(e)
            self.job = None

    def view(self, pic, real=(), finds=None, eye=None, title="", all=False, only=False, every=False):
        """One picture for the page. only: nothing but what people marked; every: also things that do not count, as an addition to the marks."""
        pic = (Image.open(pic) if isinstance(pic, (str, Path)) else pic).convert("RGB")
        heat, eye = None, self.eyes.get(eye)
        if eye:
            own, heat = eye.look(pic, self.kind)
            finds = own if finds is None else finds
        only = only or finds is None        # nobody has looked: then nothing was overlooked either
        finds = [f for f in finds or [] if f[1] >= .25 and (every or f[0] in self.kind or self.subject == "weapons")]
        real = [r for r in real if r[0] in self.kind]
        fits = lambda f, r: self.kind.get(f[0]) == self.kind[r[0]] and overlap(f[2], r[1:5]) >= .3
        boxes = [["mark" if only or every else "missed", self.names[r[0]], 0, *r[1:5]] for r in real if only or every or not any(fits(f, r) for f in finds)]
        for f in finds:
            state = "extra" if every else "other" if f[0] not in self.kind else "right" if any(fits(f, r) for r in real) else "wrong" if all else "extra"
            boxes.append([state, self.names[f[0]], f[1], *f[2]])
        pic.thumbnail((WIDE, WIDE), Image.BILINEAR)
        W, H = pic.size
        for _, _, _, x, y, w, h in boxes if self.cover else ():
            at = (max(0, int(x * W)), max(0, int(y * H)), min(W, int((x + w) * W) + 1), min(H, int((y + h) * H) + 1))
            if at[2] - at[0] > 1 and at[3] - at[1] > 1:
                part = pic.crop(at)
                pic.paste(part.resize((5, 5), Image.BOX).resize(part.size, Image.NEAREST), at)
        out = io.BytesIO(); pic.save(out, "JPEG", quality=80)
        return {"title": title, "w": W, "h": H, "jpeg": base64.b64encode(out.getvalue()).decode(), "boxes": [[s, n, *(round(float(v), 3) for v in b)] for s, n, *b in boxes], "heat": heat}

    # while it learns ---------------------------------------------------------------------
    def lesson(self, net, way):
        """Hangs itself into the training of the library."""
        if not self.on: return

        def safe(f):
            def run(trainer):
                start = time.time()
                try:
                    f(trainer)
                except Exception as e:
                    self.fail(e)
                self.spent += time.time() - start
            return run

        def begin(trainer):
            if self.pictures: self.eye("pupil", trainer.ema.ema)
            self.fresh, ready = time.time(), trainer.preprocess_batch

            def prepared(batch):            # the only place where the pictures of a step can be seen from outside
                batch = ready(batch)
                if self.sample is None and self.due():
                    start = time.time()
                    try:
                        self.sample = self.pick(batch)
                    except Exception as e:
                        self.fail(e)
                    self.spent += time.time() - start; self.shown += 1
                return batch
            trainer.preprocess_batch = prepared

        def rounds(trainer):
            with self.lock:                 # how many there will be is known after the first
                self.now.update(round=trainer.epoch + 1, rounds=None if trainer.args.time and trainer.epoch == trainer.start_epoch else trainer.epochs, n=0, of=len(trainer.train_loader))

        def after(trainer):
            self.count()
            if self.sample is None: return
            if "pupil" in self.eyes and time.time() - self.fresh > 60:
                self.eyes["pupil"].learn(trainer.ema.ema); self.fresh = time.time()
            pic, clear, real = self.sample
            self.sample = None
            pupil = {"pic": pic, "real": real, "eye": "pupil", "title": "Der Schüler sieht" if clear else "Sein Übungsbild"}
            self.put(*([{"pic": clear, "real": real, "only": True, "title": "Der Lehrer sieht"}] if clear else []), pupil)

        def marked(trainer):
            v = (trainer.metrics or {}).get("metrics/mAP50(B)")
            with self.lock:                 # it is said once more after the last round
                marks = self.now["marks"].setdefault(way, [])
                if v is not None and len(marks) <= trainer.epoch - trainer.start_epoch: marks.append(round(100 * float(v), 1))
        for event, f in (("on_train_start", begin), ("on_train_epoch_start", rounds), ("on_train_batch_end", after), ("on_fit_epoch_end", marked)):
            net.add_callback(event, safe(f))

    def pick(self, batch):
        """One picture of a step with the marks to learn from; and the sharp one, if a teacher looks at that."""
        marks = [(int(i), int(c), b) for i, c, b in zip(batch["batch_idx"].flatten().tolist(), batch["cls"].flatten().tolist(), batch["bboxes"].tolist())]
        own = sorted({i for i, c, _ in marks if c in self.kind}) or range(len(batch["img"]))
        k = self.dice.choice(own)
        pic = lambda t: Image.fromarray((t[k].detach().float() * 255).byte().cpu().numpy().transpose(1, 2, 0))
        return pic(batch["img"]), pic(batch["clear"]) if "clear" in batch else None, [[c, x - w / 2, y - h / 2, w, h] for i, c, (x, y, w, h) in marks if i == k]

    def rest(self):
        """The seconds this has cost the training since the last time it was asked: they count as rest for the graphics card."""
        s, self.spent = self.spent, 0.
        self.cost += s
        return s
