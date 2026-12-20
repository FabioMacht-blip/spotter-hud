"""Claude vision: identifies vehicles from (already privacy-masked) crops and the user's own car from interior frames."""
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
    "make+model guess. If the crop is not a vehicle, set is_vehicle false.\n" + PRIVACY_RULES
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
    },
    "required": [
        "is_vehicle", "make", "model", "generation", "years", "color", "body_style", "vehicle_class",
        "status_guess", "fuel_type", "condition", "view", "features", "id_confidence", "confidence",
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


class Vision:
    def __init__(self, db: DB):
        self.db = db
        self.enabled = config.VISION
        self.client = anthropic.AsyncAnthropic() if self.enabled else None
        self.sem = asyncio.Semaphore(config.MAX_PARALLEL_CALLS)
        self.disabled_reason = None if self.enabled else "SPOTTER_VISION=0"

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
