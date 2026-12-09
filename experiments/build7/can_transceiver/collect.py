# SPDX-License-Identifier: Apache-2.0
"""Bind a complete pair of simulation directories to replayable pin records."""
import argparse
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from experiments.build7.blind import run as base
from .check import HERE, DELAY, control, read, require, verify
from .firmware import images
from .run import setup


def collect(primary, alternate, output):
    base.check_inputs()
    views = json.loads((primary / "views/inputs.json").read_text())
    receipt = dict(
        rxd_delay_ps=DELAY,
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
                "../can_arbitration/firmware.py",
                "../can_arbitration/run.py",
                "../can_arbitration/check.py",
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
    for key, root in (("primary", primary), ("alternate", alternate), ("control", primary)):
        alt = key == "alternate"
        misroute = key == "control"
        prefix = "" if key == "primary" else key + "-"
        require(base.digest((root / base.NET).read_bytes()) == base.FREEZE["netlist"], "netlist")
        with TemporaryDirectory() as tmp:
            setup(Path(tmp), alt, misroute)
            for mode in ["rtl", "gates"] + ([] if alt or misroute else list(views["views"])):
                name = prefix + mode
                folder = root / (name if misroute else mode)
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
                if misroute:
                    report = control(read(primary / mode / "events.csv"), read(path))
                else:
                    answer, report = verify(read(path), alt)
                    require(receipt.setdefault(key, answer) == answer, "view mismatch")
                receipt["runs"][name] = dict(sha256=base.digest(records[name]), checks=report)
            exact = records[prefix + "rtl"] == records[prefix + "gates"]
            require(exact, "functional TXD/RXD capture differs")
            receipt["comparison"][key] = "byte-identical"
    output.mkdir(parents=True, exist_ok=True)
    for name, data in records.items():
        if not name.endswith("gates"):
            (output / (name + ".csv")).write_bytes(data)
    base.save(output / "receipt.json", receipt)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("primary", type=Path)
    parser.add_argument("alternate", type=Path)
    parser.add_argument("output", type=Path)
    a = parser.parse_args()
    collect(a.primary, a.alternate, a.output)
