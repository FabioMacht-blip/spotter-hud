"""Trains the weapon finder on a CPU, in stages: `train.py <base.pt> <data> <out> <epochs> [fraction]`.
When <out>/last.pt exists the training goes on from there (GitHub jobs end after six hours)."""
import shutil, sys
from pathlib import Path
from ultralytics import YOLO
base, data, out, epochs = sys.argv[1], Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve(), int(sys.argv[4])
fraction = float(sys.argv[5]) if len(sys.argv) > 5 else 1.0
out.mkdir(parents=True, exist_ok=True)
def keep(trainer):                      # after every epoch: nothing may depend on the job ending well
    for name in ("last", "best"):
        src = Path(getattr(trainer, name))
        if src.exists():
            shutil.copy(src, out / "tmp"); (out / "tmp").replace(out / f"{name}.pt")
    print("kept epoch", trainer.epoch + 1, flush=True)
last = out / "last.pt"; m = YOLO(str(last if last.exists() else base)); m.add_callback("on_model_save", keep)
if last.exists(): m.train(resume=True, data=str(data / "data.yaml"), device="cpu")
else:
    # Strong changes of size, brightness and colour: the app sees weapons near and far, by day and in dark rooms.
    m.train(data=str(data / "data.yaml"), epochs=epochs, fraction=fraction, imgsz=448, batch=32, device="cpu", workers=4, scale=.7, degrees=15,
            perspective=.0003, hsv_v=.6, hsv_s=.7, mosaic=1.0, close_mosaic=3, cache=False, project=str(out / "runs"), name="w", exist_ok=True, plots=False)
