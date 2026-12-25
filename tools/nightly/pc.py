"""The training on a PC with a graphics card: one specialist after the other, then the report.
  pc.py <folder> <hours per specialist> [subject ...]      0 hours = rehearsal in a few minutes
  pc.py <folder> <end, like 16:00> [subject ...]           shares the time until then; whoever has waited longest comes first
With the setting QUIET=1 the graphics card rests as long as it works: about half as much learned per hour, but less heat and noise.
So that the PC stays smooth meanwhile, it takes only GB=3 of the graphics memory, and it waits while a game fills the screen (not for videos).

<folder> keeps the weights and the pictures for checking; the pictures that were learned from are deleted after every specialist.
What the specialist is doing at the moment lies in <folder>/show, for the page "Agents" of the control room (show.py).
Recordings that were corrected and released on the page "Prüfplatz" of the control room beside it are learned from, too (own.py).
Nothing leaves this PC. The lists of pictures and the first models come from this
project's own runs on GitHub (needs the program `gh`, signed in, and GH_REPO=owner/name outside of a checkout); only files made by
its own branches, because a model file can contain a program. Night.py runs inside this small file so that Windows can load pictures in several processes at once.
"""
import ctypes
import datetime
import json
import os
import runpy
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIRST = {"weapons": [], "faces": ["nightly-faces", "face-weights"], "plates": ["nightly-plates"], "objects": ["nightly-objects"]}
AROUND, LEAST = .5, .5          # hours a specialist needs besides learning (fetching and checking pictures), and how long learning is worth it


def gh(path, raw=False):
    r = subprocess.run(["gh", "api", "repos/{owner}/{repo}" + path], capture_output=True, check=True, cwd=HERE)
    return r.stdout if raw else json.loads(r.stdout)


def fetch(name, folder):
    """The newest file of this name that a run of this project's own branches left behind; False if there is none."""
    home = gh("")["id"]
    good = [a for a in gh(f"/actions/artifacts?name={name}&per_page=50")["artifacts"] if not a["expired"]
            and a["workflow_run"]["head_repository_id"] == home and a["workflow_run"]["head_branch"] in ("main", "exp/tracker")]
    if not good:
        return False
    folder.mkdir(parents=True, exist_ok=True)
    pack = folder / "a.zip"
    pack.write_bytes(gh(f"/actions/artifacts/{max(good, key=lambda a: a['created_at'])['id']}/zip", raw=True))
    with zipfile.ZipFile(pack) as z:
        z.extractall(folder)
    pack.unlink()
    print("fetched", name, flush=True)
    return True


def plan(left, subjects):
    """How long the next specialist may learn when `left` hours remain for all of them, or None when there is no time for anybody."""
    many = min(len(subjects), int(max(0, left) / (AROUND + LEAST)))
    return left / many - AROUND if many else None


def learning(hours, spent, pace, pictures, ways):
    """How long of the planned hours it may really learn, so that the check at the end still fits: preparing took `spent` seconds, looking at
    a picture takes `pace` seconds, and every one is looked at by the old model and, for each way of learning, by the new one and the middle.
    On 24 December preparing took 53 minutes instead of the usual 30, and the training was stopped a minute into its check, a day for nothing."""
    check = pace * pictures * (1 + 2 * ways) / 3600 + .1
    return max(hours * .5, min(hours, hours + AROUND - spent / 3600 - check))


def stopped(f):
    """Whoever did not come to an end shall not look as if it still worked."""
    try:
        d = json.loads(f.read_text())
        if d["step"] != "done":
            f.write_text(json.dumps({**d, "step": "failed", "text": "Mit einem Fehler abgebrochen"}))
    except (OSError, ValueError, KeyError):
        pass


def night(subject, folder, hours, latest=None):
    state = folder / f"nightly-{subject}"
    if not (folder / f"lists-{subject}.json.gz").exists() and not fetch(f"lists-{subject}", folder):
        return print(f"{subject}: no list of pictures yet")
    if not (state / "model.pt").exists():
        any(fetch(n, state) for n in FIRST[subject])
        for f in ("faces.pt", "best.pt"):
            if (state / f).exists() and not (state / "model.pt").exists():
                (state / f).replace(state / "model.pt")
        if not (state / "model.pt").exists() and subject == "faces":
            return print(f"{subject}: its first training is not finished yet")
    (folder / "pictures").mkdir(exist_ok=True)
    big = folder.parent / "watch/models/yolo26l.pt"      # the big model of the watchdog fills in what people did not mark (night.py, `others`)
    checked = folder.parent.parent / "server/data/review"           # what a person has corrected and somebody has released (own.py)
    try:
        with open(folder / f"{subject}.log", "w", encoding="utf-8") as log:
            r = subprocess.run([sys.executable, __file__, "one", subject, str(state), str(hours)], cwd=folder, stdout=log, stderr=subprocess.STDOUT, timeout=latest and latest[0],
                               env={**({"TEACHER": str(big)} if big.exists() else {}), **({"OWN": str(checked)} if checked.is_dir() else {}), **os.environ, "DEVICE": "0", "MORE": "3", "GB": os.environ.get("GB", "3"), "END": str(latest[1]) if latest else "", "SHOW": str(folder / "show"), "PICTURES": str(folder / "pictures"), "PYTHONUTF8": "1", "MIOPEN_LOG_LEVEL": "2",
                                    "OPENBLAS_NUM_THREADS": "1"},          # else each of its five processes sets 0.3 GB aside for nothing
                               creationflags=getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))        # whoever uses the PC goes first
    finally:
        shutil.rmtree(folder / "work", ignore_errors=True)        # tonight's pictures: the next night takes other ones
        stopped(folder / f"show/{subject}.json")
    print(f"{subject}: {'done' if r.returncode == 0 else 'FAILED, see ' + log.name}", flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "one":
        sys.path.insert(0, str(HERE))
        sys.argv = [str(HERE / "night.py"), "run", *sys.argv[2:]]
        import torch
        if torch.version.hip:       # AMD's library cannot build its own batch norm on Windows without Visual Studio (ROCm/rocm-libraries#15862)
            torch.batch_norm = lambda *a, _old=torch.batch_norm: torch.native_batch_norm(*a[:-1])[0] if a[0].is_cuda else _old(*a)
        runpy.run_path(sys.argv[0], run_name="night")
    else:
        root, end = Path(sys.argv[1]).resolve(), None
        if ":" in sys.argv[2]:
            end = datetime.datetime.combine(datetime.date.today(), datetime.time.fromisoformat(sys.argv[2]))
        left = lambda: (end - datetime.datetime.now()).total_seconds() / 3600
        todo = sys.argv[3:] or list(FIRST)
        if end:
            seen = lambda s: (root / f"nightly-{s}/history.json").stat().st_mtime if (root / f"nightly-{s}/history.json").exists() else 0
            todo.sort(key=seen)
            if plan(left(), todo) is None:
                print(f"Bis {sys.argv[2]} Uhr ist heute keine Zeit mehr. Weiter geht es morgen.")
                sys.exit(3)
        if os.name == "nt":          # no sleep while this program runs (the screen may turn off); changes no setting
            import msvcrt
            lock = open(root / "running", "w")
            while True:
                try:
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if not end or plan(left(), todo) is None:
                        sys.exit("Es laeuft schon ein Training in diesem Ordner.")
                    time.sleep(60)          # it is nearly done, perhaps
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)
        for k, s in enumerate(todo):
            hours = plan(left(), todo[k:]) if end else float(sys.argv[2])
            if hours is None:
                print(f"{s}: no time left today, comes first tomorrow", flush=True)
                continue
            print(f"{s}: {datetime.datetime.now():%H:%M}, learns for {hours:.1f} h", flush=True)
            try:
                night(s, root, hours, ((left() + .5) * 3600, end.timestamp()) if end else None)
            except Exception as e:       # one of them must not cost the others their night
                print(f"{s}: FAILED, {e}", flush=True)
        report = subprocess.run([sys.executable, HERE / "report.py", root], capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONUTF8": "1"})
        (root / "morgenbericht.md").write_text(report.stdout + report.stderr, encoding="utf-8")
        print(report.stdout + report.stderr)
