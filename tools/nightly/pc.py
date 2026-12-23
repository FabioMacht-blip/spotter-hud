"""The night training on a PC with a graphics card: one specialist after the other, then the report.
  pc.py <folder> <hours per specialist> [subject ...]      0 hours = rehearsal in a few minutes
With the setting QUIET=1 the graphics card rests as long as it works: about half as much learned per hour, but less heat and noise.

<folder> keeps the weights and the pictures for checking; the pictures that were learned from are deleted after every specialist.
Nothing leaves this PC. The lists of pictures and the first models come from this
project's own runs on GitHub (needs the program `gh`, signed in, and GH_REPO=owner/name outside of a checkout); only files made by
its own branches, because a model file can contain a program. Night.py runs inside this small file so that Windows can load pictures in several processes at once.
"""
import ctypes
import json
import os
import runpy
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIRST = {"weapons": [], "faces": ["nightly-faces", "face-weights"], "plates": ["nightly-plates"], "objects": ["nightly-objects"]}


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


def night(subject, folder, hours):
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
    with open(folder / f"{subject}.log", "w", encoding="utf-8") as log:
        r = subprocess.run([sys.executable, __file__, "one", subject, str(state), str(hours)], cwd=folder, stdout=log, stderr=subprocess.STDOUT,
                           env={**os.environ, "DEVICE": "0", "MORE": "3", "PICTURES": str(folder / "pictures"), "PYTHONUTF8": "1", "MIOPEN_LOG_LEVEL": "2"},
                           creationflags=getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))        # whoever uses the PC goes first
    shutil.rmtree(folder / "work", ignore_errors=True)        # tonight's pictures: the next night takes other ones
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
        root, length = Path(sys.argv[1]).resolve(), float(sys.argv[2])
        if os.name == "nt":          # no sleep while this program runs (the screen may turn off); changes no setting
            import msvcrt
            lock = open(root / "running", "w")
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                sys.exit("Es laeuft schon ein Training in diesem Ordner.")
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)
        for s in sys.argv[3:] or FIRST:
            try:
                night(s, root, length)
            except Exception as e:       # one of them must not cost the others their night
                print(f"{s}: FAILED, {e}", flush=True)
        report = subprocess.run([sys.executable, HERE / "report.py", root], capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONUTF8": "1"})
        (root / "morgenbericht.md").write_text(report.stdout + report.stderr, encoding="utf-8")
        print(report.stdout + report.stderr)
