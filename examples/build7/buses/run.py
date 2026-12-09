# SPDX-License-Identifier: Apache-2.0
"""Run the 50 MHz CAN, LIN and SMBus fixture and independently decode the pins."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess

from examples.build6.advanced.timing import audit, schedule
from tools.hardware_profile import WIDE, profile
from tools.sram_simulation import sram_models
from . import can_ack, lin, smbus

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
IMAGES = (
    ("can-sampler.hex", can_ack.sampler, 284, "cadbe3ad3f8c843affdec06e7b0456ea5cc2ab11d1e9c9c04a820ee1d88feb46"),
    ("can-crc.hex", can_ack.crc_checker, 140, "b6409684043d77505161c4064cc7c04aa45a75c287e97cc0cb9924bfdce3638d"),
    ("lin.hex", lin.assemble, 132, "4c65c7f487694e76a21f9dadb85a1af3ded7ab7f5497546f413f1fce173f0f23"),
    ("smbus.hex", smbus.assemble, 132, "1138a350b46b2d08f682c3a705d1c765db2edf8a290558ff3b27ddd881e26200"),
)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def assemble_images(out):
    images = {}
    for name, assemble, size, expected in IMAGES:
        words = assemble().words
        path = out / name
        path.write_text("".join(f"{word:04x}\n" for word in words))
        if len(words) != size or digest(path) != expected:
            raise ValueError(f"{name} differs from the tested 50 MHz image")
        images[name] = {"words": size, "sha256": expected}
    return images


def compile_design(out, netlist, cells):
    if netlist:
        logic = [cells / name for name in ("sg13cmos5l_udp.v", "sg13cmos5l_stdcell.v")]
        logic.append(netlist)
    else:
        logic = [ROOT / path for path in profile(WIDE)["rtl_sources"]]
    loader = ROOT / "experiments/hx711_timing"
    sources = sram_models(ROOT) + logic + [HERE / "timed_buses_tb.sv"]
    subprocess.run(["iverilog", "-g2012", "-DFUNCTIONAL", "-s", "timed_buses_tb",
                    "-I", loader, "-o", out / "buses.vvp", *sources], check=True)
    return {p.name: digest(p) for p in sources + [loader / "loader_tasks.vh"]}


def check_capture(folder, name, expected):
    rows = audit.load_events(folder / "events.csv")
    # The input waveforms are specified in absolute picoseconds, independently of the DUT clock.
    seen = []
    for time, host, _, _ in rows:
        if not seen or host != seen[-1][1]:
            seen.append((time, host))
    seen.append((rows[-1][0], rows[-1][1]))
    if seen != expected:
        raise ValueError(f"{name} host events differ from the scheduled requests")
    return audit.decode(rows, require_drive=name == "aligned")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path, help="new output directory")
    parser.add_argument("--netlist", type=Path, help="functional gate netlist")
    parser.add_argument("--cells", type=Path, help="IHP standard-cell Verilog directory")
    parser.add_argument("--schedule", choices=(*schedule.SHIFTS, "all"), default="aligned")
    args = parser.parse_args()
    if bool(args.cells) != bool(args.netlist):
        parser.error("--cells and --netlist must be supplied together")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    images = assemble_images(out)
    sources = compile_design(out, args.netlist, args.cells)
    names = list(schedule.SHIFTS) if args.schedule == "all" else [args.schedule]
    transitions = schedule.streams()
    cases = {}
    for i, name in enumerate(names):
        folder = out / f"case{i}"
        folder.mkdir()
        stream = list(schedule.events(transitions, name))
        (folder / "stimulus.txt").write_text("".join(f"{t} {h:02x}\n" for t, h in stream))
        cases[name] = (folder, stream)

    with (out / "run.log").open("w") as log:
        subprocess.run(["vvp", "buses.vvp", f"+COUNT={len(names)}"], cwd=out,
                       stdout=log, stderr=subprocess.STDOUT, check=True)
    if f"COMPLETE {len(names)}" not in (out / "run.log").read_text().splitlines():
        raise RuntimeError("simulation stopped early")
    summary = {"clock_hz": 50_000_000, "design": "functional gates" if args.netlist else "RTL",
               "images": images, "sources_sha256": sources, "cases": {}}
    for name, (folder, stream) in cases.items():
        decoded = check_capture(folder, name, stream)
        summary["cases"][name] = {
            "folder": folder.name, "stimulus_sha256": digest(folder / "stimulus.txt"),
            "events_sha256": digest(folder / "events.csv"), "rounds": decoded,
        }
        print(f"{name} passed on {summary['design']} at 50 MHz. All three buses recovered.")
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    main()
