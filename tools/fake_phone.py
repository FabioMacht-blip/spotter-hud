"""Simulates the iPhone app so the server and the control room can be tested without a phone.

    python tools/fake_phone.py --token <TOKEN> [--host 127.0.0.1:8765] [--seconds 30] [--image car.jpg]
        [--live picture.jpg] [--alarms]

Without --image no crops are sent and without --search no searches (so no Claude calls are made).
"""
import argparse
import asyncio
import base64
import json
import math
import random
import time
import uuid

import websockets

# Public test position (Brandenburger Tor, Berlin) – not anyone's real location.
START = (52.516275, 13.377704)


async def main(args):
    url = f"ws://{args.host}/ws?token={args.token}"
    session = str(uuid.uuid4())
    async with websockets.connect(url, max_size=8 * 1024 * 1024) as ws:
        await ws.send(json.dumps({"type": "hello", "session": session, "device": "fake-phone",
                                  "tz": "Europe/Berlin", "sky": args.sky, "unit": args.unit,
                                  "live": bool(args.live)}))
        print("<-", await ws.recv())

        watched = asyncio.Event()

        async def live():
            """Sends the test picture only while a control room is watching, like the app."""
            jpeg = open(args.live, "rb").read()
            while True:
                await watched.wait()
                await ws.send(jpeg)
                await asyncio.sleep(0.2)

        async def reader():
            async for msg in ws:
                m = json.loads(msg)
                if m.get("type") == "live":
                    watched.set() if m["on"] else watched.clear()
                if m.get("type") in ("aircraft", "satellites"):
                    names = [x.get("callsign") or x.get("name") for x in m["data"]][:6]
                    print(f"<- {m['type']}: {len(m['data'])} {names}")
                elif m.get("type") != "pong":
                    print("<-", json.dumps(m)[:300])

        rtask = asyncio.create_task(reader())
        ltask = asyncio.create_task(live()) if args.live else None
        alarms = [("ZONE", "ZONE A // VEH 002 // IN"), ("UNATTENDED", "UNATTENDED // SUITCASE // 45 S"),
                  ("TAMPER", "CAMERA TAMPER // BLURRED"), ("ZONE", "ZONE A // VEH 003 // IN")] if args.alarms else []
        cars = {i: {"label": random.choice(["car", "car", "truck", "bus"]), "dist": random.uniform(8, 60)}
                for i in range(1, 6)}
        t0 = time.time()
        sent_crop = False
        sent_search = False
        while time.time() - t0 < args.seconds:
            el = time.time() - t0
            lat = START[0] + 0.00002 * el
            lon = START[1] + 0.00003 * el
            await ws.send(json.dumps({"type": "telemetry", "lat": lat, "lon": lon, "acc": 5, "speed": 3.2,
                                      "course": 90, "alt": 34, "heading": 92, "battery": 0.81,
                                      "thermal": "NOMINAL", "fps": 20, "armed": True, "night": False,
                                      "power": "balanced",
                                      "zones": [{"id": "A", "shape": "area", "ax": 0.08, "ay": 0.55, "bx": 0.6, "by": 0.9}]}))
            if alarms and el > 2:
                k, text = alarms.pop(0)
                await ws.send(json.dumps({"type": "event", "kind": k, "text": text}))
            items = []
            for i, c in cars.items():
                c["dist"] = max(4, c["dist"] - random.uniform(-0.5, 1.0))
                items.append({"id": i, "code": f"VEH {i:03d}", "kind": "vehicle", "label": c["label"],
                              "conf": 0.8, "motion": random.choice(["MOVING", "STATIONARY"]),
                              "dist": c["dist"], "closing": 0.4, "age": el, "sure": i != 4, "q": 11, "sd": 0.12 * c["dist"],
                              "az": (92 - 20 + 8 * i) % 360,
                              "box": [0.1 * i, 0.4, 0.15, 0.1 + 0.02 * math.sin(el)]})
            items.append({"id": 99, "code": "PED 001", "kind": "person", "label": "person", "conf": 0.7,
                          "motion": "MOVING", "dist": 12.0, "age": el, "box": [0.7, 0.5, 0.05, 0.2],
                          "sure": True, "q": 13, "sd": 0.7, "az": 92 + 12 * math.sin(el / 4)})
            await ws.send(json.dumps({"type": "tracks", "t": time.time(), "items": items, "heading": 92, "north": True,
                                      "fov": 45}))
            if args.image and not sent_crop and el > 2:
                sent_crop = True
                jpeg = open(args.image, "rb").read()
                await ws.send(json.dumps({"type": "crop", "track": 1, "code": "VEH 001", "label": "car",
                                          "jpeg": base64.b64encode(jpeg).decode()}))
            if args.search and not sent_search and el > 3:
                sent_search = True
                await ws.send(json.dumps({"type": "search", "track": 2, "code": "VEH 002", "kind": "vehicle",
                                          "label": cars[2]["label"]}))
                await ws.send(json.dumps({"type": "search", "track": 99, "code": "PED 001", "kind": "person",
                                          "label": "person"}))
            await ws.send(json.dumps({"type": "ping", "t": time.time()}))
            await asyncio.sleep(1)
        await asyncio.sleep(2)
        rtask.cancel()
        if ltask:
            ltask.cancel()
    print("done, session", session)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="127.0.0.1:8765")
    p.add_argument("--token", required=True)
    p.add_argument("--seconds", type=int, default=30)
    p.add_argument("--image")
    p.add_argument("--live", help="JPEG to send as live picture while the control room is watching")
    p.add_argument("--alarms", action="store_true", help="raise a few test alarms")
    p.add_argument("--unit", default="01")
    p.add_argument("--search", action="store_true", help="send dossier searches (uses Claude web search if on)")
    p.add_argument("--sky", action="store_true", help="ask for aircraft and satellites around the test position")
    asyncio.run(main(p.parse_args()))
