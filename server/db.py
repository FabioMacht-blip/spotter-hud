"""SQLite storage. WAL mode so monitor.py can read while the server writes."""
import hashlib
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
CREATE TABLE IF NOT EXISTS alarms (
    id INTEGER PRIMARY KEY AUTOINCREMENT, session TEXT, t REAL, last_t REAL, count INTEGER,
    kind TEXT, severity INTEGER, text TEXT, state TEXT, result TEXT, note TEXT, updated REAL, lat REAL, lon REAL
);
CREATE INDEX IF NOT EXISTS alarms_t ON alarms(t);
CREATE INDEX IF NOT EXISTS tracks_t ON tracks(first_seen);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT, t REAL, actor TEXT, action TEXT, detail TEXT, hash TEXT
);
CREATE TABLE IF NOT EXISTS mistakes (
    id INTEGER PRIMARY KEY AUTOINCREMENT, session TEXT, t REAL, kind TEXT, label TEXT, was TEXT, conf REAL,
    data TEXT, picture TEXT, verdict TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS mistakes_t ON mistakes(t);
CREATE TABLE IF NOT EXISTS roads (t REAL, cam TEXT, place TEXT, data TEXT);
CREATE INDEX IF NOT EXISTS roads_t ON roads(t);
CREATE TABLE IF NOT EXISTS quality (t REAL, session TEXT, data TEXT);
CREATE INDEX IF NOT EXISTS quality_t ON quality(t);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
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
        self.conn.execute("PRAGMA synchronous=NORMAL")     # safe with WAL, and far fewer waits for the disk
        self.conn.executescript(SCHEMA)
        self.lock = threading.Lock()

    def _x(self, sql, args=()):
        with self.lock:
            return self.conn.execute(sql, args)

    def _one(self, sql, args=()):
        with self.lock:
            return self.conn.execute(sql, args).fetchone()

    def _all(self, sql, args=()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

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

    # alarms ---------------------------------------------------------------------
    ALARM_MERGE_S = 90   # same kind and text start again within this time: one alarm, counted up

    def raise_alarm(self, sid: str, kind: str, severity: int, text: str, pos=None) -> dict:
        now = time.time()
        group = text.split(" // ")[0]
        last = self._one("SELECT * FROM alarms WHERE session=? AND kind=? AND state != 'closed' AND last_t > ? "
                         "ORDER BY id DESC LIMIT 1", (sid, kind, now - self.ALARM_MERGE_S))
        if last and last["text"].split(" // ")[0] == group:
            self._x("UPDATE alarms SET last_t=?, count=count+1, text=? WHERE id=?", (now, text, last["id"]))
            return self.alarm(last["id"])
        lat, lon = pos if pos else (None, None)
        aid = self._x("INSERT INTO alarms(session, t, last_t, count, kind, severity, text, state, result, note, "
                      "updated, lat, lon) VALUES(?,?,?,1,?,?,?,'new','','',?,?,?)",
                      (sid, now, now, kind, severity, text, now, lat, lon)).lastrowid
        return self.alarm(aid)

    def alarm(self, aid: int) -> dict | None:
        r = self._one("SELECT * FROM alarms WHERE id=?", (aid,))
        return dict(r) if r else None

    def alarms(self, a: float, b: float) -> list[dict]:
        return self._all("SELECT * FROM alarms WHERE t >= ? AND t < ? ORDER BY t DESC LIMIT 1000", (a, b))

    def open_alarms(self) -> int:
        return self._one("SELECT COUNT(*) AS n FROM alarms WHERE state='new'")["n"]

    def new_alarm_days(self) -> list[dict]:
        return self._all("SELECT date(t, 'unixepoch', 'localtime') AS day, COUNT(*) AS n FROM alarms "
                         "WHERE state='new' GROUP BY day ORDER BY day DESC LIMIT 14")

    def update_alarm(self, aid: int, state: str, result: str, note: str) -> dict:
        self._x("UPDATE alarms SET state=?, result=?, note=?, updated=? WHERE id=?",
                (state, result, note, time.time(), aid))
        return self.alarm(aid)

    # day overview and search (one day at a time, people are only counted) ---------------
    def day_stats(self, a: float, b: float) -> dict:
        rows = self._all("SELECT CAST((first_seen - ?) / 900 AS INTEGER) AS slot, kind, COUNT(*) AS n FROM tracks "
                         "WHERE first_seen >= ? AND first_seen < ? GROUP BY slot, kind", (a, a, b))
        labels = self._all("SELECT label, COUNT(*) AS n FROM tracks WHERE first_seen >= ? AND first_seen < ? "
                           "AND kind='vehicle' GROUP BY label ORDER BY n DESC", (a, b))
        seen = self._one("SELECT SUM(MAX(0, MIN(last_seen, ?) - MAX(started, ?))) AS s FROM sessions "
                         "WHERE last_seen >= ? AND started < ?", (b, a, a, b))
        return {"slots": rows, "labels": labels, "active_s": seen["s"] or 0}

    def find_tracks(self, a: float, b: float, kind: str, label: str, color: str, motion: str, q: str) -> dict:
        rows = self._all("SELECT session, track, code, label, first_seen, last_seen, max_conf, motion, min_dist_m, "
                         "crop, info, info_status FROM tracks WHERE kind=? AND first_seen >= ? AND first_seen < ? "
                         "ORDER BY first_seen DESC", (kind, a, b))
        hits, labels, colors = [], set(), set()
        for r in rows:
            info = json.loads(r.pop("info") or "{}")
            c = str(info.get("color") or "").lower()
            labels.add(r["label"])
            if c and c != "unknown":
                colors.add(c)
            text = " ".join(str(info.get(k) or "") for k in ("make", "model", "generation", "body_style", "color"))
            if (label and r["label"] != label) or (color and c != color) or (motion and r["motion"] != motion):
                continue
            if q and not all(w in f"{text} {r['label']} {r['code']}".lower() for w in q.split()):
                continue
            r["crop"] = bool(r["crop"])
            r["info"] = {k: info.get(k) for k in ("make", "model", "generation", "years", "color", "body_style",
                                                  "id_confidence")} if info else None
            hits.append(r)
        return {"total": len(hits), "hits": hits[:200], "labels": sorted(labels), "colors": sorted(colors)}

    # settings, audit log ------------------------------------------------------------
    # mistakes the watchdog has noted -------------------------------------------------
    @staticmethod
    def _mistake(r) -> dict:
        return {k: r[k] for k in ("id", "t", "kind", "label", "was", "conf", "picture", "verdict")} | json.loads(r["data"])

    def add_mistake(self, session: str, t: float, m: dict, picture: str | None) -> dict:
        more = {k: m[k] for k in ("box", "px", "seconds", "light", "sharp", "people", "cars", "place", "src") if k in m}
        n = self._x("INSERT INTO mistakes(session, t, kind, label, was, conf, data, picture) VALUES(?,?,?,?,?,?,?,?)",
                    (session, t, m["kind"], m["label"], m.get("was", ""), m["conf"], json.dumps(more), picture)).lastrowid
        return self.mistake(n)

    def mistake(self, mid: int) -> dict | None:
        r = self._one("SELECT * FROM mistakes WHERE id=?", (mid,))
        return self._mistake(r) if r else None

    def mistakes(self, a: float, b: float, n: int = 500, road=False) -> list[dict]:
        """Of the phone, or those of the street test (roads.py)."""
        return [self._mistake(r) for r in self._all("SELECT * FROM mistakes WHERE t >= ? AND t < ? AND (session LIKE 'road:%') = ? ORDER BY t DESC LIMIT ?", (a, b, road, n))]

    def judge_mistake(self, mid: int, verdict: str):
        self._x("UPDATE mistakes SET verdict=? WHERE id=?", (verdict, mid))

    def verdicts(self, road=False) -> list[tuple]:
        """What people said to the last 200 judged ones: (kind, right, wrong)."""
        return [(r["kind"], r["r"], r["w"]) for r in self._all(
            "SELECT kind, SUM(verdict='right') AS r, SUM(verdict='wrong') AS w FROM (SELECT kind, verdict FROM mistakes WHERE verdict<>'' AND (session LIKE 'road:%') = ? ORDER BY id DESC LIMIT 200) GROUP BY kind", (road,))]

    def forget_picture(self, picture: str):
        self._x("UPDATE mistakes SET picture=NULL WHERE picture=?", (picture,))

    # street test -------------------------------------------------------------------
    def add_road(self, t: float, cam: str, place: str, data: dict):
        self._x("INSERT INTO roads VALUES(?,?,?,?)", (t, cam, place, json.dumps(data)))

    def roads(self, a: float, b: float) -> list[dict]:
        return [{"t": r["t"], "cam": r["cam"], "place": r["place"], **json.loads(r["data"])} for r in self._all("SELECT * FROM roads WHERE t >= ? AND t < ? ORDER BY t", (a, b))]

    # hit rate of the phone, one row per minute (quality.py) ------------------------------
    def add_quality(self, t: float, session: str, data: dict):
        self._x("INSERT INTO quality VALUES(?,?,?)", (t, session, json.dumps(data)))

    def quality(self, a: float, b: float) -> list[dict]:
        return [{"t": r["t"], "session": r["session"], **json.loads(r["data"])} for r in self._all("SELECT * FROM quality WHERE t >= ? AND t < ? ORDER BY t", (a, b))]

    def setting(self, key: str, default: str) -> str:
        r = self._one("SELECT value FROM settings WHERE key=?", (key,))
        return r["value"] if r else default

    def set_setting(self, key: str, value: str):
        self._x("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    @staticmethod
    def _audit_hash(prev: str, t: float, actor: str, action: str, detail: str) -> str:
        return hashlib.sha256(json.dumps([prev, t, actor, action, detail]).encode()).hexdigest()

    def audit(self, actor: str, action: str, detail: str):
        """Append-only log; every entry includes the hash of the one before, so later edits show."""
        with self.lock:
            last = self.conn.execute("SELECT hash FROM audit ORDER BY id DESC LIMIT 1").fetchone()
            t = time.time()
            h = self._audit_hash(last["hash"] if last else "", t, actor, action, detail)
            self.conn.execute("INSERT INTO audit(t, actor, action, detail, hash) VALUES(?,?,?,?,?)",
                              (t, actor, action, detail, h))

    def audit_log(self, n: int) -> list[dict]:
        return self._all("SELECT id, t, actor, action, detail FROM audit ORDER BY id DESC LIMIT ?", (n,))

    def audit_ok(self) -> bool:
        prev = ""
        for r in self._all("SELECT * FROM audit ORDER BY id"):
            if r["hash"] != self._audit_hash(prev, r["t"], r["actor"], r["action"], r["detail"]):
                return False
            prev = r["hash"]
        return True

    # retention ----------------------------------------------------------------------
    TIMED = {"telemetry": "t", "environment": "t", "host": "t", "events": "t", "searches": "t",
             "tracks": "last_seen", "alarms": "last_t", "mistakes": "t", "roads": "t", "quality": "t"}

    def oldest(self) -> float | None:
        return self._one("SELECT MIN(started) AS t FROM sessions")["t"]

    def count_before(self, t: float) -> int:
        return sum(self._one(f"SELECT COUNT(*) AS n FROM {tab} WHERE {col} < ?", (t,))["n"]
                   for tab, col in self.TIMED.items())

    def delete_before(self, t: float, data_dir: Path) -> int:
        """Delete everything older than t, pictures included."""
        n = 0
        for r in self._all("SELECT crop FROM tracks WHERE last_seen < ? AND crop IS NOT NULL", (t,)):
            (data_dir / r["crop"]).unlink(missing_ok=True)
        for r in self._all("SELECT picture FROM mistakes WHERE t < ? AND picture IS NOT NULL", (t,)):
            (data_dir / "mistakes" / r["picture"]).unlink(missing_ok=True)
        for tab, col in self.TIMED.items():
            n += self._x(f"DELETE FROM {tab} WHERE {col} < ?", (t,)).rowcount
        self._x("DELETE FROM sessions WHERE last_seen < ?", (t,))
        return n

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
