"""The last look before the night training uses what a person has released on the page "Prüfplatz". Whoever does it only gives the go or
names the places to be looked at again; the frames and answers stay as the person left them.

  python tools/last_look.py <data folder>/review sheets <empty folder>     one small picture per answer, numbered, and index.json
  python tools/last_look.py <data folder>/review go <id> [<id> ...]        these may be used
  python tools/last_look.py <data folder>/review list                      what is released, and what still waits

The go is kept in review_go.json beside the folder, with the time of the last change: whoever changes a recording afterwards needs a new one.
As soon as this file exists, tools/nightly/own.py uses nothing without a go. The little pictures show only the places that were judged and a bit
around them. Protected films are left out, because nothing is learned from them. Delete the pictures afterwards.
"""
import io
import json
import os
import sys
from pathlib import Path

from PIL import Image, ImageDraw

os.environ.setdefault("SPOTTER_TOKEN", "x")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
from review import box_at, group  # noqa: E402

CELL, TEXT, ACROSS, DOWN = 230, 30, 7, 4
YES, NO = (60, 200, 130), (255, 90, 80)


def read(folder):
    """(head, frames, marks) of everything released that is not a protected film."""
    for f in sorted(Path(folder).glob("*.marks.json")):
        marks = json.loads(f.read_text(encoding="utf-8"))
        if marks.get("ok") and not marks.get("film"):
            head, frames = map(json.loads, f.with_name(f.name.replace(".marks.json", ".json")).read_text(encoding="utf-8").splitlines()[:2])
            yield head, frames, marks


def answers(head, frames, marks):
    """Every answer once, with up to three pictures: (what, yes or no, [(picture, box)])."""
    few = lambda ks: sorted({ks[0], ks[len(ks) // 2], ks[-1]})
    for o in marks["objects"]:
        at = {k: b for k in range(o["from"], o["to"] + 1) for b in [box_at(o, k)] if b}
        if at and not o.get("skip"):
            yield o.get("name") or o["label"], True, [(k, at[k]) for k in few(list(at))]
    wrong = {}
    for k, ns in marks["score"]["wrong"].items():
        for n in ns:
            i = frames[int(k)]["shown"][n]
            wrong.setdefault((i["kind"], i["label"] if i["id"] is None else i["id"]), []).append((int(k), i["box"], i["label"]))
    for found in wrong.values():
        found.sort(key=lambda x: x[0])
        yield found[0][2], False, [found[j][:2] for j in few(list(range(len(found))))]


def cell(jpeg, box, text, yes):
    im = Image.open(io.BytesIO(jpeg)).convert("RGB")
    W, H = im.size
    x, y, w, h = box[0] * W, box[1] * H, box[2] * W, box[3] * H
    side = max(w, h, 40) * 1.7
    a, b = x + w / 2 - side / 2, y + h / 2 - side / 2
    out = im.crop((int(a), int(b), int(a + side), int(b + side))).resize((CELL, CELL), Image.BICUBIC)
    z = CELL / side
    ImageDraw.Draw(out).rectangle(((x - a) * z, (y - b) * z, (x + w - a) * z, (y + h - b) * z), outline=YES if yes else NO, width=2)
    whole = Image.new("RGB", (CELL, CELL + TEXT), (20, 22, 24))
    whole.paste(out, (0, TEXT))
    ImageDraw.Draw(whole).text((4, 2), text, fill=YES if yes else NO)
    return whole


def sheets(folder, out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    cells, index, given = [], [], go(folder)
    for head, frames, marks in read(folder):
        if given.get(head["id"]) == marks["changed"]:
            continue
        with open(Path(folder) / f"{head['id']}.bin", "rb") as f:
            for what, yes, places in answers(head, frames, marks):
                index.append({"n": len(index) + 1, "id": head["id"], "use": head["use"], "what": what, "group": group(what), "yes": yes, "at": [round(frames[k].get("s", 0), 1) for k, _ in places]})
                for k, box in places:
                    f.seek(frames[k]["at"])
                    cells.append(cell(f.read(frames[k]["len"]), box, f"{len(index)} {what[:12]} {'JA' if yes else 'NEIN'}\n{head['id'][9:15]} bei {frames[k].get('s', 0):.1f} s", yes))
    each = ACROSS * DOWN
    for n in range(0, len(cells), each):
        page = Image.new("RGB", (ACROSS * CELL, DOWN * (CELL + TEXT)))
        for j, c in enumerate(cells[n:n + each]):
            page.paste(c, (j % ACROSS * CELL, j // ACROSS * (CELL + TEXT)))
        page.save(out / f"{n // each + 1:03d}.jpg", quality=85)
    (out / "index.json").write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
    return index, -(-len(cells) // each)


def go(folder, ids=None):
    """What has the go: {id: time of the last change}. With ids: gives it to these, if they are released."""
    f = Path(folder).parent / "review_go.json"
    given = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    if ids is not None:
        now = {h["id"]: m["changed"] for h, _, m in read(folder)}
        given = {i: c for i, c in given.items() if now.get(i) == c} | {i: now[i] for i in ids if i in now}
        f.write_text(json.dumps(given), encoding="utf-8")
    return given


if __name__ == "__main__":
    where, act, *rest = sys.argv[1:]
    if act == "sheets":
        found, pages = sheets(where, rest[0])
        print(len({x["id"] for x in found}), "recordings,", len(found), "answers,", pages, "pages")
    else:
        given = go(where, rest if act == "go" else None)
        for h, _, m in read(where):
            print(h["id"], h["use"], "go" if given.get(h["id"]) == m["changed"] else "waits")
