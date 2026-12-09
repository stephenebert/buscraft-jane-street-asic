# SPDX-License-Identifier: Apache-2.0
"""Offline agreement of usbmon, USB/IP, the adapter transcript, sysfs and lsusb."""
import json
from pathlib import Path
import re

from . import require

DEVICE = "1201100100000008091207b7000100000001"
CONFIG = "0902120001010080190904000000ff000000"
EXPECTED = (
    ("8006000100004000", DEVICE),
    ("0005020000000000", ""),
    ("8006000100001200", DEVICE),
    ("8006000200000900", CONFIG[:18]),
    ("8006000200001200", CONFIG),
    ("0009010000000000", ""),
)


def validate(lines, records):
    expected = []
    for i, (request, data) in enumerate(EXPECTED):
        expected.append("MON S -115 " + request)
        if i != 1:
            expected.append(f"URB {i + (i == 0)} {request}")
        expected.append("MON C 0 " + (data or "-"))
    require([x for x in lines if x.startswith(("MON ", "URB "))] == expected,
            "kernel control transfers differ")
    require(records == [
        dict(source="usbmon" if i == 1 else "usbip", setup=request, reply=data)
        for i, (request, data) in enumerate(EXPECTED)
    ], "pin adapter returned unexpected bytes")
    tokens = [
        "vhci_hcd vhci_hcd.0: devid(65537) speed(1) speed_str(low-speed)",
        "usb 1-1: new low-speed USB device number 2 using vhci_hcd",
        expected[0],
        "usb 1-1: SetAddress Request (2) to port 0",
        "usb 1-1: New USB device found, idVendor=1209, idProduct=b707, bcdDevice= 1.00",
        expected[-2], "SPEED 1.5", "CONFIG 1", "DEVNUM 2", "DESCRIPTORS " + DEVICE + CONFIG,
        "LSUSB", "Bus 001 Device 002: ID 1209:b707", "PASS guest inspection", "EXIT 0",
        "reboot: Power down",
    ]
    position = -1
    for token in tokens:
        require(lines.count(token) == 1 and lines.index(token) > position, token)
        position = lines.index(token)
    require(not any(re.search(r"fail|error|warning|timed out|not accepting|kernel panic|unable to",
                              line, re.I) for line in lines[lines.index(tokens[0]):]), "guest anomaly")


def check(root):
    root = Path(root)
    lines = [x.rstrip() for x in (root / "guest.log").read_text().splitlines()]
    records = json.loads((root / "stream.json").read_text())
    validate(lines, records)
    return records


if __name__ == "__main__":
    import sys
    print(len(check(sys.argv[1])), "verified control transfers, including the mirrored address")
