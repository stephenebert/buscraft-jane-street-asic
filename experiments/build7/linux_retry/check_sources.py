# SPDX-License-Identifier: Apache-2.0
"""Check the source inputs of the archived runs without building Linux."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from experiments.build7.blind.run import check_inputs, require
from experiments.build7.linux_retry.prepare import HERE, SOURCE, prepare


def check(archive):
    check_inputs()
    receipt = json.loads((HERE.parents[2] / "results/build7/submission.json").read_text())
    expected = receipt["files"]["Buscraft-receive-retry.zip"]
    require(sha256(archive.read_bytes()).hexdigest() == expected, "wrong evidence ZIP")
    with TemporaryDirectory() as scratch, ZipFile(archive) as z:
        root = Path(scratch)
        prepare(root)
        inputs = json.loads(z.read("linux/verified.json"))["inputs"]
        for name, digest in inputs.items():
            require(sha256((SOURCE / name).read_bytes()).hexdigest() == digest, name)
        for name in ("plan.txt", "retry-plan.txt", "pin-retry/plan.txt"):
            require((HERE / name).read_bytes() == z.read("linux/" + name), name)
        for name in ("controls/standalone.py", "controls/guest.py", "retry/guest.c", "retry/wire.h",
                     "pin-retry/guest.c", "pin-retry/wire.h", "pin-retry/guest.py", "pin-retry/run.py",
                     "pin-retry/firmware.py", "pin-retry/trial.py", "pin-retry/pins_tb.sv"):
            require((root / name).read_bytes() == z.read("linux/" + name), name)
    print("PASS Linux 7.3.8 plans, driver inputs, retry guests, firmware and testbench.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    check(parser.parse_args().archive)
