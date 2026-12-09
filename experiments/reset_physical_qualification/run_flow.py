#!/usr/bin/env python3
"""Run the recorded preflight and then a fresh isolated physical flow once."""
import argparse
import json
from pathlib import Path
import subprocess
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    preparation = json.loads((output / "preparation.json").read_text())
    for phase in ("preflight", "flow"):
        logfile = output / (phase + ".log")
        # Do not overwrite a previous failed attempt or accidentally resume it.
        with logfile.open("x") as log:
            start = time.time()
            result = subprocess.run(preparation[phase + "_command"], stdout=log, stderr=subprocess.STDOUT)
        (output / (phase + "-execution.json")).write_text(json.dumps({
            "started_unix": start, "finished_unix": time.time(), "returncode": result.returncode
        }, indent=2) + "\n")
        if result.returncode:
            raise SystemExit(result.returncode)
        if phase == "preflight":
            assert json.loads((output / "preflight.json").read_text())["status"] == "passed"


if __name__ == "__main__":
    main()
