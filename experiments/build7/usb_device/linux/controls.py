# SPDX-License-Identifier: Apache-2.0
"""Verify guest identity and try deliberately damaged copies of one session."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

from . import HERE, require
from .check import check, validate


def identity(metadata):
    for name in ("__init__.py", "pause.py", "relay.c", "kernel.sh", "rootfs.sh", "init", "inspect"):
        require(sha256((HERE / name).read_bytes()).hexdigest() == metadata["bridge"][name], name)
    for key, name in (("sources", "sources.sha256"), ("guest", "guest.sha256"),
                      ("versions", "versions")):
        digest = sha256(("\n".join(metadata[key]) + "\n").encode()).hexdigest()
        require(digest == metadata["artifacts"][name], name)
    require("5.13.0-rc1" == metadata["kernel"], "unrecognized guest kernel")
    require("Version: 1:014-1+deb12u1" in metadata["versions"], "usbutils version")
    require("f85263e7a4ea53d34dafb2b87064e29f781a8e83abaf40918ff03bebb51c3efe"
            "  drivers/usb/usbip/vhci_hcd.c" in metadata["sources"], "USB/IP driver")


def controls(root):
    root = Path(root)
    records = check(root)
    lines = [x.rstrip() for x in (root / "guest.log").read_text().splitlines()]
    metadata = json.loads((root / "guest-build.json").read_text())
    identity(metadata)
    rejected = []

    def reject(label, operation, *args):
        try:
            operation(*args)
        except ValueError:
            rejected.append(label)
        else:
            raise ValueError("accepted " + label)

    for label, old, new in (
        ("address", "MON S -115 000502", "MON S -115 000503"),
        ("device length", "URB 1 8006000100004000", "URB 1 8006000100000800"),
        ("completion status", "MON C 0 0902", "MON C -71 0902"),
        ("kernel descriptor", "DESCRIPTORS 120110", "DESCRIPTORS 120120"),
        ("configuration", "CONFIG 1", "CONFIG 0"),
        ("speed", "SPEED 1.5", "SPEED 12"),
        ("lsusb", "ID 1209:b707", "ID 1209:0000"),
        ("guest timeout", "EXIT 0", "timed out\nEXIT 0"),
    ):
        copy = "\n".join(lines).replace(old, new, 1).splitlines()
        reject(label, validate, copy, records)
    for label, ix, key, data in (
        ("local address hidden", 1, "source", "usbip"),
        ("changed reply", 3, "reply", "090212000101008000"),
    ):
        forged = deepcopy(records)
        forged[ix][key] = data
        reject(label, validate, lines, forged)
    forged = deepcopy(metadata)
    forged["bridge"]["relay.c"] = "0" * 64
    reject("changed relay", identity, forged)
    return rejected


if __name__ == "__main__":
    import sys

    print(len(controls(sys.argv[1])), "damaged guest records rejected")
