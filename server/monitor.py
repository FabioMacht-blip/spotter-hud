"""Live terminal view of the Spotter database.

Run:  python monitor.py              (follows the newest session)
      python monitor.py --all        (statistics over all sessions)
"""
import argparse
import json
import sqlite3
import sys
import time
from collections import Counter
from datetime import datetime

from rich import box
from rich.console import Group
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

import config

RED, GREEN, AMBER, DIM = "red3", "green3", "orange1", "grey50"


def q(conn, sql, args=()):
    return conn.execute(sql, args).fetchall()


def fmt_t(t):
    return datetime.fromtimestamp(t).strftime("%H:%M:%S") if t else "-"


def num(v, fmt="{:.0f}", none="-"):
    return fmt.format(v) if isinstance(v, (int, float)) else none


def header(conn, sid):
    s = q(conn, "SELECT * FROM sessions WHERE id=?", (sid,))
    tel = q(conn, "SELECT * FROM telemetry WHERE session=? ORDER BY t DESC LIMIT 1", (sid,))
    s = s[0] if s else None
    t = tel[0] if tel else None
    online = s and time.time() - (s["last_seen"] or 0) < 8
    line1 = Text.assemble(
        ("● LIVE " if online else "○ OFFLINE ", RED if online else DIM),
        (f"SESSION {sid[:8].upper()}  ", "bold"),
        (f"{s['device'] if s else ''}  ", DIM),
        (f"seit {fmt_t(s['started']) if s else '-'}", DIM),
    )
    if t:
        kmh = t["speed"] * 3.6 if isinstance(t["speed"], (int, float)) and t["speed"] >= 0 else None
        line2 = Text(
            f"POS {num(t['lat'], '{:.5f}')}, {num(t['lon'], '{:.5f}')} ±{num(t['acc'])} m   "
            f"SPD {num(kmh)} km/h   HDG {num(t['heading'])}°   ALT {num(t['alt'])} m   "
            f"AKKU {num(t['battery'] * 100 if isinstance(t['battery'], float) else None)}%   {t['thermal'] or ''}"
        )
    else:
        line2 = Text("Noch keine GPS-Daten", style=DIM)
    return Panel(Group(line1, line2), title="SPOTTER // MONITOR", border_style=RED, box=box.SQUARE)


def env_panel(conn, sid):
    r = q(conn, "SELECT data FROM environment WHERE session=? ORDER BY t DESC LIMIT 1", (sid,))
    if not r:
        return Panel(Text("warte auf Daten…", style=DIM), title="UMGEBUNG", border_style=GREEN, box=box.SQUARE)
    d = json.loads(r[0]["data"])
    left = None
    if d.get("sunset_epoch"):
        sec = d["sunset_epoch"] - time.time()
        left = f"{int(sec // 3600)}:{int(sec % 3600 // 60):02d}:{int(sec % 60):02d}" if sec > 0 else "NACHT"
    lines = [
        f"WETTER  {num(d.get('temp_c'), '{:.1f}')}°C (gefühlt {num(d.get('apparent_c'), '{:.1f}')}°)  {d.get('weather', '-')}",
        f"        Regen heute {num(d.get('rain_prob_today'))}%  Wolken {num(d.get('cloud_cover'))}%  "
        f"Wind {num(d.get('wind_kmh'))} km/h {d.get('wind_dir', '')}  Feuchte {num(d.get('humidity'))}%",
        f"SONNE   {num(d.get('sun_elev'), '{:.1f}')}° {d.get('sun_cardinal', '')}  Untergang {d.get('sunset_local', '-')}"
        f"  Restlicht {left or '-'}",
        f"ORT     {d.get('road') or '-'}, {d.get('place') or '-'} {d.get('postcode') or ''}",
        f"STRASSE {d.get('highway') or '-'}  Limit {d.get('maxspeed') or '-'}  Spuren {d.get('lanes') or '-'}"
        f"  Belag {d.get('surface') or '-'}",
    ]
    return Panel(Text("\n".join(lines)), title="UMGEBUNG", border_style=GREEN, box=box.SQUARE)


def host_panel(conn, sid):
    r = q(conn, "SELECT data FROM host WHERE session=? ORDER BY t DESC LIMIT 1", (sid,))
    if not r:
        return Panel(Text("Host-Scan in der App starten", style=DIM), title="HOST VEHICLE",
                     border_style=RED, box=box.SQUARE)
    d = json.loads(r[0]["data"])
    conf = float(d.get("confidence") or 0)
    bar = "█" * int(conf * 20) + "░" * (20 - int(conf * 20))
    lines = [f"{e['label']:<18} {e['detail']}" for e in d.get("evidence", [])[-6:]]
    lines.append(f"MATCH  {d.get('make', '')} {d.get('model', '')} {d.get('generation', '')}".upper())
    lines.append(f"CONF   {bar} {conf:.2f}  {'LOCKED' if d.get('locked') else 'ID IN PROGRESS'}")
    return Panel(Text("\n".join(lines)), title="HOST VEHICLE", border_style=RED, box=box.SQUARE)


def tracks_table(conn, sid, limit):
    rows = q(conn, "SELECT * FROM tracks WHERE session=? AND kind='vehicle' ORDER BY last_seen DESC LIMIT ?",
             (sid, limit))
    t = Table(box=box.SIMPLE_HEAD, expand=True, header_style="bold " + RED)
    for col in ("ID", "KLASSE", "MARKE / MODELL", "GEN / JAHRE", "FARBE", "STATUS", "DIST", "MIN", "GESEHEN",
                "DAUER", "ID-QUAL."):
        t.add_column(col, no_wrap=True)
    now = time.time()
    for r in rows:
        info = json.loads(r["info"]) if r["info"] else {}
        status = r["info_status"] or ("-" if not r["crop"] else "pending")
        live = now - r["last_seen"] < 3
        mm = f"{info.get('make', '')} {info.get('model', '')}".strip() if info else {
            "pending": "…analysiere", "budget": "Tageslimit", "disabled": "Vision aus",
            "refused": "abgelehnt", "error": "Fehler", "not_vehicle": "kein Fahrzeug"}.get(status, "-")
        gen = " ".join(x for x in (info.get("generation"), info.get("years")) if x and x != "unknown")
        motion = r["motion"] or ""
        if motion in ("EGO-MOTION", "UNKNOWN", "") and info.get("status_guess"):
            motion = info["status_guess"].upper()
        t.add_row(
            Text(r["code"], style="bold" if live else DIM),
            r["label"] or "-", mm, gen or "-", (info.get("color") or "-"), motion or "-",
            num(r["dist_m"], "{:.0f} m"), num(r["min_dist_m"], "{:.0f} m"), fmt_t(r["first_seen"]),
            f"{r['last_seen'] - r['first_seen']:.0f}s", (info.get("id_confidence") or "-").upper(),
        )
    return Panel(t, title="TRACKS (Fahrzeuge)", border_style=RED, box=box.SQUARE)


def stats_panel(conn, sid):
    where, args = ("session=?", (sid,)) if sid else ("1=1", ())
    rows = q(conn, f"SELECT kind, label, info, motion FROM tracks WHERE {where}", args)
    veh = [r for r in rows if r["kind"] == "vehicle"]
    infos = [json.loads(r["info"]) for r in veh if r["info"]]
    makes = Counter(i.get("make", "?").upper() for i in infos if i.get("make") not in (None, "unknown"))
    colors = Counter(i.get("color", "?").upper() for i in infos if i.get("color") not in (None, "unknown"))
    fuels = Counter(i.get("fuel_type", "?").upper() for i in infos)
    lines = [
        f"FAHRZEUGE {len(veh)}   IDENTIFIZIERT {len(infos)}   PERSONEN {sum(r['kind'] == 'person' for r in rows)}"
        f"   OBJEKTE {sum(r['kind'] == 'object' for r in rows)}",
        "MARKEN    " + ", ".join(f"{k} {v}" for k, v in makes.most_common(6)),
        "FARBEN    " + ", ".join(f"{k} {v}" for k, v in colors.most_common(6)),
        "ANTRIEB   " + ", ".join(f"{k} {v}" for k, v in fuels.most_common(5)),
    ]
    calls = q(conn, "SELECT COUNT(*) AS n FROM vision_calls WHERE t >= ?",
              (datetime.now().replace(hour=0, minute=0, second=0).timestamp(),))[0]["n"]
    lines.append(f"VISION    {calls}/{config.MAX_CALLS_PER_DAY} Aufrufe heute")
    return Panel(Text("\n".join(lines)), title="STATISTIK", border_style=AMBER, box=box.SQUARE)


def events_panel(conn, sid, limit):
    rows = q(conn, "SELECT * FROM events WHERE session=? ORDER BY t DESC LIMIT ?", (sid, limit))
    colors = {"NEW": "white", "ID": GREEN, "HOST": RED, "LINK": AMBER}
    text = Text()
    for r in reversed(rows):
        text.append(f"{fmt_t(r['t'])} ", style=DIM)
        text.append(f"{r['kind']:<5} ", style=colors.get(r["kind"], "white"))
        text.append(r["text"] + "\n")
    return Panel(text, title="EREIGNISSE", border_style=DIM, box=box.SQUARE)


def render(conn, args):
    sid = args.session
    if not sid:
        r = q(conn, "SELECT id FROM sessions ORDER BY last_seen DESC LIMIT 1")
        sid = r[0]["id"] if r else None
    if not sid:
        return Panel("Noch keine Session. Starte server.py und verbinde die App.", title="SPOTTER")
    layout = Layout()
    layout.split_column(
        Layout(header(conn, sid), size=4),
        Layout(name="mid", size=9),
        Layout(tracks_table(conn, sid, args.rows), name="tracks"),
        Layout(name="bottom", size=10),
    )
    layout["mid"].split_row(Layout(env_panel(conn, sid), ratio=3), Layout(host_panel(conn, sid), ratio=2))
    layout["bottom"].split_row(Layout(stats_panel(conn, None if args.all else sid), ratio=1),
                               Layout(events_panel(conn, sid, 8), ratio=1))
    return layout


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # symbols like ● ░ █ on older Windows consoles
    p = argparse.ArgumentParser()
    p.add_argument("--session", help="Session-ID (Standard: neueste)")
    p.add_argument("--all", action="store_true", help="Statistik über alle Sessions")
    p.add_argument("--rows", type=int, default=14)
    args = p.parse_args()
    if not config.DB_PATH.exists():
        print("Keine Datenbank gefunden – starte zuerst server.py.")
        return
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    with Live(render(conn, args), refresh_per_second=2, screen=True) as live:
        try:
            while True:
                time.sleep(0.5)
                live.update(render(conn, args))
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
