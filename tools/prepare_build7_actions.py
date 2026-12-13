#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Use the runner's tt_submission directory in both Tiny Tapeout actions."""
from hashlib import sha256
from pathlib import Path
import re
import sys

from prepare_hosted_actions import stage_environment

# TinyTapeout/tt-gds-action at c3bc88b5690120c76e1dbd802544452cd36fa40c.
# Verify the complete upstream files before selecting named steps.
ACTIONS = {
    "action.yml": (
        "fb4340bc7233db529347de433705d8ddfe25d3eaff5c911e073d382bba4134ab",
        {"Publish build logs", "Publish tt_submission artifact",
         "Upload gds_render (png) artifact"},
    ),
    "precheck/action.yml": (
        "fbb5a88afe7e4f43c9c8cbb5d4fbf22df625f05c8c6f9d19842b8afc2494d00f",
        {"Download GDS artifact", "Upload reports"},
    ),
}


def prepare(path, expected, transfers):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != expected:
        raise ValueError(f"Unexpected Tiny Tapeout action: {path}")
    header, *steps = re.split(r"(?m)(?=^    - name: )", raw.decode())
    output = ["# Adapted for shared files on one runner. See tools/prepare_build7_actions.py.\n",
              header]
    removed = set()
    for step in steps:
        name = step.splitlines()[0].split(": ", 1)[1]
        if re.search(r"(?m)^      uses: actions/(upload|download)-artifact@", step):
            removed.add(name)
            continue
        output.append(step)
        if name == "Set up Python":
            # Precheck pins different package versions from the layout tools.
            output.append(stage_environment("precheck"))
    if removed != transfers:
        raise ValueError(f"Unexpected artifact steps: {removed}")
    print(f"{path}: using local files in place of {sorted(removed)}")
    path.write_text("".join(output))


if __name__ == "__main__":
    for file, (digest, transfers) in ACTIONS.items():
        prepare(Path(sys.argv[1]) / file, digest, transfers)
