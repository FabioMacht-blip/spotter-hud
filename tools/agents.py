"""What the agents are doing right now, as a live picture in the terminal.

    python tools/agents.py [--training <folder>] [--data <server/data>] [--once] [--width 120]

Only reads: the logs and results of the night training, and the notes of the watchdog. Close it at any time, nothing stops.
"""
import argparse
import csv
import io
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from rich.align import Align
from rich.console import Console, Group
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

GOLD, GREEN, BLUE, RED, DIM, INK = "#e0c24a", "#4cc38a", "#80c8ff", "#ff7a5c", "grey54", "grey93"
AGENTS = [  # name, subject, kinds it is checked for, what it is there for
    ("WAFFEN", "weapons", ("firearm", "knife"), "erkennt Schusswaffen und Messer"),
    ("PERSONEN", "objects", ("person",), "findet Menschen, auch weit weg"),
    ("FAHRZEUGE", "objects", ("vehicle", "two-wheeler"), "findet Autos, Lkw und Zweiräder"),
    ("GESICHTER", "faces", ("face",), "nur zum Verpixeln, erkennt niemand"),
    ("KENNZEICHEN", "plates", ("plate",), "nur zum Verpixeln, liest nichts"),
]
KIND = {"firearm": "Schusswaffe", "knife": "Messer", "person": "Personen", "vehicle": "Autos, Lkw", "two-wheeler": "Zweiräder", "face": "Gesichter", "plate": "Kennzeichen"}
SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
ROUND = re.compile(r"^\s*(?:\x1b\[K)?\s*(\d+)/(\d+)\s+([\d.]+)G\s.*?(\d+)%")
SCORE = re.compile(r"^\s*(?:\x1b\[K)?\s*all\s+\d+\s+\d+\s+[\d.]+\s+[\d.]+\s+([\d.]+)\s")
_cache = {}


def cached(key, seconds, make):
    t, v = _cache.get(key, (0, None))
    if time.time() - t > seconds:
        try:
            v = make()
        except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError):
            v = None
        _cache[key] = (time.time(), v)
    return v


def tail(path, n=30000):
    with open(path, "rb") as f:
        f.seek(0, 2)
        f.seek(max(0, f.tell() - n))
        return f.read().decode("utf-8", "replace").replace("\r", "\n").split("\n")


def count(folder):
    import os
    try:
        return sum(1 for _ in os.scandir(folder))
    except OSError:
        return 0


def training(root, subject):
    """(state, text, progress 0…1 or None, memory of the card) of one specialist's training. state: work, done, wait, fail."""
    log, first = root / f"nights/{subject}.log", False
    own = root / "weapons/train.log"            # the first big training of the weapon finder has a log of its own
    if subject == "weapons" and own.exists() and (not log.exists() or own.stat().st_mtime > log.stat().st_mtime):
        log, first = own, True
    if not log.exists():
        return "wait", "hat noch nicht trainiert", None, None
    lines, age = cached(("tail", log), 1, lambda: tail(log)) or [], time.time() - log.stat().st_mtime
    text = "\n".join(lines)
    if "Traceback" in text and "RESULT" not in text:
        return "fail", "mit einem Fehler abgebrochen", None, None
    if "RESULT done" in text or first and "epochs completed" in text:
        return "done", f"fertig seit {datetime.fromtimestamp(log.stat().st_mtime):%H:%M} Uhr", None, None
    rounds = [m for m in map(ROUND.match, lines) if m]
    if age > 900:
        return "wait", f"zuletzt aktiv {datetime.fromtimestamp(log.stat().st_mtime):%d.%m. %H:%M}", None, None
    if "epochs completed" in text:
        return "work", "Prüfer vergleicht alt gegen neu", None, None
    if rounds:
        a, b, mem, p = (float(x) for x in rounds[-1].groups())
        return "work", f"lernt: Runde {a:.0f} von {b:.0f}", min(1., (a - 1 + p / 100) / b), mem
    if "new pictures" in text or first:
        return "work", "lernt gleich aus seinen Fehlern", None, None
    n = cached(("fresh", subject), 5, lambda: count(root / "nights/work/fresh")) or 0
    return "work", f"sucht neue Bilder: {n:,}".replace(",", "."), None, None


def scores(root, subject):
    """How well it did after every round of tonight's lessons, on a few pictures of its own."""
    own, log = root / "weapons/train.log", root / f"nights/{subject}.log"
    f = own if subject == "weapons" and own.exists() and (not log.exists() or own.stat().st_mtime > log.stat().st_mtime) else log
    return cached(("scores", subject), 10, lambda: [100 * float(m[1]) for m in map(SCORE.match, tail(f, 20_000_000)) if m]) or []


def history(root, subject):
    f = root / f"nights/nightly-{subject}/history.json"
    return cached(("history", subject), 5, lambda: json.loads(f.read_text())) or []


def bar(p, width):
    n = p * width
    return Text.assemble(("━" * int(n), GREEN), ("╸" if n % 1 >= .5 else "", GREEN), ("━" * (width - int(n) - (n % 1 >= .5)), "grey27"), (f" {p * 100:3.0f} %", INK))


def spark(values, width):
    values = values[-width:]
    lo, hi = min(values), max(values)
    return "".join("▁▂▃▄▅▆▇█"[int((v - lo) / (hi - lo) * 7) if hi > lo else 3] for v in values)


def lamp(state, tick):
    return {"work": (SPIN[tick % 10] + " arbeitet", GREEN), "done": ("● fertig", BLUE), "wait": ("○ wartet", DIM), "fail": ("■ Fehler", RED)}[state]


def card(title, state, rows, tick, height):
    word, color = lamp(state, tick)
    return Panel(Group(*rows), title=Text(f" {title} ", style=f"bold {INK if state != 'wait' else 'grey70'}"), title_align="left", subtitle=Text(f" {word} ", style=color),
                 subtitle_align="right", border_style=color if state in ("work", "fail") else "grey37", height=height, padding=(0, 1))


def specialist(root, name, subject, kinds, job, width, tick, busy=False):
    state, text, p, _ = training(root, subject)
    h = history(root, subject)
    if state == "wait" and busy and not h:
        text = "wartet, bis die Grafikkarte frei ist"
    rows = [Text(job, style=DIM, no_wrap=True, overflow="ellipsis"), Text(text, style=INK, no_wrap=True, overflow="ellipsis")]
    rows.append(bar(p, max(6, width - 12)) if p is not None else Text("─" * max(6, width - 5) if state != "work" else "".join("━" if (i - tick) % 9 < 3 else "─" for i in range(max(6, width - 5))), style="grey27" if state != "work" else GREEN))
    if h:
        level = {k: [x["each"][k][0] for x in h[:1]] for k in kinds}
        for x in h:
            for k in kinds:
                level[k].append(x["each"][k][1] if x["taken"] else level[k][-1])
        for k in kinds:
            v = level[k]
            rows.append(Text.assemble(("Prüfer ", DIM), (f"{KIND[k]} ", INK), (f"{v[0]:.0f} → {v[-1]:.0f} %", f"bold {GOLD}"), ("  " + spark(v, 12) if len(v) > 2 else "", GOLD), no_wrap=True, overflow="ellipsis"))
        x = h[-1]
        rows.append(Text((f"Nacht {len(h)}: besser, übernommen" if x["taken"] else f"Nacht {len(h)}: nicht besser, altes bleibt"), style=GREEN if x["taken"] else DIM, no_wrap=True, overflow="ellipsis"))
    v = scores(root, subject) if state == "work" else []
    if v:
        rows.append(Text.assemble(("Übung ", DIM), (f"{v[0]:.0f} → {v[-1]:.0f} %  ", INK), (spark(v, max(4, width - 24)), GREEN), no_wrap=True, overflow="ellipsis"))
    elif not h:
        rows.append(Text("Prüfer: noch kein Ergebnis", style=DIM, no_wrap=True, overflow="ellipsis"))
    return card(name, state, rows, tick, 8)


def notes(data):
    """The watchdog's state and what it noted today."""
    from watch import WORDS, sentence
    live = json.loads((data / "watch.json").read_text(encoding="utf-8")) if (data / "watch.json").exists() else {}
    rows, road = [], []
    if (data / "spotter.db").exists():
        c = sqlite3.connect(f"file:{(data / 'spotter.db').as_posix()}?mode=ro", uri=True, timeout=1)
        c.row_factory = sqlite3.Row
        try:
            start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
            rows = [{**dict(r), **json.loads(r["data"])} for r in c.execute("SELECT * FROM mistakes WHERE t >= ? AND session NOT LIKE 'road:%' ORDER BY t DESC", (start,))]
            road = [json.loads(r["data"]) for r in c.execute("SELECT data FROM roads WHERE t >= ?", (start,))]
        except sqlite3.OperationalError:
            pass                                    # a server that does not know the watchdog yet
        finally:
            c.close()
    good = [r for r in rows if r["verdict"] != "wrong"]
    kinds = {}
    for r in good:
        kinds[WORDS.get(r["kind"], r["kind"])] = kinds.get(WORDS.get(r["kind"], r["kind"]), 0) + 1
    return live, good, kinds, [(r["t"], sentence(r)) for r in good[:8]], road


def watchdog(data, width, tick):
    live, rows, kinds, *_ = cached("notes", 1, lambda: notes(data)) or ({}, [], {}, [], [])
    on = live.get("on") and time.time() - live.get("last", 0) < 15 or live.get("state") == "load" and time.time() - live.get("t", 0) < 90
    text = "lädt die großen Modelle" if on and live.get("state") == "load" else f"prüft das Livebild mit, {live.get('ms', 0)} ms pro Bild" if on else \
        "wartet auf das Livebild vom iPhone" if live.get("on") else "ausgeschaltet (Leitstelle → Fehler)"
    out = [Text("findet Fehler, während du filmst", style=DIM, no_wrap=True, overflow="ellipsis"), Text(text, style=INK, no_wrap=True, overflow="ellipsis"),
           Text("".join("━" if (i - tick) % 9 < 3 else "─" for i in range(max(6, width - 5))) if on else "─" * max(6, width - 5), style=GREEN if on else "grey27"),
           Text.assemble(("Heute ", DIM), (f"{len(rows)} Fehler", f"bold {GOLD}"), (f" in {live.get('checked', 0)} Bildern" if on else " notiert", DIM), no_wrap=True, overflow="ellipsis"),
           Text(", ".join(f"{k} {n}" for k, n in sorted(kinds.items(), key=lambda x: -x[1])) or "nichts aufgefallen", style=DIM, no_wrap=True, overflow="ellipsis")]
    return card("WÄCHTER", "work" if on else "fail" if live.get("state") == "error" else "wait", out, tick, 8)


def streets(data, width, tick):
    """The street test (server/roads.py): is it running, and how much does the phone's model find there today?"""
    f = data / "roads.json"
    live = cached("roads", 1, lambda: json.loads(f.read_text(encoding="utf-8"))) if f.exists() else {}
    live, today = live or {}, (cached("notes", 1, lambda: notes(data)) or ({}, [], {}, [], []))[4]
    on = live.get("on") and live.get("state") in ("watch", "load") and time.time() - live.get("t", 0) < 200
    text = f"prüft {live.get('place') or 'die erste Kamera'}" if on else live.get("why") or "startet gleich" if live.get("on") else live.get("error") or "ausgeschaltet (Leitstelle → Teststraßen)"
    def share(src):
        mine = [r["sums"]["vehicle"] for r in today if r.get("src", "london") == src and r.get("how") == 2]       # HOW in server/roads.py
        there = sum(v[0] for v in mine)
        return f"{100 * sum(v[1] for v in mine) / there:.0f} %" if there >= 1 else "-"

    out = [Text("testet an Kameras in London und Finnland", style=DIM, no_wrap=True, overflow="ellipsis"), Text(text, style=INK, no_wrap=True, overflow="ellipsis"),
           Text("".join("━" if (i - tick) % 9 < 3 else "─" for i in range(max(6, width - 5))) if on else "─" * max(6, width - 5), style=GREEN if on else "grey27"),
           Text.assemble(("Heute ", DIM), (f"{sum(r.get('n', 1) for r in today)} Bilder/Clips", f"bold {GOLD}"), (f", {sum(r['found'] for r in today)} Fehler notiert", DIM), no_wrap=True, overflow="ellipsis"),
           Text(f"Fahrzeuge etwa: London {share('london')}, Finnland {share('finland')}" if today else "Heute noch nichts geprüft", style=DIM, no_wrap=True, overflow="ellipsis")]
    return card("TESTSTRASSEN", "work" if on else "fail" if live.get("state") == "error" else "wait", out, tick, 8)


def next_night():
    if sys.platform != "win32":
        return ""
    r = subprocess.run(["schtasks", "/query", "/tn", "Spotter Nachttraining", "/fo", "csv", "/nh"], capture_output=True, timeout=8)
    row = next(csv.reader(io.StringIO(r.stdout.decode("cp850", "replace"))), [])
    return row[1][:16].rstrip(":") if len(row) > 1 else ""


def picture(root, data, width, tick):
    columns = 3 if width >= 108 else 2 if width >= 72 else 1
    w = width // columns - 1
    grid = Table.grid(expand=True, padding=(0, 0))
    for _ in range(columns):
        grid.add_column(ratio=1)
    busy = [(n, training(root, s)) for n, s, *_ in AGENTS]
    anyone = any(t[0] == "work" for _, t in busy)
    cards = [specialist(root, *a, w, tick, anyone) for a in AGENTS] + [watchdog(data, w, tick), streets(data, w, tick)]
    for k in range(0, len(cards), columns):
        grid.add_row(*cards[k:k + columns])

    work = list(dict.fromkeys("PERSONEN + FAHRZEUGE" if n in ("PERSONEN", "FAHRZEUGE") else n for n, t in busy if t[0] == "work"))
    mem = next((t[3] for _, t in busy if t[0] == "work" and t[3]), None)
    free = cached("disk", 30, lambda: shutil.disk_usage(root).free / 1e9)
    head = Table.grid(expand=True)
    head.add_column(ratio=1); head.add_column(justify="right")
    head.add_row(Text.assemble(("SPOTTER ", f"bold {INK}"), ("AGENTEN", f"bold {GOLD}")), Text(f"{datetime.now():%d.%m.%Y  %H:%M:%S}", style=INK))
    head.add_row(Text.assemble(("Grafikkarte: ", DIM), (("arbeitet für " + ", ".join(work)) if work else "frei", GREEN if work else DIM), (f"  ({mem:.1f} GB belegt)" if mem else "", DIM)),
                 Text(f"{free:.0f} GB frei" if free else "", style=DIM))

    # everything comes together here
    better = [n for n, s, *_ in AGENTS if any(x["taken"] for x in history(root, s))]
    start = cached("next", 300, next_night)
    arrow = Align.center(Text("▼ " * 5 + " geprüfte Verbesserungen " + " ▼" * 5, style=GOLD if work and tick % 4 < 2 else "grey42"))
    joined = Table.grid(expand=True, padding=(0, 1))
    joined.add_column(ratio=1)
    joined.add_row(Text.assemble(("Bereit für den Abschlusstest: ", DIM), (", ".join(better) if better else "noch nichts", f"bold {GREEN}" if better else DIM)))
    joined.add_row(Text("Erst wer den verschlossenen Test und die Kontrollvideos besteht, kommt in die iPhone-App.", style=DIM))
    if start:
        joined.add_row(Text.assemble(("Nächstes Training: ", DIM), (start, INK)))
    build = Panel(joined, title=Text(" ZUSAMMENBAU ", style=f"bold {INK}"), title_align="left", border_style=GOLD if better else "grey37", padding=(0, 1))

    events = (cached("notes", 1, lambda: notes(data)) or ({}, [], {}, [], []))[3]
    log = Table.grid(padding=(0, 2))
    for t, text in events[:6]:
        log.add_row(Text(f"{datetime.fromtimestamp(t):%H:%M:%S}", style=DIM), Text(text, style=INK, no_wrap=True, overflow="ellipsis"))
    if not events:
        log.add_row(Text("Heute noch keine. Der Wächter meldet sich, sobald du live überträgst.", style=DIM))
    found = Panel(log, title=Text(" LETZTE FUNDE DES WÄCHTERS ", style=f"bold {INK}"), title_align="left", border_style="grey37", padding=(0, 1))
    return Group(head, Text(""), grid, arrow, build, found)


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--training", type=Path, default=ROOT / "training")
    a.add_argument("--data", type=Path, default=ROOT / "server/data")
    a.add_argument("--once", action="store_true", help="one picture, then end")
    a.add_argument("--width", type=int)
    a = a.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    con = Console(width=a.width, legacy_windows=False)
    if a.once:
        con.print(picture(a.training, a.data, con.width, 3))
        return
    tick = 0
    with Live(console=con, screen=True, auto_refresh=False) as live:
        try:
            while True:
                live.update(picture(a.training, a.data, con.width, tick), refresh=True)
                tick += 1
                time.sleep(.4)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
