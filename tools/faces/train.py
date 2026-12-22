"""Trains the face finder on a CPU: train.py <data> <out> <hours> [fraction].  Based on YOLO26n (good at small objects, AGPL-3.0)."""
import shutil, sys
from pathlib import Path
from ultralytics import YOLO

data, out, hours, fraction = Path(sys.argv[1]), Path(sys.argv[2]).resolve(), float(sys.argv[3]), float(sys.argv[4]) if len(sys.argv) > 4 else 1.0
out.mkdir(parents=True, exist_ok=True)


def keep(trainer):                      # after every epoch: nothing may depend on the job ending well
    if Path(trainer.best).exists():
        shutil.copy(trainer.best, out / "tmp"); (out / "tmp").replace(out / "faces.pt")
        print("kept epoch", trainer.epoch + 1, flush=True)


m = YOLO("yolo26n.pt")
m.add_callback("on_model_save", keep)
plan = {"time": hours} if fraction == 1 else {"epochs": 1}
# Much smaller and darker than in the pictures: people at the far side of a square, rooms at night.
m.train(data=str(data / "data.yaml"), **plan, fraction=fraction, imgsz=640, batch=32, device="cpu", workers=4, scale=.8, degrees=10, hsv_v=.6,
        mosaic=1.0, close_mosaic=2, cache=False, project=str(out / "runs"), name="f", exist_ok=True, plots=False)
