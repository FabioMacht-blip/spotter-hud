"""Converts the object finders, the weapon finder and the plate finder for the iPhone → packages/. Called by models.sh.
Input 1024x576 (portrait 9:16, like the camera image): nothing gets squashed and far objects stay big enough.
YOLO26l = accurate model, YOLO26s = for saving energy and older iPhones (measured in tracker-search.yml)."""
import os
import shutil

from ultralytics import YOLO

for name, out in (("yolo26l", "detector"), ("yolo26s", "detector_fast")):
    YOLO(name + ".pt").export(format="coreml", nms=True, imgsz=[1024, 576])
    shutil.move(name + ".mlpackage", f"packages/{out}.mlpackage")
for name, size in (("plates", [384, 640]), ("weapons", [800, 448]), ("faces", [1024, 576])):
    if os.path.exists(f"tools/models/{name}.pt"):          # the face finder is still being compared with Apple's
        shutil.copy(f"tools/models/{name}.pt", f"{name}.pt")
        YOLO(f"{name}.pt").export(format="coreml", nms=True, imgsz=size)
        shutil.move(f"{name}.mlpackage", f"packages/{name}.mlpackage")
