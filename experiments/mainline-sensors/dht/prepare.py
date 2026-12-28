"""Recreate both runners in an empty scratch directory. No checkout edits."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("BUSCRAFT_REPO", HERE.parents[2])).resolve()
BASE = ROOT / "experiments/dht11-live"


def prepare(dest):
    if not __debug__ or sys.version_info < (3, 9):
        raise SystemExit("Use Python 3.9 or later without -O.")
    dest = dest.resolve()
    dest.mkdir(parents=True)
    for line in (HERE / "baseline.sha256").read_text().splitlines():
        expected, name = line.split()
        src = BASE / name
        assert sha256(src.read_bytes()).hexdigest() == expected, src
        (dest / name).parent.mkdir(exist_ok=True)
        shutil.copyfile(src, dest / name)
    for name in ("COMMIT", "tar.sha", "compile.py"):
        shutil.copyfile(HERE / name, dest / name)
    shutil.copyfile(HERE / "triple.py", dest / "chip/triple.py")

    def patch(folder, name):
        subprocess.run(["git", "apply", "--no-index", "--whitespace=nowarn", str(HERE / name)],
                       cwd=folder, check=True)

    patch(dest, "mainline.diff")
    patch(dest, "audit.diff")
    control = dest / "control"
    control.mkdir()
    for name in ("chip", "fast", "linux"):
        shutil.copytree(dest / name, control / name)
    for name in ("run.py", "verify.py"):
        shutil.copyfile(dest / name, control / name)
    patch(control, "controls.diff")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Provide the path to a new scratch directory.")
    prepare(Path(sys.argv[1]))
