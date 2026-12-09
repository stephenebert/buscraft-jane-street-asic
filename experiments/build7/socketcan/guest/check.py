# SPDX-License-Identifier: Apache-2.0
"""Audit the guest console independently of the serial adapter and RTL scheduler."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

from ..trial import messages


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def provenance(record):
    require(record["kernel"] == "5.13.0-rc1", "Linux version")
    require(record["tools"][-2:] == ["Package: can-utils", "Version: 2020.11.0-1"], "can-utils")
    for field, file in (("guest", "guest.sha256"), ("sources", "sources.sha256")):
        content = "".join(row + "\n" for row in record[field]).encode()
        require(sha256(content).hexdigest() == record["artifacts"][file], file)
    require("fb0de76606e0c3141f856db092dc478f04b917243c5065af95b910aae629ce18  drivers/net/can/slcan.c"
            in record["sources"], "SLCAN source")
    for file in ("1bb0a691e3df0a8d1253247ebf434946185489a6ccf33df06e0c6fe783aad779  bin/cansend",
                 "83f1e0e06ad5f0f4c6a6e46556bc7d8b88e048079426b919c0063b4312dbfa21  bin/candump"):
        require(file in record["guest"], "unmodified can-utils")
    require(record["qemu"][0] == "qemu-system-aarch64", "emulator")
    require(record["qemu"][record["qemu"].index("-nic") + 1] == "none", "external NIC")
    for name in ("Image", "initramfs.cpio.gz", "config"):
        require(re.fullmatch("[0-9a-f]{64}", record["artifacts"][name]), "guest artifact " + name)


def audit(console, events):
    lines = console.splitlines()
    require(lines.count("READY") == 1, "guest startup")
    start = lines.index("READY")
    boot = lines[:start]
    for marker in ("slcan: serial line CAN interface driver", "can: raw protocol",
                   "ATTACHED line=17 dev=slcan0", "MONITOR candump -x can0,555:C00007FF",
                   "COUNTS tx=0 rx=0 dropped=0 errors=0"):
        require(boot.count(marker) == 1, "missing or repeated startup record " + marker)
    require(any("can0: <NOARP,UP,LOWER_UP>" in t for t in boot), "can0 link")
    require(any(x.startswith("Linux version 5.13.0-rc1 ") for x in boot), "kernel version")
    require(not any(x.startswith(("SERIAL ", "CANDUMP ", "FAIL ")) for x in boot), "early traffic")

    # Reject any added frame or counter, even if a matching duplicate was also
    # added to the structured transcript. The second request has a bad CRC.
    tx = rx = 0
    requests = messages()
    replies = [b ^ 0xA5 for i, (_, b) in enumerate(requests) if i != 1]
    entries = iter(events)
    rows = iter(lines[start + 1:])

    def take():
        row = next(rows, None)
        require(row is not None, "truncated console")
        return row

    def counts(kind):
        require(take() == f"COUNTS tx={tx} rx={rx} dropped=0 errors=0", "kernel packet counters")
        require(take() == ("QUIET" if kind == "quiet" else "DONE"), "quiet or end marker")
        require(next(entries, None) == dict(event=kind, tx=tx, rx=rx), "stream counters")

    for index in range(len(requests) + 1):
        if index < len(requests):
            ident, value = requests[index]
            require(ident != 0x555, "local echo overlaps the RX filter")
            token = f"t{ident:03X}1{value:02X}"
            require(take() == f"SERIAL {token} CR", "wrong SLCAN message")
            require(next(entries, None) == dict(event="tx", cansend=f"{ident:03X}#{value:02X}",
                                                serial=token + "\r"), "outgoing frame")
            tx += 1
        if index >= 2:
            byte = f"{replies[rx]:02X}"
            line = take()
            require(line.split() == ["CANDUMP", "can0", "RX", "-", "-", "555", "[1]", byte],
                    "missing, reordered or looped-back candump frame")
            require(next(entries, None) == dict(event="rx", serial=f"t5551{byte}\r",
                                                candump=line.removeprefix("CANDUMP ")), "receive frame")
            rx += 1
        counts("quiet")
    counts("end")
    require(list(rows) == ["EXIT 0", "reboot: Power down"], "shutdown or extra data")
    require(list(entries) == [], "extra structured events")
    return dict(tx=tx, rx=rx, quiet=len(requests) + 1)


def check(root):
    root = Path(root)
    provenance(json.loads((root / "guest-build.json").read_text()))
    console = root / "guest.log"
    if not console.exists():
        console = root / "guest.txt"
    return audit(console.read_text(), json.loads((root / "stream.json").read_text()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    print(check(parser.parse_args().trace))
