"""The page "Agents" of the control room: what each of them is doing at this moment, what it looks at and what it learns from.

The specialists (tools/nightly) leave a "moment" in training/nights/show again and again (tools/nightly/show.py); here it is only passed on.
Those pictures are free ones from a public collection. The watchdog's newest picture is the masked live picture of the phone: it comes
from memory, is never stored, and whoever opens it is written into the log, as in the live view. The street test shows its newest clip.
Nothing here starts, stops or changes an agent.
"""
import base64
import csv
import io
import json
import subprocess
import sys
import time
from pathlib import Path

import roads
import watch

NIGHTS = watch.HERE.parent / "training/nights"
SHOW = NIGHTS / "show"
LEARNERS = {        # subject: name, what it is there for, what it is checked for
    "weapons": ("Waffen", "Erkennt Schusswaffen und Messer", {"firearm": "Schusswaffen", "knife": "Messer"}),
    "objects": ("Personen und Fahrzeuge", "Findet Menschen, Autos, Lkw und Zweiräder", {"person": "Personen", "vehicle": "Autos, Lkw, Busse", "two-wheeler": "Zweiräder"}),
    "faces": ("Gesichter", "Findet Gesichter nur zum Verpixeln, erkennt niemanden", {"face": "Gesichter"}),
    "plates": ("Kennzeichen", "Findet Kennzeichen nur zum Verpixeln, liest nichts", {"plate": "Kennzeichen"})}
_cache = {}


def cached(key, seconds, make):
    t, v = _cache.get(key, (0, None))
    if time.time() - t > seconds:
        try:
            v = make()
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            v = None
        _cache[key] = (time.time(), v)
    return v


def read(path: Path):
    """A JSON file, read again only when it has changed; None if there is none."""
    try:
        s = path.stat()
        old = _cache.get(path)
        if not old or old[0] != (s.st_mtime_ns, s.st_size):
            old = _cache[path] = ((s.st_mtime_ns, s.st_size), json.loads(path.read_text(encoding="utf-8")))
        return old[1]
    except (OSError, ValueError):
        return None


def next_training() -> str:
    """When Windows starts the training again: "24.12.2026 10:00", or "" when it does not say."""
    if sys.platform != "win32":
        return ""
    r = subprocess.run(["schtasks", "/query", "/tn", "Spotter Nachttraining", "/fo", "csv", "/nh"], capture_output=True, timeout=8, creationflags=subprocess.CREATE_NO_WINDOW)
    row = next(csv.reader(io.StringIO(r.stdout.decode("cp850", "replace"))), [])
    return row[1][:16].rstrip(":") if len(row) > 1 else ""


def levels(history: list, kinds) -> dict:
    """Per kind the share it found: at the beginning, and after every training (only what was better counts)."""
    out = {k: [history[0]["each"][k][0]] for k in kinds} if history else {}
    for x in history:
        for k in out:
            out[k].append(x["each"][k][1] if x["taken"] else out[k][-1])
    return out


def learner(subject: str) -> dict:
    name, job, kinds = LEARNERS[subject]
    d, past = read(SHOW / f"{subject}.json") or {}, read(NIGHTS / f"nightly-{subject}/history.json") or []
    age = time.time() - d.get("t", 0)
    if not d:
        state = "sleep"
    elif d["step"] in ("done", "failed"):
        state = "failed" if d["step"] == "failed" else "sleep"
    elif age < 150 or age < 2400 and cached("lock", 10, roads.training):
        state = "rest" if d.get("rests") else "work"
    else:
        state = "failed"                    # the window was closed, or the PC switched off
    try:
        kept = sorted(int(f.stem) for f in (SHOW / subject).glob("*.json") if f.stem.isdigit())
    except OSError:
        kept = []
    return {"id": subject, "name": name, "job": job, "learns": True, "state": state, "kinds": kinds, "nights": len(past), "levels": levels(past, kinds), "last": past[-1]["date"] if past else "",
            "taken": past[-1]["taken"] if past else None, "kept": kept, **{k: d.get(k) for k in ("step", "text", "n", "of", "round", "rounds", "t", "seen", "began", "trial", "log", "facts", "marks", "rests")}}


def guard(hub) -> dict:
    """The watchdog: checks the phone while somebody films."""
    w, view = hub.watch.info(), hub.watch.view
    fresh = w["on"] and time.time() - w["last"] < 15
    text = w["error"] or w["possible"] or ("Ist ausgeschaltet" if not w["on"] else "Lädt die großen Modelle" if w["state"] == "load" else f"Prüft das Livebild vom iPhone, {w['ms']} ms pro Bild" if fresh else "Wartet auf das Livebild vom iPhone")
    return {"id": "watch", "name": "Wächter", "job": "Sucht Fehler der App, während du filmst", "state": "failed" if w["state"] == "error" else "work" if fresh or w["on"] and w["state"] == "load" else "sleep",
            "text": text, "seen": view["t"] if view else None, "checked": w["checked"], "open": "mistakes"}


def streets(hub) -> dict:
    """The street test."""
    r = hub.roads.info()
    clip, at = street_picture(hub)
    works = r["on"] and r["state"] in ("watch", "load")
    text = r["error"] or r["possible"] or ("Ist ausgeschaltet" if not r["on"] else r["why"] or (f"Prüft {r['place']}" if r["place"] else "Holt die ersten Bilder"))
    return {"id": "roads", "name": "Teststraßen", "job": "Testet das Modell der App an öffentlichen Straßenkameras", "state": "failed" if r["state"] == "error" else "work" if works else "sleep",
            "text": text, "seen": f"{clip['src']}{clip['n']}-{at}" if clip else None, "checked": r["n"], "open": "roads"}


def street_picture(hub):
    """The newest clip and which of its pictures is on, another one every three seconds."""
    clip = max(list(hub.roads.clips.values()), key=lambda c: c["t"], default=None)
    return clip, int(time.time() / 3) % len(clip["frames"]) if clip and clip["frames"] else 0


def view(hub) -> dict:
    try:
        if SHOW.is_dir():
            (SHOW / "watched").touch()      # somebody is looking: new pictures every few seconds
    except OSError:
        pass
    return {"t": time.time(), "agents": [*map(learner, LEARNERS), guard(hub), streets(hub)], "next": cached("next", 300, next_training) or ""}


def moment(hub, who: str, kept: int | None = None) -> dict | None:
    """The pictures of one agent: now, or a kept moment of today."""
    if who in LEARNERS:
        d = read(SHOW / f"{who}.json") if kept is None else read(SHOW / who / f"{int(kept)}.json")
        return d and {k: d.get(k) for k in ("seen", "text", "step", "views", "trial")} | (dict(zip(("step", "text"), d["part"])) if d.get("part") else {})
    if who == "watch" and hub.watch.view:
        v = hub.watch.view
        boxes = [["mark", i.get("label") or "", i.get("conf") or 0, *i["box"]] for i in v["items"]] + [["right", *b] for b in v["big"]] + [["missed", watch.sentence(f), f["conf"], *f["box"]] for f in v["found"]]
        return {"seen": v["t"], "text": "", "step": "watch", "views": [{"title": "Livebild vom iPhone, verpixelt", "w": v["w"], "h": v["h"], "jpeg": base64.b64encode(v["jpeg"]).decode(), "boxes": boxes, "heat": None}],
                "words": {"mark": "Rahmen vom iPhone", "right": "das sieht das große Modell", "missed": "gefundener Fehler"}}
    if who == "roads":
        clip, at = street_picture(hub)
        if clip and clip["frames"]:
            f, size = clip["frames"][at], clip.get("size")
            W, H = f.get("size") or size
            boxes = [["right", i["label"], i.get("conf") or 0, *i["box"]] for i in f["shown"]] + [["missed" if m["sure"] else "extra", m["label"], 0, *m["box"]] for m in f["missed"]]
            return {"seen": f"{clip['src']}{clip['n']}-{at}", "text": "", "step": "watch", "views": [{"title": f.get("place") or clip["place"], "w": W, "h": H, "jpeg": f["jpeg"], "boxes": boxes, "heat": None}],
                    "words": {"right": "vom Modell der App erkannt", "missed": "übersehen", "extra": "vielleicht übersehen"}}
    return None
