"""Trains the weapon finder on a PC with a graphics card: `train_pc.py <base.pt> <data> <out> <epochs>`.
The same lessons as train.py, but a bigger model and more rounds. Goes on where it stopped if <out>/last.pt exists."""
import ctypes
import os
import shutil
import sys
from pathlib import Path


def main():
    import torch
    from ultralytics import YOLO
    if torch.version.hip:       # AMD's library cannot build its own batch norm on Windows without Visual Studio (ROCm/rocm-libraries#15862)
        torch.batch_norm = lambda *a, _old=torch.batch_norm: torch.native_batch_norm(*a[:-1])[0] if a[0].is_cuda else _old(*a)
    if os.name == "nt":         # no sleep while this program runs, and whoever uses the PC goes first
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)
        ctypes.windll.kernel32.SetPriorityClass(ctypes.c_void_p(-1), 0x00004000)
    base, data, out, epochs = sys.argv[1], Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve(), int(sys.argv[4])
    out.mkdir(parents=True, exist_ok=True)

    def keep(trainer):          # after every epoch: nothing may depend on the program ending well
        for name in ("last", "best"):
            src = Path(getattr(trainer, name))
            if src.exists():
                shutil.copy(src, out / "tmp"); (out / "tmp").replace(out / f"{name}.pt")
        print("kept epoch", trainer.epoch + 1, flush=True)
    last = out / "last.pt"
    m = YOLO(str(last if last.exists() else base)); m.add_callback("on_model_save", keep)
    if last.exists():
        m.train(resume=True, data=str(data / "data.yaml"), device=0)
    else:
        m.train(data=str(data / "data.yaml"), epochs=epochs, imgsz=512, batch=24, device=0, workers=4, scale=.7, degrees=15, perspective=.0003,
                hsv_v=.6, hsv_s=.7, mosaic=1.0, close_mosaic=4, cache=False, project=str(out / "runs"), name="w", exist_ok=True, plots=False)


if __name__ == "__main__":
    main()
