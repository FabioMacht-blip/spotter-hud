"""Environment data around the phone: sun (computed locally), weather, street/place, speed limit."""
import asyncio
import logging
import math
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import httpx
from astral import Observer
from astral.sun import azimuth, elevation, sun

import config

log = logging.getLogger("spotter.env")

WMO = {
    0: "CLEAR", 1: "MAINLY CLEAR", 2: "PARTLY CLOUDY", 3: "OVERCAST", 45: "FOG", 48: "RIME FOG",
    51: "LIGHT DRIZZLE", 53: "DRIZZLE", 55: "DENSE DRIZZLE", 56: "FREEZING DRIZZLE", 57: "FREEZING DRIZZLE",
    61: "LIGHT RAIN", 63: "RAIN", 65: "HEAVY RAIN", 66: "FREEZING RAIN", 67: "FREEZING RAIN",
    71: "LIGHT SNOW", 73: "SNOW", 75: "HEAVY SNOW", 77: "SNOW GRAINS", 80: "RAIN SHOWERS",
    81: "RAIN SHOWERS", 82: "VIOLENT SHOWERS", 85: "SNOW SHOWERS", 86: "SNOW SHOWERS",
    95: "THUNDERSTORM", 96: "THUNDERSTORM + HAIL", 99: "THUNDERSTORM + HAIL",
}
# Public Overpass servers in Europe, tried in order (they are sometimes slow or down). They get the position, so only
# servers of the OpenStreetMap community are used.
OVERPASS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]
CARDINALS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]


def cardinal(deg: float | None) -> str:
    if deg is None:
        return "-"
    return CARDINALS[int((deg % 360) / 22.5 + 0.5) % 16]


def haversine_m(a, b) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(h))


def sun_info(lat: float, lon: float, tz: str) -> dict:
    try:
        zone = ZoneInfo(tz)
    except Exception:
        zone = timezone.utc
    now = datetime.now(timezone.utc)
    obs = Observer(latitude=lat, longitude=lon)
    out = {
        "sun_elev": round(elevation(obs, now), 1),
        "sun_az": round(azimuth(obs, now), 0),
    }
    out["sun_cardinal"] = cardinal(out["sun_az"])
    try:
        s = sun(obs, date=now.astimezone(zone).date(), tzinfo=zone)
        out["sunrise_epoch"] = s["sunrise"].timestamp()
        out["sunset_epoch"] = s["sunset"].timestamp()
        out["sunset_local"] = s["sunset"].strftime("%H:%M")
    except ValueError:  # polar day / night
        pass
    return out


class EnvService:
    """Per-connection cache; refreshes each source on its own schedule and when the phone has moved."""

    WEATHER_EVERY = 600
    PLACE_EVERY = 20
    PLACE_MOVE_M = 60

    def __init__(self):
        self.data: dict = {}
        self.weather_at = 0.0
        self.weather_pos = None
        self.place_at = 0.0
        self.place_pos = None
        self.http = httpx.AsyncClient(timeout=10, headers={"User-Agent": config.USER_AGENT})
        self.road_task: asyncio.Task | None = None
        self.road_pause_until = 0.0
        self.overpass_order = list(OVERPASS)

    async def close(self):
        if self.road_task:
            self.road_task.cancel()
        await self.http.aclose()

    async def refresh(self, pos, tz: str) -> dict:
        lat, lon = pos
        self.data.update(sun_info(lat, lon, tz))
        if not config.ONLINE_LOOKUPS:
            return self.data
        now = time.time()
        if now - self.weather_at > self.WEATHER_EVERY or (
                self.weather_pos and haversine_m(self.weather_pos, pos) > 5000):
            self.weather_at, self.weather_pos = now, pos
            await self._weather(lat, lon)
        if now - self.place_at > self.PLACE_EVERY and (
                self.place_pos is None or haversine_m(self.place_pos, pos) > self.PLACE_MOVE_M):
            self.place_at, self.place_pos = now, pos
            await self._place(lat, lon)
            # Overpass can take a while; it updates self.data in the background for the next push.
            if (self.road_task is None or self.road_task.done()) and now >= self.road_pause_until:
                self.road_task = asyncio.create_task(self._road(lat, lon))
        return self.data

    async def _weather(self, lat, lon):
        try:
            r = await self.http.get("https://api.open-meteo.com/v1/forecast", params={
                "latitude": round(lat, 2), "longitude": round(lon, 2), "timezone": "auto", "forecast_days": 1,
                "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,"
                           "cloud_cover,wind_speed_10m,wind_direction_10m,is_day",
                "daily": "precipitation_probability_max",
            })
            r.raise_for_status()
            j = r.json()
            c = j.get("current", {})
            daily = j.get("daily", {}).get("precipitation_probability_max") or [None]
            self.data.update({
                "temp_c": c.get("temperature_2m"),
                "apparent_c": c.get("apparent_temperature"),
                "humidity": c.get("relative_humidity_2m"),
                "weather": WMO.get(c.get("weather_code"), "UNKNOWN"),
                "cloud_cover": c.get("cloud_cover"),
                "wind_kmh": c.get("wind_speed_10m"),
                "wind_dir": cardinal(c.get("wind_direction_10m")),
                "is_day": bool(c.get("is_day")),
                "rain_prob_today": daily[0],
            })
        except (httpx.HTTPError, ValueError) as e:
            log.warning("weather lookup failed: %s", e)

    async def _place(self, lat, lon):
        try:
            r = await self.http.get("https://nominatim.openstreetmap.org/reverse", params={
                "format": "jsonv2", "lat": round(lat, 4), "lon": round(lon, 4), "zoom": 17, "addressdetails": 1})
            r.raise_for_status()
            a = r.json().get("address", {})
            self.data["road"] = a.get("road") or a.get("pedestrian") or a.get("path")
            self.data["place"] = (a.get("suburb") or a.get("city_district") or a.get("village")
                                  or a.get("town") or a.get("city"))
            self.data["city"] = a.get("city") or a.get("town") or a.get("village")
            self.data["postcode"] = a.get("postcode")
        except (httpx.HTTPError, ValueError) as e:
            log.warning("place lookup failed: %s", e)

    async def _road(self, lat, lon):
        q = f'[out:json][timeout:15];way(around:30,{lat:.4f},{lon:.4f})["highway"];out tags 6;'
        for url in list(self.overpass_order):
            try:
                r = await self.http.post(url, data={"data": q}, timeout=20)
                r.raise_for_status()
                elements = r.json().get("elements", [])
            except (httpx.HTTPError, ValueError) as e:
                log.info("overpass %s failed (%s), trying next", url.split("/")[2], type(e).__name__)
                # Move the failing server to the end so the next lookup starts with a working one.
                self.overpass_order.remove(url)
                self.overpass_order.append(url)
                continue
            ways = [e.get("tags", {}) for e in elements]
            best = next((w for w in ways if "maxspeed" in w), ways[0] if ways else {})
            self.data["maxspeed"] = best.get("maxspeed")
            self.data["highway"] = best.get("highway")
            self.data["lanes"] = best.get("lanes")
            self.data["surface"] = best.get("surface")
            if best.get("name"):
                self.data["road"] = self.data.get("road") or best["name"]
            return
        self.road_pause_until = time.time() + 300
        log.warning("speed-limit lookup failed on all Overpass servers, pausing 5 min")
