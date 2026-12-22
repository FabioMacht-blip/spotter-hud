"""Weapon and hand-held object finder for the app: YOLOE-11l (text prompts) with a fixed word list, as a plain detector.
`check` compares it with the original on crops, `coreml` writes handheld.mlpackage."""
import sys
from ultralytics import YOLO, YOLOE
# Plain words work far better than "assault rifle" and the like (tools/weapons/bench.py). The harmless ones give the
# model a better answer than "gun" for a phone or a bottle.
WORDS = ["gun", "rifle", "handgun", "knife", "axe", "baseball bat", "hammer", "scissors",
         "smartphone", "headphones", "camera", "bottle", "cup", "umbrella", "flashlight", "book", "wallet",
         "bag", "remote control", "walking stick", "guitar", "tripod", "microphone", "tennis racket", "tool", "toy"]
def plain():
    seg = YOLOE("yoloe-11l-seg.pt")
    m = YOLOE("yoloe-11l.yaml").load("yoloe-11l-seg.pt")     # the same weights without the mask part, which Core ML's NMS cannot take
    m.set_classes(WORDS, seg.get_text_pe(WORDS))
    m.save("handheld.pt")
    return seg
if sys.argv[1] == "check":
    from pathlib import Path
    seg = plain(); seg.set_classes(WORDS, seg.get_text_pe(WORDS)); det = YOLO("handheld.pt")
    print(type(det.model).__name__, det.names, "parameters", sum(p.numel() for p in det.model.parameters()))
    worst = 0
    for f in sorted(Path(sys.argv[2]).glob("*.jpg"))[:40]:
        a, b = (m.predict(str(f), imgsz=[800, 448], conf=.1, iou=.45, verbose=False)[0].boxes for m in (seg, det))
        x, y = (sorted((int(c), round(float(s), 3)) for c, s in zip(r.cls, r.conf)) for r in (a, b))
        assert len(x) == len(y), (f, x, y)
        worst = max([worst] + [abs(p[1] - q[1]) for p, q in zip(x, y)])
    print("same finds, largest difference", worst); assert worst < .02
if sys.argv[1] in ("check", "coreml"):
    if sys.argv[1] == "coreml": plain()
    print(YOLO("handheld.pt").export(format="coreml", nms=True, imgsz=[800, 448]))
