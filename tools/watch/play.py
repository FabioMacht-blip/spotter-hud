"""Plays a video with human labels to a running server the way the phone sends its live picture, to test the whole watchdog.
    play.py <server host:port> <token> <folder of the pictures> <shown.json> [seconds] [plain] [wrong]
"wrong" builds in mistakes: the largest person is left out, and a person is made up in the lower left corner. "plain" sends the boxes as older apps do: in a list of their own, twice a second."""
import asyncio
import json
import sys
import time
import uuid
from pathlib import Path

import websockets

host, token, folder, shown = sys.argv[1], sys.argv[2], Path(sys.argv[3]), json.loads(Path(sys.argv[4]).read_text())
seconds, plain = float(sys.argv[5]) if len(sys.argv) > 5 else 30, "plain" in sys.argv


def items(k):
    kind = lambda l: "person" if l == "person" else "vehicle" if l in ("car", "truck", "bus", "motorcycle", "bicycle", "train") else "object"
    rows = shown[k]["shown"]
    if "wrong" in sys.argv:
        big = max((x for x in rows if x["label"] == "person"), key=lambda x: x["rect"][2] * x["rect"][3], default=None)
        rows = [x for x in rows if x is not big] + [{"id": 900, "label": "person", "conf": .5, "rect": [.05, .8, .15, .18]}]
    return [{"id": x["id"], "code": f"{'PED' if x['label'] == 'person' else 'VEH'} {x['id']:03d}", "kind": kind(x["label"]), "label": x["label"],
             "conf": x["conf"], "sure": True, "box": x["rect"], "motion": "MOVING", "age": 3} for x in rows]


async def main():
    async with websockets.connect(f"ws://{host}/ws?token={token}") as ws:
        await ws.send(json.dumps({"type": "hello", "session": str(uuid.uuid4()), "device": "test video", "tz": "Europe/Berlin", "unit": "02", "live": True}))
        on = asyncio.Event()

        async def listen():
            async for m in ws:
                m = json.loads(m)
                if m.get("type") == "live":
                    print("live picture", "asked for" if m["on"] else "no longer wanted", flush=True)
                    on.set() if m["on"] else on.clear()
        task, start, sent = asyncio.create_task(listen()), time.time(), 0
        pictures = sorted(folder.glob("*.jpg"))
        while time.time() - start < seconds:
            await ws.send(json.dumps({"type": "telemetry", "thermal": "NOMINAL", "battery": .8, "fps": 15}))
            if on.is_set():
                f = pictures[sent % len(pictures)]
                its = items(int(f.stem))
                await ws.send(json.dumps({"type": "tracks", "t": time.time(), "items": its, "heading": 0}))
                if not plain:
                    await ws.send(json.dumps({"type": "view", "mode": 0, "items": its, "arms": []}))
                await ws.send(f.read_bytes()); sent += 1
            await asyncio.sleep(.4)
        task.cancel()
        print(sent, "pictures sent")

asyncio.run(main())
