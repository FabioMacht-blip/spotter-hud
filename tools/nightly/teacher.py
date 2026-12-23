"""A big model teaches the small one of the app: the big one looks at the sharp picture, the small one at the same picture in fog, dark,
shaken or smeared by driving, and learns to come to the same view of it. In the app nothing changes: same model, same size, same speed.

The library can already teach that way (knowledge distillation, docs.ultralytics.com/guides/knowledge-distillation), but shows both of
them the same picture, and in poor pictures the big models overlook a lot themselves. Two things are different here:
- every second picture is spoiled (weapons/rough.py) after it was cut and turned for learning, differently every time, and only for the pupil;
- the small model is a finished one. The layer that translates between the two starts with random numbers and would shake it, so it
  learns alone first (WARM steps).
What people marked in the pictures stays the main lesson: the pupil shall not take over the teacher's mistakes.
Whether it helps is decided by a comparison: night.py with the setting WAYS="plain teacher".
"""
import random

import numpy as np
import torch
from PIL import Image
from ultralytics.data.dataset import YOLODataset
from ultralytics.engine import trainer as engine
from ultralytics.models.yolo.detect import DetectionTrainer
from ultralytics.nn.distill_model import DistillationModel
from ultralytics.utils.torch_utils import unwrap_model

from rough import rough                         # weapons/rough.py (path set in lists.py)

SPOILED, WARM = .5, 150
ROAD = {1, 2, 3, 5, 7}                          # bicycle, car, motorcycle, bus, truck: what gets smeared by driving


class Pairs(YOLODataset):
    """Pictures for learning: `img` for the pupil, `clear` for the teacher."""

    def __getitem__(self, i):
        d = super().__getitem__(i)
        d["clear"] = d["img"]
        if random.random() < SPOILED:
            x, y, w, h = d["bboxes"].numpy().T if len(d["bboxes"]) else np.zeros((4, 0))
            road = [b for c, *b in zip(d["cls"].flatten().tolist(), x - w / 2, y - h / 2, w, h) if int(c) in ROAD]
            pic = rough(Image.fromarray(d["img"].numpy().transpose(1, 2, 0)), random.random(), road)
            d["img"] = torch.from_numpy(np.array(pic).transpose(2, 0, 1).copy())
        return d

    @staticmethod
    def collate_fn(batch):
        clear = torch.stack([d.pop("clear") for d in batch])
        return {**YOLODataset.collate_fn(batch), "clear": clear}


class Lesson(DistillationModel):
    def loss(self, batch, preds=None):
        if "clear" not in batch:
            return super().loss(batch, preds)
        hook = self.teacher_model.register_forward_pre_hook(lambda model, args: (batch["clear"], *args[1:]))
        try:
            return super().loss(batch, preds)
        finally:
            hook.remove()


class Teaching(DetectionTrainer):
    def build_dataset(self, img_path, mode="train", batch=None):
        d = super().build_dataset(img_path, mode, batch)
        if mode == "train":
            d.__class__ = Pairs
        return d

    def preprocess_batch(self, batch):
        batch = super().preprocess_batch(batch)
        if "clear" in batch:
            batch["clear"] = batch["clear"].float().div_(255)
        return batch

    def _setup_train(self):
        engine.DistillationModel = Lesson        # the trainer builds its pair of teacher and pupil from this name
        super()._setup_train()
        self.translate()

    def translate(self):
        """Only the layer between the two learns."""
        pair = unwrap_model(self.model)
        assert isinstance(pair, Lesson)
        learner, said, n = torch.optim.AdamW(pair.projector.parameters(), 1e-3), [], len(pair.feats_idx) - 1
        pair.eval()                              # the pupil's averages stay as they are
        while len(said) < WARM:
            for batch in self.train_loader:
                batch = self.preprocess_batch(batch)
                with torch.no_grad(), torch.autocast(self.device.type, enabled=bool(self.amp)):
                    pair.teacher_model(batch["clear"]); pair.student_model(batch["img"])
                big, own = ([pair.decouple_outputs(f[i]).float() for i in range(n)] for f in (pair._teacher_feats, pair._student_feats))
                loss = sum(torch.nn.functional.mse_loss(p(b), a) / a.var() for p, a, b in zip(pair.projector, big, own)) / n
                learner.zero_grad(); loss.backward(); learner.step()
                said.append(loss.item())
                if len(said) >= WARM: break
        pair._teacher_feats.clear(); pair._student_feats.clear()
        pair.projector.zero_grad(set_to_none=True); pair.train()
        print(f"translation learned: {np.mean(said[:5]):.2f} -> {np.mean(said[-5:]):.2f} (1 = says nothing)", flush=True)
