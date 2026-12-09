# SPDX-License-Identifier: Apache-2.0
"""Bind a complete pair of simulation directories to replayable pin records."""
import argparse
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from experiments.build7.blind import run as base
from .check import HERE, compare, decode, read, require, verify
from .firmware import images, reply
from .run import setup, wire


def check_crc_map():
    """Sanity-check the affine constants on the host, separately from simulation."""
    for value in range(256):
        acc = list(reply(0))
        for i in range(8):
            if value & (1 << i):
                for j, part in enumerate(reply(1 << i)):
                    acc[j] ^= part ^ reply(0)[j]
        _, _, byte, crc, residue, _ = decode(list(map(int, wire(0x555, value ^ 0xA5))))
        require(acc == [byte, crc >> 7, (crc & 127) << 1] and residue == 0, "CRC map")
    return 256


def collect(primary, alternate, output):
    base.check_inputs()
    views = json.loads((primary / "views/inputs.json").read_text())
    receipt = dict(
        host_crc_map_values=check_crc_map(),
        clock_hz=50_000_000,
        bit_rate=125_000,
        hosted_commit=base.FREEZE["hosted_commit"],
        run_id=base.FREEZE["run_id"],
        netlist_sha256=base.FREEZE["netlist"],
        qualification_sha256=base.FREEZE["qualification_zip"],
        simulator=subprocess.check_output(
            ["vvp", "-V"], stderr=subprocess.STDOUT, text=True
        ).splitlines()[0],
        files={
            name: base.digest((HERE / name).read_bytes())
            for name in (
                "firmware.py",
                "run.py",
                "can_tb.sv",
                "check.py",
                "collect.py",
                "../../../examples/build7/buses/can_ack.py",
                "../../hx711_timing/loader_tasks.vh",
            )
        },
        engines=[
            dict(
                engine=e,
                route=f"{route:04X}",
                words=len(image.words),
                hex_sha256=base.digest((primary / "rtl" / f"engine{e}.hex").read_bytes()),
            )
            for e, (route, image) in enumerate(images())
        ],
        comparison={},
        runs={},
        propagation=views,
    )
    records = {}
    for alt, root in ((False, primary), (True, alternate)):
        key = "alternate" if alt else "primary"
        require(base.digest((root / base.NET).read_bytes()) == base.FREEZE["netlist"], "netlist")
        with TemporaryDirectory() as tmp:
            setup(Path(tmp), alt)
            for mode in ["rtl", "gates"] + ([] if alt else list(views["views"])):
                name = ("alternate-" if alt else "") + mode
                folder = root / mode
                for expected in Path(tmp).iterdir():
                    require(
                        (folder / expected.name).read_bytes() == expected.read_bytes(),
                        name + " " + expected.name,
                    )
                log = (folder / "log").read_text()
                warnings = [
                    line
                    for line in log.splitlines()
                    if any(w in line.lower() for w in ("warning", "error", "fatal", "unable to"))
                ]
                metadata = views["views"].get(mode, {})
                require(
                    "PASS engines active" in log
                    and len(warnings) == metadata.get("skipped_sections", 0)
                    and all(w.endswith("TIMINGCHECK not supported.") for w in warnings),
                    name + " log",
                )
                if metadata:
                    require(
                        base.digest((root / "views" / (mode + ".sdf")).read_bytes())
                        == metadata["adapted"],
                        name + " SDF",
                    )
                path = folder / "events.csv"
                records[name] = path.read_bytes()
                answer, report = verify(read(path), alt)
                require(receipt.setdefault(key, answer) == answer, "view mismatch")
                receipt["runs"][name] = dict(sha256=base.digest(records[name]), checks=report)
            receipt["comparison"][key] = compare(
                *(read(root / m / "events.csv") for m in ("rtl", "gates"))
            )
    output.mkdir(parents=True, exist_ok=True)
    for name, data in records.items():
        (output / (name + ".csv")).write_bytes(data)
    base.save(output / "receipt.json", receipt)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("primary", type=Path)
    parser.add_argument("alternate", type=Path)
    parser.add_argument("output", type=Path)
    a = parser.parse_args()
    collect(a.primary, a.alternate, a.output)
