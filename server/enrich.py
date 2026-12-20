"""Claude vision: identifies vehicles from (already privacy-masked) crops, the user's own car from interior
frames, and looks up background information on a vehicle or object on the web (dossier search)."""
import asyncio
import base64
import json
import logging

import anthropic

import config
from db import DB

log = logging.getLogger("spotter.vision")

# Models that accept the server-side refusal fallback ("fallbacks": "default").
FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5-2", "claude-fable-5-1"}

PRIVACY_RULES = (
    "Privacy rules (always apply): never read, transcribe or guess license plate characters, even partially; "
    "plates and faces in the images are masked on purpose. Never describe or identify people. "
    "Only describe the vehicle itself."
)

VEHICLE_SYSTEM = (
    "You identify vehicles in photos for a hobby dashcam HUD. The image is a crop around one object that an "
    "on-device detector tagged (the tag is given). Identify make, model and generation as precisely as the "
    "image allows; use 'unknown' for anything you cannot tell. Keep every string short and in English, "
    "suited to a terse uppercase HUD (e.g. generation '2ND GEN', years '2017-22', vehicle_class "
    "'SUBCOMPACT SUV'). 'features' lists visible equipment or details such as roof rails, alloy wheels, "
    "tow hitch, sunroof, body kit, damage, dirt, stickers (max 6 items). status_guess: use context "
    "(parking bay, curb, motion blur, brake lights) to judge parked vs moving. confidence is 0..1 for the "
    "make+model guess. value_eur_min/max: typical used-market price range in Germany today for this "
    "model/generation in the visible condition, whole euros (0 if you cannot tell). "
    "If the crop is not a vehicle, set is_vehicle false.\n" + PRIVACY_RULES
)

VEHICLE_SCHEMA = {
    "type": "object",
    "properties": {
        "is_vehicle": {"type": "boolean"},
        "make": {"type": "string"},
        "model": {"type": "string"},
        "generation": {"type": "string"},
        "years": {"type": "string"},
        "color": {"type": "string"},
        "body_style": {"type": "string"},
        "vehicle_class": {"type": "string"},
        "status_guess": {"type": "string", "enum": ["parked", "moving", "unknown"]},
        "fuel_type": {"type": "string", "enum": ["gasoline", "diesel", "hybrid", "electric", "unknown"]},
        "condition": {"type": "string"},
        "view": {"type": "string", "enum": ["front", "rear", "side", "front-quarter", "rear-quarter", "unknown"]},
        "features": {"type": "array", "items": {"type": "string"}},
        "id_confidence": {"type": "string", "enum": ["high", "probable", "low"]},
        "confidence": {"type": "number"},
        "value_eur_min": {"type": "integer"},
        "value_eur_max": {"type": "integer"},
    },
    "required": [
        "is_vehicle", "make", "model", "generation", "years", "color", "body_style", "vehicle_class",
        "status_guess", "fuel_type", "condition", "view", "features", "id_confidence", "confidence",
        "value_eur_min", "value_eur_max",
    ],
    "additionalProperties": False,
}

HOST_SYSTEM = (
    "The user films from inside their own car (the 'host vehicle') and wants the HUD to work out which car "
    "it is from interior clues: steering-wheel badge, gauge cluster, infotainment screen, shifter, climate "
    "controls, seats, dashboard shape, door panels. You get one new frame plus the evidence collected so far. "
    "Add only NEW evidence visible in this frame (short uppercase label like 'WHEEL BADGE' and a terse detail "
    "like 'DODGE LOGO'; empty list if nothing new). Then give your best overall make/model/generation guess "
    "using all evidence, with confidence 0..1 (use 'unknown' if there is no basis yet).\n" + PRIVACY_RULES
)

HOST_SCHEMA = {
    "type": "object",
    "properties": {
        "new_evidence": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"label": {"type": "string"}, "detail": {"type": "string"}},
                "required": ["label", "detail"],
                "additionalProperties": False,
            },
        },
        "make": {"type": "string"},
        "model": {"type": "string"},
        "generation": {"type": "string"},
        "confidence": {"type": "number"},
    },
    "required": ["new_evidence", "make", "model", "generation", "confidence"],
    "additionalProperties": False,
}


SEARCH_SYSTEM = (
    "You research a vehicle or a street object for a hobby dashcam HUD app. The user tapped it in the live view "
    "and wants useful background information from the web. First pin down what it is (use the photo and the "
    "known identification), then search the web. Write the answer in German, plain text without markdown "
    "headings or tables, at most about 180 words.\n"
    "For a vehicle cover, where the sources allow: exact model/generation and build years, typical engines "
    "and power, drivetrain, dimensions, new price range and typical used price in Germany, known weak spots "
    "or recalls, and one or two notable facts. For an object (sign, hydrant, bench, animal, ...) explain what "
    "it is, what it is for and anything notable.\n"
    "Start the answer with one line 'BETREFF: <short name of what you identified>'.\n"
    "Never research the owner, the driver, the license plate or the location of this specific vehicle; only "
    "the vehicle type. " + PRIVACY_RULES
)


def _sources(content) -> list[dict]:
    """URLs from citations and search results, deduplicated, citations first."""
    seen, out = set(), []

    def add(url, title):
        if url and url not in seen and len(out) < 8:
            seen.add(url)
            out.append({"url": url, "title": title or url})

    for b in content:
        for c in getattr(b, "citations", None) or []:
            add(getattr(c, "url", None), getattr(c, "title", None))
    for b in content:
        if getattr(b, "type", "") == "web_search_tool_result" and isinstance(getattr(b, "content", None), list):
            for r in b.content:
                add(getattr(r, "url", None), getattr(r, "title", None))
    return out


class Vision:
    def __init__(self, db: DB):
        self.db = db
        self.enabled = config.VISION
        self.client = anthropic.AsyncAnthropic() if self.enabled else None
        self.sem = asyncio.Semaphore(config.MAX_PARALLEL_CALLS)
        self.disabled_reason = None if self.enabled else "SPOTTER_VISION=0"

    def searches_today(self) -> int:
        return self.db.vision_calls_today("search")

    def available(self) -> bool:
        return self.enabled and self.db.vision_calls_today() < config.MAX_CALLS_PER_DAY

    async def _ask(self, kind: str, system: str, jpeg: bytes, text: str, schema: dict) -> dict:
        """One structured-output request. Returns {'status': ...} plus the parsed fields on success."""
        if not self.enabled:
            return {"status": "disabled"}
        if self.db.vision_calls_today() >= config.MAX_CALLS_PER_DAY:
            return {"status": "budget"}
        content = [
            {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                          "data": base64.standard_b64encode(jpeg).decode("ascii")}},
            {"type": "text", "text": text},
        ]
        kwargs = dict(
            model=config.MODEL,
            max_tokens=4000,
            system=system,
            messages=[{"role": "user", "content": content}],
            output_config={"effort": config.EFFORT, "format": {"type": "json_schema", "schema": schema}},
        )
        async with self.sem:
            try:
                if config.MODEL in FALLBACK_MODELS:
                    resp = await self.client.beta.messages.create(
                        betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
                else:
                    resp = await self.client.messages.create(**kwargs)
            except anthropic.AuthenticationError:
                self.enabled = False
                self.disabled_reason = "no Claude credentials (run `ant auth login` or set ANTHROPIC_API_KEY)"
                log.error("Vision disabled: %s", self.disabled_reason)
                return {"status": "disabled"}
            except anthropic.RateLimitError:
                log.warning("Claude rate limit hit")
                self.db.vision_call(kind, False)
                return {"status": "error"}
            except anthropic.APIStatusError as e:
                log.warning("Claude API error %s: %s", e.status_code, e.message)
                self.db.vision_call(kind, False)
                return {"status": "error"}
            except anthropic.APIConnectionError:
                log.warning("Claude API not reachable")
                return {"status": "error"}
            except (anthropic.CredentialsError, TypeError) as e:  # no credentials could be resolved at all
                self.enabled = False
                self.disabled_reason = f"no Claude credentials ({e})"
                log.error("Vision disabled: %s", self.disabled_reason)
                return {"status": "disabled"}

        self.db.vision_call(kind, True)
        if resp.stop_reason == "refusal":
            return {"status": "refused"}
        text_out = next((b.text for b in resp.content if b.type == "text"), None)
        if not text_out:
            return {"status": "error"}
        try:
            data = json.loads(text_out)
        except json.JSONDecodeError:
            log.warning("Unparseable vision output (stop_reason=%s)", resp.stop_reason)
            return {"status": "error"}
        data["status"] = "done"
        return data

    async def identify_vehicle(self, jpeg: bytes, label: str) -> dict:
        data = await self._ask("vehicle", VEHICLE_SYSTEM, jpeg,
                               f"Detector tag: {label}. Identify this vehicle.", VEHICLE_SCHEMA)
        if data.get("status") == "done" and not data.get("is_vehicle", True):
            data["status"] = "not_vehicle"
        return data

    async def identify_host(self, jpeg: bytes, evidence: list[dict]) -> dict:
        prior = "\n".join(f"- {e['label']}: {e['detail']}" for e in evidence) or "(none yet)"
        return await self._ask("host", HOST_SYSTEM, jpeg,
                               f"Evidence so far:\n{prior}\n\nNew frame attached.", HOST_SCHEMA)

    async def search(self, kind: str, label: str, info: dict | None, jpeg: bytes | None) -> dict:
        """Web research on a vehicle type or object. Returns {'status', 'subject', 'text', 'sources'}."""
        if kind == "person":
            return {"status": "not_allowed"}  # people are never searched
        if not (self.enabled and config.SEARCH):
            return {"status": "disabled"}
        if self.searches_today() >= config.MAX_SEARCHES_PER_DAY or \
                self.db.vision_calls_today() >= config.MAX_CALLS_PER_DAY:
            return {"status": "budget"}

        known = "nothing yet"
        if info:
            keys = ["make", "model", "generation", "years", "body_style", "vehicle_class", "fuel_type", "color"]
            parts = [f"{k}: {info[k]}" for k in keys if info.get(k) and str(info[k]).lower() != "unknown"]
            known = ", ".join(parts) or known
        text = f"Detector tag: {label}. Known identification: {known}. Research this {kind}."
        content: list = []
        if jpeg:
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                         "data": base64.standard_b64encode(jpeg).decode("ascii")}})
        content.append({"type": "text", "text": text})
        messages = [{"role": "user", "content": content}]
        kwargs = dict(
            model=config.MODEL,
            max_tokens=8000,
            system=SEARCH_SYSTEM,
            tools=[{"type": "web_search_20260318", "name": "web_search"}],
            output_config={"effort": config.SEARCH_EFFORT},
        )

        resp, container = None, None
        async with self.sem:
            try:
                for _ in range(4):  # first request + up to 3 resumes after pause_turn
                    extra = {"container": container} if container else {}
                    if config.MODEL in FALLBACK_MODELS:
                        resp = await self.client.beta.messages.create(
                            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                            messages=messages, **kwargs, **extra)
                    else:
                        resp = await self.client.messages.create(messages=messages, **kwargs, **extra)
                    c = getattr(resp, "container", None)
                    if c is not None and getattr(c, "id", None):
                        container = c.id
                    if resp.stop_reason != "pause_turn":
                        break
                    messages.append({"role": "assistant", "content": resp.content})
            except anthropic.AuthenticationError:
                self.enabled = False
                self.disabled_reason = "no Claude credentials (run `ant auth login` or set ANTHROPIC_API_KEY)"
                return {"status": "disabled"}
            except anthropic.RateLimitError:
                self.db.vision_call("search", False)
                return {"status": "error", "text": "Rate-Limit erreicht, bitte gleich nochmal versuchen."}
            except anthropic.APIStatusError as e:
                log.warning("Claude search error %s: %s", e.status_code, e.message)
                self.db.vision_call("search", False)
                return {"status": "error", "text": f"API-Fehler {e.status_code}."}
            except anthropic.APIConnectionError:
                return {"status": "error", "text": "Claude API nicht erreichbar."}
            except (anthropic.CredentialsError, TypeError) as e:
                self.enabled = False
                self.disabled_reason = f"no Claude credentials ({e})"
                return {"status": "disabled"}

        self.db.vision_call("search", True)
        if resp is None or resp.stop_reason == "refusal":
            return {"status": "refused", "text": "Die Anfrage wurde abgelehnt."}
        if resp.stop_reason == "pause_turn":
            return {"status": "error", "text": "Suche nicht fertig geworden, bitte nochmal versuchen."}
        answer = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()
        if not answer:
            return {"status": "error", "text": "Keine Antwort erhalten."}
        subject = ""
        lines = answer.splitlines()
        if lines and lines[0].upper().startswith("BETREFF:"):
            subject = lines[0].split(":", 1)[1].strip()
            answer = "\n".join(lines[1:]).strip()
        return {"status": "done", "subject": subject, "text": answer, "sources": _sources(resp.content)}
