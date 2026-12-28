# SPDX-License-Identifier: Apache-2.0
"""Optional offline reproduction in a new directory. See README for prerequisites."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import zipfile

from verify import EXP, HERE, audit, inputs, prior


def main():
    if len(sys.argv) != 3:
        sys.exit("Usage: python3 -B repeat.py /path/to/linux.tar /path/to/new-directory")
    archive, work = (Path(p).resolve() for p in sys.argv[1:])
    meta = prior.read(HERE / "inputs.json")
    with zipfile.ZipFile(HERE / "recordings.zip") as original:
        groups = inputs(zipfile.Path(original))
    work.mkdir(mode=0o700)
    for name in ("Kbuild", "fixture.c", "wire.h", "guest.c", "guest.sh", "init", "kernel.requested"):
        shutil.copyfile(EXP / name, work / name)
    for name in ("build.sh", "kernel.sh"):
        shutil.copyfile(HERE / name, work / name)
    # The container also checks the entire input archive and both edited files.
    (work / "tar.sha").write_text(meta["archive"] + "  linux.tar\n")
    with tarfile.open(archive, "r:") as source:
        for driver in ("lm77", "lm92"):
            name = f"drivers/hwmon/{driver}.c"
            stock = source.extractfile(name).read()
            old = b"(reg / 8)" if driver == "lm77" else b"reg / 8"
            fixed = stock.replace(old, b"(reg >> 3)")
            for build, body in (("stock", stock), ("fixed", fixed)):
                assert sha256(body).hexdigest() == meta[build][name]
                path = work / "source" / build / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(body)
    subprocess.run(["sh", "build.sh"], cwd=work, check=True, env=dict(os.environ, LINUX_TAR=str(archive)))
    subprocess.run([sys.executable, "-B", HERE / "live.py"], cwd=work, check=True)
    with zipfile.ZipFile(EXP / "recordings.zip") as old:
        samples = audit(work / "runs", zipfile.Path(old), groups)
    assert samples == (HERE / "samples.csv").read_text()
    print("PASS  Fresh boots reproduce all 144 readings and the six wire recordings")


if __name__ == "__main__":
    main()
