"""Weapon and hand-held object finder for the app: YOLOE-26 with a fixed word list → handheld.mlpackage.
Chosen on pictures none of the candidates was adjusted to (tools/weapons/bench.py): with 1 % false alarms it finds the firearm on
59 % of 198 pictures in a single look, YOLO-World v2 (used before, twice the arithmetic) 46 %. Plain words work far better
than "assault rifle" and the like, and the harmless words give the model a better answer than "gun" for a phone or a bottle."""
from ultralytics import YOLOE
WORDS = ["gun", "rifle", "handgun", "knife", "axe", "baseball bat", "hammer", "scissors",
         "smartphone", "headphones", "camera", "bottle", "cup", "umbrella", "flashlight", "book", "wallet",
         "bag", "remote control", "walking stick", "guitar", "tripod", "microphone", "tennis racket", "tool", "toy"]
# The published weights also draw outlines, which the app does not need and which cannot be combined with Core ML's box filter:
# the same network without that part, with the same weights.
m = YOLOE("yoloe-26l.yaml").load("yoloe-26l-seg.pt")
m.set_classes(WORDS, m.get_text_pe(WORDS))
m.save("handheld.pt")
YOLOE("handheld.pt").export(format="coreml", nms=True, imgsz=[800, 448])
