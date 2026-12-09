# SPDX-License-Identifier: Apache-2.0
"""Compare the revised bridge with the original failure using only public pins."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

from examples.build7.bridge import baseline, firmware
from examples.build7.bridge.regression.decode import check
from tools.hardware_profile import profile
from tools.sram_simulation import sram_models

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
NETLIST = "40024a5bec0fa2cfe1d11029f039886842481fe253c1084cf4a7499563140f4a"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def simulate(out, netlist, cells):
    loader = ROOT / "experiments/hx711_timing"
    if netlist:
        netlist, cells = netlist.resolve(), cells.resolve()
        if sha(netlist) != NETLIST:
            raise ValueError("expected the hosted Build 7 gate netlist")
        logic = [cells / "sg13cmos5l_udp.v", cells / "sg13cmos5l_stdcell.v", netlist]
    else:
        logic = [ROOT / p for p in profile(firmware.PROFILE)["rtl_sources"]]
    sources = sram_models(ROOT) + logic + [HERE / "boundaries.sv"]
    subprocess.run(["iverilog", "-g2012", "-DFUNCTIONAL", "-s", "boundaries", "-I", loader,
                    "-o", out / "sim.vvp", *sources], check=True)
    suites = {}
    for name, module in [("original", baseline), ("repaired", firmware)]:
        dest = out / name
        dest.mkdir()
        spi, uart = module.spi_target(), module.uart_forwarder(firmware.DATA)
        for kind, words in [("spi", spi), ("uart", uart)]:
            (dest / (kind + ".hex")).write_text("".join(f"{word:04x}\n" for word in words))
        with (dest / "run.log").open("w") as log:
            subprocess.run(["vvp", out / "sim.vvp", f"+N2={len(spi)}", f"+N3={len(uart)}",
                            f"+OLD={int(name == 'original')}"], cwd=dest, stdout=log,
                           stderr=subprocess.STDOUT, check=True)
        suites[name] = {"spi_words": len(spi), "uart_words": len(uart),
                        "sha256": {p: sha(dest / p) for p in ("spi.hex", "uart.hex", "pins.csv")}}
    inputs = sources + [loader / "loader_tasks.vh", HERE / "run.py", HERE / "decode.py",
                        HERE.parent / "decode.py", HERE.parent.parent / "mailbox/decode.py",
                        HERE.parent / "firmware.py", HERE.parent / "baseline.py"]
    hashes = {}
    for path in inputs:
        if path == netlist:
            key = "hosted_netlist"
        elif path in logic and netlist:
            key = path.name
        else:
            key = path.relative_to(ROOT).as_posix()
        hashes[key] = sha(path)
    return {"model": "functional gates" if netlist else "RTL",
            "sources": hashes, "suites": suites}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--netlist", type=Path)
    parser.add_argument("--cells", type=Path)
    parser.add_argument("--compare", type=Path)
    args = parser.parse_args()
    if bool(args.netlist) != bool(args.cells):
        parser.error("--netlist and --cells must be used together")
    out = args.out.resolve()
    if args.compare and args.compare.resolve() == out:
        parser.error("choose different output and comparison directories")
    out.mkdir(parents=True)
    result = simulate(out, args.netlist, args.cells)
    result["outcomes"] = check(out)
    if args.compare:
        for name, suite in result["suites"].items():
            for file, expected in suite["sha256"].items():
                if sha(args.compare / name / file) != expected:
                    raise ValueError(f"{name}/{file} differs from reference")
        result["comparison"] = "firmware and pin captures identical"
    (out / "summary.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(result["model"], result["outcomes"])


if __name__ == "__main__":
    main()
