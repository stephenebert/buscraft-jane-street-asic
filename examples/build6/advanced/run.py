# SPDX-License-Identifier: Apache-2.0
"""Replay the four unmodified CAN, LIN and SMBus firmware images."""
import argparse
import json
from pathlib import Path
import subprocess

from examples.build6.advanced.decode import check
from examples.build6.advanced.stimulus import write
from examples.build6.run import digest
from examples.sram512.assemble import IMAGES
from tools.hardware_profile import profile
from tools.sram_simulation import sram_models

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--netlist", type=Path)
    parser.add_argument("--cells", type=Path)
    parser.add_argument("--compare", type=Path)
    args = parser.parse_args()
    if bool(args.cells) != bool(args.netlist):
        parser.error("--cells and --netlist must be supplied together")
    out = args.out.resolve()
    if args.compare and args.compare.resolve() == out:
        parser.error("reference and output must differ")
    out.mkdir(parents=True, exist_ok=True)
    receipt = out / "summary.json"
    receipt.unlink(missing_ok=True)
    images = {}
    for name, assemble, size, expected in IMAGES:
        if name not in ("can-sampler.hex", "can-crc.hex", "lin.hex", "smbus.hex"):
            continue
        words = assemble().words
        (out / name).write_text("".join(f"{word:04x}\n" for word in words))
        if len(words) != size or digest(out / name) != expected:
            raise ValueError(f"{name} no longer matches Build 5")
        images[name] = {"words": size, "sha256": expected}
    if len(images) != 4:
        raise ValueError("missing Build 5 image")
    write(out / "stimulus.txt")
    loader = ROOT / "experiments/hx711_timing"
    if args.netlist:
        logic = [args.cells / name for name in ("sg13cmos5l_udp.v", "sg13cmos5l_stdcell.v")]
        logic.append(args.netlist)
    else:
        logic = [ROOT / path for path in profile("flex-quad-512")["rtl_sources"]]
    sources = sram_models(ROOT) + logic + [HERE / "buses_tb.sv"]
    subprocess.run(["iverilog", "-g2012", "-DFUNCTIONAL", "-s", "buses_tb",
                    "-I", loader, "-o", out / "buses.vvp", *sources], check=True)
    with (out / "run.log").open("w") as log:
        ret = subprocess.run(["vvp", "buses.vvp"], cwd=out, stdout=log, stderr=subprocess.STDOUT)
    if ret.returncode:
        raise RuntimeError((out / "run.log").read_text()[-1200:])
    summary = {
        "design": "functional gates" if args.netlist else "RTL",
        "sources_sha256": {p.name: digest(p) for p in sources + [loader / "loader_tasks.vh"]},
        "images": images,
        "pins_sha256": digest(out / "pins.csv"),
        "stimulus_sha256": digest(out / "stimulus.txt"),
        "decoded": check(out / "pins.csv"),
    }
    if args.compare:
        for name in [*images, "pins.csv", "stimulus.txt"]:
            if digest(out / name) != digest(args.compare / name):
                raise ValueError(f"{name} differs from the reference")
        summary["reference_summary_sha256"] = digest(args.compare / "summary.json")
    receipt.write_text(json.dumps(summary, indent=2) + "\n")
    print(f"{summary['design']} passed, see {receipt}")


if __name__ == "__main__":
    main()
