"""Runs one model with one word list over the person crops and keeps every box (≥ 0.05) for the evaluation."""
import json, sys, shutil
from pathlib import Path
from ultralytics import YOLO, YOLOWorld, YOLOE
model, words, crops, out = sys.argv[1], sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4])
HARMLESS = ["smartphone", "headphones", "camera", "bottle", "cup", "umbrella", "flashlight", "book", "wallet",
            "bag", "remote control", "walking stick", "guitar", "tripod", "microphone", "tennis racket", "tool", "toy"]
WORDS = {
    "now": ["handgun", "pistol", "revolver", "rifle", "shotgun", "assault rifle", "knife", "kitchen knife", "combat knife",
            "machete", "axe", "baseball bat", "crowbar", "hammer", "scissors", "smartphone", "mobile phone", "headphones",
            "earbuds", "camera", "bottle", "can", "cup", "cigarette", "umbrella", "flashlight", "laptop", "book", "wallet",
            "keys", "shopping bag", "tablet", "remote control", "pen", "walking stick", "skateboard", "dog leash",
            "glasses case", "toy"],
    "gun": ["gun", "rifle", "handgun", "knife", "axe", "baseball bat", "hammer", "scissors"] + HARMLESS,
    "short": ["gun", "knife", "axe", "baseball bat", "scissors"] + HARMLESS,
}.get(words)
SIZE = [800, 448]
if words == "coco":      # the app's normal detector, which also looks at people from close up
    m = YOLO(model); WORDS = list(m.names.values()); SIZE = [1024, 576]
elif "yoloe" in model:
    m = YOLOE(model); m.set_classes(WORDS, m.get_text_pe(WORDS))
else:
    m = YOLOWorld(model); m.set_classes(WORDS)
out.mkdir(parents=True, exist_ok=True)
name = f"{Path(model).stem}-{words}"
res = {}
files = sorted(crops.glob("*.jpg"))
for i in range(0, len(files), 16):
    for f, r in zip(files[i:i + 16], m.predict([str(x) for x in files[i:i + 16]], imgsz=SIZE, conf=0.05, iou=0.45, verbose=False, device="cpu")):
        res[f.name] = [[WORDS[int(c)], round(float(s), 3), *[round(float(v), 4) for v in b]]
                       for c, s, b in zip(r.boxes.cls, r.boxes.conf, r.boxes.xyxyn)]
(out / f"{name}.json").write_text(json.dumps(res))
m.save(str(out / "tmp.pt"))
f = m.export(format="onnx", imgsz=SIZE, simplify=True)
shutil.move(f, out / f"{name}.onnx"); (out / "tmp.pt").unlink()
(out / f"{name}.words.json").write_text(json.dumps(WORDS))
print(name, len(res), "crops")
