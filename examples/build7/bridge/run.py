# SPDX-License-Identifier: Apache-2.0
"""Build the four images, run the public-pin bench and check the captures."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

from examples.build7.bridge.decode import check_all
from examples.build7.bridge.firmware import PROFILE, programs
from tools.hardware_profile import profile
from tools.sram_simulation import sram_models

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
REQUESTS = bytes.fromhex("c7 35 80 01 55 aa 00 96 ff 7f f0 0f 42 18")
CASES = ("healthy", "stale", "wrong-address")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compile_design(out, netlist, cells):
    if netlist:
        logic = [cells / name for name in ("sg13cmos5l_udp.v", "sg13cmos5l_stdcell.v")]
        logic.append(netlist)
    else:
        logic = [ROOT / path for path in profile(PROFILE)["rtl_sources"]]
    fixture = ROOT / "experiments/hx711_timing"
    sources = sram_models(ROOT) + logic + [HERE / "parallel_tb.sv"]
    subprocess.run(["iverilog", "-g2012", "-DFUNCTIONAL", "-s", "parallel_tb",
                    "-I", fixture, "-o", out / "parallel.vvp", *sources], check=True)
    return {path.name: digest(path) for path in sources + [fixture / "loader_tasks.vh"]}


def simulate(out, case):
    dest = out / case
    dest.mkdir(exist_ok=True)
    images = programs(stale_once=case == "stale", wrong_address=case == "wrong-address")
    sizes = []
    for i, words in enumerate(images):
        (dest / f"e{i}.hex").write_text("".join(f"{word:04x}\n" for word in words))
        sizes.append(f"+S{i}={len(words)}")
    (dest / "requests.hex").write_text("".join(f"{v:02x}\n" for v in REQUESTS))
    with (dest / "run.log").open("w") as log:
        rc = subprocess.run(["vvp", out / "parallel.vvp", *sizes], cwd=dest,
                            stdout=log, stderr=subprocess.STDOUT).returncode
    if rc:
        raise RuntimeError(f"{case}: {(dest / 'run.log').read_text()[-1500:]}")
    return [len(words) for words in images]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--netlist", type=Path, help="functional gate netlist")
    parser.add_argument("--cells", type=Path, help="directory of sg13cmos5l Verilog models")
    parser.add_argument("--compare", type=Path, help="previous run to match byte for byte")
    args = parser.parse_args()
    if bool(args.netlist) != bool(args.cells):
        parser.error("--netlist and --cells must be supplied together")
    out = args.out.resolve()
    if args.compare and args.compare.resolve() == out:
        parser.error("choose separate output and reference directories")
    out.mkdir(parents=True, exist_ok=False)
    receipt = out / "summary.json"
    design = compile_design(out, args.netlist, args.cells)
    sizes = {name: simulate(out, name) for name in CASES}
    result = check_all(out)
    summary = {
        "clock_hz": 50_000_000,
        "design": "functional gates" if args.netlist else "RTL",
        "sources_sha256": design,
        "image_words": sizes,
        "captured_sha256": {str(path.relative_to(out)): digest(path)
                            for case in CASES for path in sorted((out / case).iterdir())
                            if path.suffix in (".csv", ".hex")},
        "decoded": result,
    }
    if args.compare:
        for name, expected in summary["captured_sha256"].items():
            if digest(args.compare / name) != expected:
                raise ValueError(f"{name} differs from reference")
        summary["reference_summary_sha256"] = digest(args.compare / "summary.json")
    receipt.write_text(json.dumps(summary, indent=2) + "\n")
    print(f"{summary['design']} passed, see {receipt}")


if __name__ == "__main__":
    main()
