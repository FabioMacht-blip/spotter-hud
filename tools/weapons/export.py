"""Weapon and hand-held object finder for the app: YOLO-World with a fixed word list → handheld.mlpackage.
Plain words work far better than "assault rifle" and the like: on 198 pictures of people with a firearm the old list
(medium model) gave 2 % a confidence of 0.3 or more, this one 41 % (tools/weapons/bench.py). The harmless
words give the model a better answer than "gun" for a phone or a bottle."""
from ultralytics import YOLOWorld
WORDS = ["gun", "rifle", "handgun", "knife", "axe", "baseball bat", "hammer", "scissors",
         "smartphone", "headphones", "camera", "bottle", "cup", "umbrella", "flashlight", "book", "wallet",
         "bag", "remote control", "walking stick", "guitar", "tripod", "microphone", "tennis racket", "tool", "toy"]
m = YOLOWorld("yolov8l-worldv2.pt")
m.set_classes(WORDS)
m.save("handheld.pt")
YOLOWorld("handheld.pt").export(format="coreml", nms=True, imgsz=[800, 448])
