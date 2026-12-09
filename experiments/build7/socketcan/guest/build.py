# SPDX-License-Identifier: Apache-2.0
"""Build Linux and the SLCAN root filesystem from pinned, local inputs."""
import argparse
from pathlib import Path
import os
import subprocess

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[2] / "linux_integration/kernel.config"


def build(out, kernel, package, image):
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    image_id = subprocess.check_output(
        ["docker", "image", "inspect", "--format", "{{.Id}}", image], text=True
    ).strip()
    (out / "image-id").write_text(image_id + "\n")
    for script, inputs in (
        ("kernel.sh", ((kernel, "/source.tar.gz"), (BASE, "/base.config"))),
        ("rootfs.sh", ((package, "/can-utils.deb"),)),
    ):
        command = ["docker", "run", "--rm", "--network", "none",
                   "-v", f"{HERE}:/guest:ro", "-v", f"{out}:/out"]
        for source, target in inputs:
            command.extend(["-v", f"{source.resolve(strict=True)}:{target}:ro"])
        print(f"Building {script}, log in {out / (script + '.log')}", flush=True)
        with (out / (script + ".log")).open("x") as log:
            subprocess.run(command + [image_id, "sh", "/guest/" + script],
                           stdout=log, stderr=subprocess.STDOUT, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--linux", type=Path, required=True)
    parser.add_argument("--can-utils", type=Path, required=True)
    parser.add_argument("--image", default=os.environ.get("B7_CAN_IMAGE", "buscraft-socketcan-local"))
    args = parser.parse_args()
    build(args.out, args.linux, args.can_utils, args.image)
