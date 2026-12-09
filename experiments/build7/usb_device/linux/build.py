# SPDX-License-Identifier: Apache-2.0
"""Build a private ARM64 guest from a pinned Linux archive and Debian usbutils."""
import argparse
from pathlib import Path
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
        ("rootfs.sh", ((package, "/usbutils.deb"),)),
    ):
        command = [
            "docker", "run", "--rm", "--network", "none", "--pull", "never",
            "-v", f"{HERE}:/guest:ro", "-v", f"{out}:/out",
        ]
        for source, target in inputs:
            command.extend(["-v", f"{source.resolve(strict=True)}:{target}:ro"])
        print(f"Building {script}, log in {out / (script + '.log')}", flush=True)
        with (out / (script + ".log")).open("x") as log:
            subprocess.run(
                command + [image_id, "sh", "/guest/" + script],
                stdout=log, stderr=subprocess.STDOUT, check=True,
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--linux", type=Path, required=True)
    parser.add_argument("--usbutils", type=Path, required=True)
    parser.add_argument("--image", required=True)
    args = parser.parse_args()
    build(args.out, args.linux, args.usbutils, args.image)
