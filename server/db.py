"""SQLite storage. WAL mode so monitor.py can read while the server writes."""
import json
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY, started REAL, last_seen REAL, device TEXT, tz TEXT
);
CREATE TABLE IF NOT EXISTS telemetry (
    session TEXT, t REAL, lat REAL, lon REAL, acc REAL, speed REAL,
    course REAL, alt REAL, heading REAL, battery REAL, thermal TEXT
);
CREATE INDEX IF NOT EXISTS telemetry_s ON telemetry(session, t);
CREATE TABLE IF NOT EXISTS tracks (
    session TEXT, track INTEGER, code TEXT, kind TEXT, label TEXT,
    first_seen REAL, last_seen REAL, max_conf REAL, updates INTEGER,
    motion TEXT, dist_m REAL, min_dist_m REAL, closing REAL,
    lat REAL, lon REAL, crop TEXT, info TEXT, info_status TEXT,
    PRIMARY KEY (session, track)
);
CREATE TABLE IF NOT EXISTS environment (session TEXT, t REAL, data TEXT);
CREATE TABLE IF NOT EXISTS host (session TEXT, t REAL, data TEXT);
CREATE TABLE IF NOT EXISTS events (session TEXT, t REAL, kind TEXT, text TEXT);
CREATE TABLE IF NOT EXISTS vision_calls (t REAL, kind TEXT, ok INTEGER);
CREATE TABLE IF NOT EXISTS searches (session TEXT, track INTEGER, t REAL, subject TEXT, text TEXT, sources TEXT);
"""


def _fin(v):
    """Keep only finite numbers (the phone may send nulls)."""
    if isinstance(v, (int, float)) and v == v and abs(v) != float("inf"):
        return float(v)
    return None


class DB:
    def __init__(self, path: Path):
        path.parent.mkdir(exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)
        self.lock = threading.Lock()

    def _x(self, sql, args=()):
        with self.lock:
            return self.conn.execute(sql, args)

    def _one(self, sql, args=()):
        with self.lock:
            return self.conn.execute(sql, args).fetchone()

    # sessions ---------------------------------------------------------------
    def session(self, sid: str, device: str, tz: str):
        now = time.time()
        self._x(
            "INSERT INTO sessions(id, started, last_seen, device, tz) VALUES(?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET last_seen=excluded.last_seen, device=excluded.device, tz=excluded.tz",
            (sid, now, now, device, tz),
        )

    def touch(self, sid: str):
        self._x("UPDATE sessions SET last_seen=? WHERE id=?", (time.time(), sid))

    # telemetry ----------------------------------------------------------------
    def telemetry(self, sid: str, m: dict):
        self._x(
            "INSERT INTO telemetry VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (sid, time.time(), _fin(m.get("lat")), _fin(m.get("lon")), _fin(m.get("acc")),
             _fin(m.get("speed")), _fin(m.get("course")), _fin(m.get("alt")),
             _fin(m.get("heading")), _fin(m.get("battery")), str(m.get("thermal") or "")),
        )

    # tracks -------------------------------------------------------------------
    def upsert_track(self, sid: str, it: dict, pos) -> bool:
        """Insert or update one tracked object. Returns True when the track is new."""
        tid = int(it["id"])
        now = time.time()
        existed = self._one("SELECT 1 FROM tracks WHERE session=? AND track=?", (sid, tid)) is not None
        dist = _fin(it.get("dist"))
        lat, lon = pos if pos else (None, None)
        self._x(
            """INSERT INTO tracks(session, track, code, kind, label, first_seen, last_seen, max_conf,
                   updates, motion, dist_m, min_dist_m, closing, lat, lon, info_status)
               VALUES(?,?,?,?,?,?,?,?,1,?,?,?,?,?,?,NULL)
               ON CONFLICT(session, track) DO UPDATE SET
                   label=excluded.label, last_seen=excluded.last_seen,
                   max_conf=MAX(tracks.max_conf, excluded.max_conf),
                   updates=tracks.updates + 1, motion=excluded.motion,
                   dist_m=excluded.dist_m,
                   min_dist_m=CASE WHEN excluded.dist_m IS NULL THEN tracks.min_dist_m
                                   WHEN tracks.min_dist_m IS NULL THEN excluded.dist_m
                                   ELSE MIN(tracks.min_dist_m, excluded.dist_m) END,
                   closing=excluded.closing,
                   lat=COALESCE(tracks.lat, excluded.lat), lon=COALESCE(tracks.lon, excluded.lon)""",
            (sid, tid, str(it.get("code", "")), str(it.get("kind", "")), str(it.get("label", "")),
             now, now, _fin(it.get("conf")) or 0.0, str(it.get("motion", "")), dist, dist,
             _fin(it.get("closing")), lat, lon),
        )
        return not existed

    def track_kind(self, sid: str, tid: int):
        r = self._one("SELECT kind FROM tracks WHERE session=? AND track=?", (sid, tid))
        return r["kind"] if r else None

    def track_row(self, sid: str, tid: int):
        return self._one("SELECT * FROM tracks WHERE session=? AND track=?", (sid, tid))

    def search(self, sid: str, tid: int, subject: str, text: str, sources: list):
        self._x("INSERT INTO searches VALUES(?,?,?,?,?,?)",
                (sid, tid, time.time(), subject, text, json.dumps(sources)))

    def set_crop(self, sid: str, tid: int, path: str):
        self._x("UPDATE tracks SET crop=?, info_status='pending' WHERE session=? AND track=?", (path, sid, tid))

    def set_info(self, sid: str, tid: int, status: str, info: dict | None):
        self._x(
            "UPDATE tracks SET info_status=?, info=COALESCE(?, info) WHERE session=? AND track=?",
            (status, json.dumps(info) if info else None, sid, tid),
        )

    # environment / host / events ----------------------------------------------
    def environment(self, sid: str, data: dict):
        self._x("INSERT INTO environment VALUES(?,?,?)", (sid, time.time(), json.dumps(data)))

    def host(self, sid: str, data: dict):
        self._x("INSERT INTO host VALUES(?,?,?)", (sid, time.time(), json.dumps(data)))

    def event(self, sid: str, kind: str, text: str):
        self._x("INSERT INTO events VALUES(?,?,?,?)", (sid, time.time(), kind, text))

    # budget -------------------------------------------------------------------
    def vision_call(self, kind: str, ok: bool):
        self._x("INSERT INTO vision_calls VALUES(?,?,?)", (time.time(), kind, int(ok)))

    def vision_calls_today(self, kind: str | None = None) -> int:
        midnight = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        if kind:
            r = self._one("SELECT COUNT(*) AS n FROM vision_calls WHERE t >= ? AND kind = ?", (midnight, kind))
        else:
            r = self._one("SELECT COUNT(*) AS n FROM vision_calls WHERE t >= ?", (midnight,))
        return int(r["n"]) if r else 0
