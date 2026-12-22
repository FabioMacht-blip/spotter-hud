"""Makes a trained model ready for this public repository: clean.py <model.pt> <out.pt> [old name=new name ...]
A model file remembers on which computer it was trained (folders, and with them the name of the user, and the checkout). All of that is
removed, only what is needed to use the model stays; afterwards the file is searched for it, and the answers have to be the same.
The kinds of things can get other names on the way, because the app shows them."""
import getpass
import sys
from pathlib import Path

import torch
from ultralytics import YOLO

src, out, new = Path(sys.argv[1]), Path(sys.argv[2]), dict(a.split("=") for a in sys.argv[3:])
c = torch.load(src, map_location="cpu", weights_only=False)      # only for files of our own trainings: a model file can contain a program
net = (c.get("ema") or c["model"]).float()
keep = {k: v for k, v in c.get("train_args", {}).items() if k in ("task", "imgsz", "epochs", "batch", "optimizer", "lr0", "lrf", "scale", "degrees", "mosaic", "hsv_v")}
for m in (net, *net.modules()):
    args = getattr(m, "args", None)                      # a dictionary, or an object with the settings as its fields
    if args is not None:
        m.args = {k: v for k, v in (args if isinstance(args, dict) else vars(args)).items() if k in keep}
    for k in ("pt_path", "yaml_file"):
        if isinstance(getattr(m, k, None), str):
            setattr(m, k, "")
assert set(new) <= set(net.names.values()), net.names
net.names = {i: new.get(n, n) for i, n in net.names.items()}
net.half()
for p in net.parameters():
    p.requires_grad = False
torch.save({"model": net, "ema": None, "optimizer": None, "epoch": -1, "date": "", "version": c.get("version"), "license": c.get("license"), "train_args": keep}, out)
data = out.read_bytes().lower()
words = {getpass.getuser().lower(), *getpass.getuser().lower().split(), "users", "/home/", "appdata", "desktop-", "github.com"}
bad = [w for w in words if len(w) > 3 and w.encode() in data]
x = torch.rand(1, 3, 384, 640)
with torch.no_grad():
    a, b = (YOLO(str(f)).model.float().eval()(x)[0] for f in (src, out))
same = float((a - b).abs().max())
print(f"{out}: {len(data) / 1e6:.1f} MB, personal words: {bad or 'none'}, largest difference in the answers {same:.4f}, kinds: {', '.join(net.names.values())}")
if bad or same > .01:
    out.unlink()
    sys.exit("not written")
