"""Settings for the Spotter server. Every value can be overridden with an environment variable."""
import os
import secrets
from pathlib import Path

BASE = Path(__file__).resolve().parent
DATA = BASE / "data"
CROPS = DATA / "crops"
DATA.mkdir(exist_ok=True)
CROPS.mkdir(exist_ok=True)
DB_PATH = DATA / "spotter.db"


def _token() -> str:
    """Shared secret the phone must send. Generated once and kept in data/token.txt."""
    env = os.environ.get("SPOTTER_TOKEN")
    if env:
        return env
    f = DATA / "token.txt"
    if f.exists():
        return f.read_text(encoding="utf-8").strip()
    t = secrets.token_urlsafe(9)
    f.write_text(t, encoding="utf-8")
    return t


TOKEN = _token()
HOST = os.environ.get("SPOTTER_HOST", "0.0.0.0")
PORT = int(os.environ.get("SPOTTER_PORT", "8765"))

# Claude vision (make/model of vehicles, host-vehicle identification)
VISION = os.environ.get("SPOTTER_VISION", "1") != "0"
MODEL = os.environ.get("SPOTTER_MODEL", "claude-opus-5-5")
EFFORT = os.environ.get("SPOTTER_EFFORT", "low")
MAX_CALLS_PER_DAY = int(os.environ.get("SPOTTER_MAX_CALLS_PER_DAY", "300"))
MAX_PARALLEL_CALLS = int(os.environ.get("SPOTTER_MAX_PARALLEL", "3"))
# Web search from the dossier (tap on a vehicle/object in the app). Uses Claude's web search tool,
# which costs extra per search on top of tokens. SPOTTER_SEARCH=0 switches it off.
SEARCH = os.environ.get("SPOTTER_SEARCH", "1") != "0"
SEARCH_EFFORT = os.environ.get("SPOTTER_SEARCH_EFFORT", "medium")
MAX_SEARCHES_PER_DAY = int(os.environ.get("SPOTTER_MAX_SEARCHES_PER_DAY", "40"))

# Weather (Open-Meteo), street/place (Nominatim), speed limit (Overpass / OpenStreetMap).
# These services receive the phone's GPS position. Set SPOTTER_LOOKUPS=0 to switch them off.
ONLINE_LOOKUPS = os.environ.get("SPOTTER_LOOKUPS", "1") != "0"
USER_AGENT = "spotter-hud/0.1 (private hobby project)"
