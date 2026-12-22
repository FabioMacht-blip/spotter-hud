"""What is in the sky above the phone: aircraft (public ADS-B data) and satellites (CelesTrak orbits + SGP4).

Aircraft broadcast their position openly (ADS-B); community networks such as adsb.lol and airplanes.live
publish it. Only the phone's position rounded to ~1 km is sent to them. Satellite orbits are downloaded
from CelesTrak at most every 12 hours and propagated locally.
"""
import asyncio
import logging
import math
import time

import httpx
import numpy as np
from sgp4.api import Satrec, SatrecArray, jday

import config

log = logging.getLogger("spotter.sky")

AIRCRAFT_SOURCES = [
    "https://api.adsb.lol/v2/point/{lat}/{lon}/{nm}",
    "https://api.airplanes.live/v2/point/{lat}/{lon}/{nm}",
]
ROUTE_URL = "https://api.adsb.lol/api/0/routeset"
# CelesTrak is sometimes very slow over HTTPS; plain HTTP is tried as a second option (public data only).
TLE_URLS = ["https://celestrak.org/NORAD/elements/gp.php?GROUP={group}&FORMAT=tle",
            "http://celestrak.org/NORAD/elements/gp.php?GROUP={group}&FORMAT=tle"]
# Fallback for the ISS and amateur satellites if CelesTrak is down.
AMSAT_URL = "https://www.amsat.org/tle/current/nasabare.txt"
TLE_GROUPS = ["stations", "visual", "starlink"]
TLE_MAX_AGE = 12 * 3600
RADIUS_NM = 40                 # ~74 km around the phone
MIN_ELEVATION = 8.0            # degrees above the horizon
MAX_SATELLITES = 40
SAMPLE_OFFSETS = [0, 5, 10, 15, 20]   # seconds; the app interpolates between them
EARTH_A = 6378.137
EARTH_E2 = 6.69437999014e-3


def _geodetic_to_ecef(lat, lon, alt_km):
    lat, lon = math.radians(lat), math.radians(lon)
    n = EARTH_A / math.sqrt(1 - EARTH_E2 * math.sin(lat) ** 2)
    return np.array([
        (n + alt_km) * math.cos(lat) * math.cos(lon),
        (n + alt_km) * math.cos(lat) * math.sin(lon),
        (n * (1 - EARTH_E2) + alt_km) * math.sin(lat),
    ])


def _gmst(jd_ut1: np.ndarray) -> np.ndarray:
    """Greenwich mean sidereal time in radians (IAU 1982)."""
    t = (jd_ut1 - 2451545.0) / 36525.0
    sec = 67310.54841 + (876600.0 * 3600 + 8640184.812866) * t + 0.093104 * t ** 2 - 6.2e-6 * t ** 3
    return np.radians((sec % 86400) / 240.0)


class SkyService:
    def __init__(self):
        self.http = httpx.AsyncClient(timeout=12, headers={"User-Agent": config.USER_AGENT})
        self.routes: dict[str, tuple[float, str | None]] = {}
        self.sats: SatrecArray | None = None
        self.sat_meta: list[tuple[str, int, str]] = []
        self.tle_at = 0.0
        self.tle_lock = asyncio.Lock()
        self.tle_failed_at = 0.0
        self.tle_task: asyncio.Task | None = None

    async def close(self):
        await self.http.aclose()

    # aircraft ------------------------------------------------------------------
    async def aircraft(self, lat: float, lon: float) -> list[dict]:
        rlat, rlon = round(lat, 2), round(lon, 2)
        data = None
        for url in AIRCRAFT_SOURCES:
            try:
                r = await self.http.get(url.format(lat=rlat, lon=rlon, nm=RADIUS_NM))
                r.raise_for_status()
                data = r.json()
                break
            except (httpx.HTTPError, ValueError) as e:
                log.debug("ADS-B source failed (%s): %s", url.split("/")[2], e)
        if not data:
            return []
        out = []
        for a in data.get("ac") or []:
            alt = a.get("alt_geom", a.get("alt_baro"))
            if not isinstance(alt, (int, float)) or not isinstance(a.get("lat"), (int, float)) \
                    or not isinstance(a.get("lon"), (int, float)):
                continue  # on the ground or no position
            seen = float(a.get("seen_pos") or 0)
            gs = a.get("gs")
            track = a.get("track")
            la, lo = float(a["lat"]), float(a["lon"])
            if isinstance(gs, (int, float)) and isinstance(track, (int, float)) and seen > 0:
                d = gs * 0.514444 * seen   # move to "now"
                la += d * math.cos(math.radians(track)) / 111320
                lo += d * math.sin(math.radians(track)) / (111320 * math.cos(math.radians(la)))
            out.append({
                "hex": a.get("hex", ""),
                "callsign": (a.get("flight") or "").strip() or None,
                "reg": a.get("r"),
                "type": a.get("t"),
                "desc": a.get("desc"),
                "alt_m": round(alt * 0.3048),
                "gs_kmh": round(gs * 1.852) if isinstance(gs, (int, float)) else None,
                "track": track if isinstance(track, (int, float)) else None,
                "lat": la, "lon": lo,
            })
        await self._add_routes(out)
        return out

    async def _add_routes(self, planes: list[dict]):
        """Origin → destination per callsign (best effort, cached for 30 min)."""
        now = time.time()
        ask = [p for p in planes if p["callsign"] and now - self.routes.get(p["callsign"], (0, None))[0] > 1800]
        if ask:
            body = {"planes": [{"callsign": p["callsign"], "lat": p["lat"], "lng": p["lon"]} for p in ask[:40]]}
            try:
                r = await self.http.post(ROUTE_URL, json=body)
                r.raise_for_status()
                for item in r.json() or []:
                    cs = (item.get("callsign") or "").strip()
                    codes = item.get("_airport_codes_iata") or item.get("airport_codes")
                    if cs:
                        route = codes.replace("-", " → ") if isinstance(codes, str) and codes != "unknown" else None
                        self.routes[cs] = (now, route)
            except (httpx.HTTPError, ValueError, AttributeError) as e:
                log.debug("route lookup failed: %s", e)
                for p in ask:
                    self.routes[p["callsign"]] = (now, None)
        for p in planes:
            if p["callsign"]:
                p["route"] = self.routes.get(p["callsign"], (0, None))[1]

    # satellites ----------------------------------------------------------------
    async def _load_tles(self):
        async with self.tle_lock:
            now = time.time()
            if self.sats is not None and now - self.tle_at < TLE_MAX_AGE:
                return
            if now - self.tle_failed_at < 600:
                return
            sats, meta, seen = [], [], set()
            for group in TLE_GROUPS:
                cache = config.DATA / f"tle_{group}.txt"
                text = None
                if cache.exists() and now - cache.stat().st_mtime < TLE_MAX_AGE:
                    text = cache.read_text(encoding="utf-8")
                else:
                    urls = [u.format(group=group) for u in TLE_URLS]
                    if group == "stations":
                        urls.append(AMSAT_URL)
                    for url in urls:
                        try:
                            r = await self.http.get(url, timeout=120)
                            r.raise_for_status()
                            if "\n1 " in r.text:
                                text = r.text
                                cache.write_text(text, encoding="utf-8")
                                break
                        except httpx.HTTPError as e:
                            log.info("orbit download %s failed (%s), trying next", group, type(e).__name__)
                    if text is None:
                        log.warning("no orbit data for %s", group)
                        if cache.exists():
                            text = cache.read_text(encoding="utf-8")
                if not text:
                    continue
                lines = [ln.rstrip() for ln in text.splitlines() if ln.strip()]
                for i in range(0, len(lines) - 2, 3):
                    name, l1, l2 = lines[i], lines[i + 1], lines[i + 2]
                    if not (l1.startswith("1 ") and l2.startswith("2 ")):
                        continue
                    try:
                        norad = int(l1[2:7])      # new catalogue numbers may contain letters
                        if norad in seen:
                            continue
                        sats.append(Satrec.twoline2rv(l1, l2))
                        meta.append((name.strip(), norad, group))
                        seen.add(norad)
                    except Exception:
                        continue
                if sats:   # usable right away, before the slower groups have arrived
                    self.sats, self.sat_meta = SatrecArray(sats), list(meta)
            if sats:
                self.sats, self.sat_meta, self.tle_at = SatrecArray(sats), meta, now
                log.info("Loaded %d satellite orbits", len(sats))
            else:
                self.tle_failed_at = now

    async def satellites(self, lat: float, lon: float, alt_m: float) -> list[dict]:
        # Orbit downloads can take a minute: they run in the background and the sky view starts
        # with aircraft only.
        stale = self.sats is None or time.time() - self.tle_at > TLE_MAX_AGE
        if stale and (self.tle_task is None or self.tle_task.done()):
            self.tle_task = asyncio.create_task(self._load_tles())
        if self.sats is None:
            return []
        return await asyncio.to_thread(self._visible, lat, lon, alt_m)

    def _visible(self, lat: float, lon: float, alt_m: float) -> list[dict]:
        now = time.time()
        jd, fr = [], []
        for off in SAMPLE_OFFSETS:
            t = time.gmtime(now + off)
            j, f = jday(t.tm_year, t.tm_mon, t.tm_mday, t.tm_hour, t.tm_min, t.tm_sec + (now % 1))
            jd.append(j)
            fr.append(f)
        jd, fr = np.array(jd), np.array(fr)
        err, r_teme, _ = self.sats.sgp4(jd, fr)          # shapes (n, k) and (n, k, 3), km
        theta = _gmst(jd + fr)                             # (k,)
        c, s = np.cos(theta), np.sin(theta)
        x = r_teme[..., 0] * c + r_teme[..., 1] * s        # TEME -> ECEF (rotation about z)
        y = -r_teme[..., 0] * s + r_teme[..., 1] * c
        z = r_teme[..., 2]
        obs = _geodetic_to_ecef(lat, lon, alt_m / 1000)
        dx, dy, dz = x - obs[0], y - obs[1], z - obs[2]
        la, lo = math.radians(lat), math.radians(lon)
        east = -math.sin(lo) * dx + math.cos(lo) * dy
        north = -math.sin(la) * math.cos(lo) * dx - math.sin(la) * math.sin(lo) * dy + math.cos(la) * dz
        up = math.cos(la) * math.cos(lo) * dx + math.cos(la) * math.sin(lo) * dy + math.sin(la) * dz
        rng = np.sqrt(dx ** 2 + dy ** 2 + dz ** 2)
        el = np.degrees(np.arcsin(np.clip(up / rng, -1, 1)))
        az = (np.degrees(np.arctan2(east, north)) + 360) % 360

        ok = (err[:, 0] == 0) & (el[:, 0] >= MIN_ELEVATION)
        idx = np.nonzero(ok)[0]
        # ISS and the other bright ones first, then the highest Starlinks.
        idx = sorted(idx, key=lambda i: (self.sat_meta[i][1] != 25544, self.sat_meta[i][2] == "starlink", -el[i, 0]))
        out = []
        for i in idx[:MAX_SATELLITES]:
            name, norad, group = self.sat_meta[i]
            out.append({
                "name": name, "norad": norad, "group": group,
                "samples": [[float(SAMPLE_OFFSETS[k]), round(float(az[i, k]), 2), round(float(el[i, k]), 2),
                             round(float(rng[i, k]), 1)] for k in range(len(SAMPLE_OFFSETS))],
            })
        return out
