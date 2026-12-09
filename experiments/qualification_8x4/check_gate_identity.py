#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Identify each engine on a routed Buscraft gate netlist using only public pins."""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess

from run_layout import ROOT, TECH, sha, write

REGISTERS = ("magic", "loader_abi", "isa", "features", "program_words", "build_profile")
EXPECTED = {3: (0xbcf1, 0x100, 2, 0x1f, 128, 3),
            4: (0xbcf1, 0x100, 3, 0x3f, 128, 4)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--netlist", required=True, type=Path)
    parser.add_argument("--assets", required=True, type=Path)
    parser.add_argument("--expected-build", required=True, type=int, choices=EXPECTED)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--iverilog", default="iverilog")
    parser.add_argument("--vvp", default="vvp")
    args = parser.parse_args()
    compiler, simulator = shutil.which(args.iverilog), shutil.which(args.vvp)
    if not compiler or not simulator:
        parser.error("install Icarus Verilog and vvp on PATH or pass their executable paths")
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    netlist = args.netlist.resolve()
    models = args.assets.resolve() / "official-pdk" / TECH / "libs.ref/sg13cmos5l_stdcell/verilog"
    udp, cells = (models / f"sg13cmos5l_{name}.v" for name in ("udp", "stdcell"))
    bench = Path(__file__).resolve().with_name("gate_identity.v")
    helpers = ROOT / "experiments/hx711_timing/loader_tasks.vh"
    binary = out / "gate_identity.vvp"
    expected = dict(zip(REGISTERS, EXPECTED[args.expected_build]))
    compile_cmd = [compiler, "-g2012", "-DFUNCTIONAL", "-DSIM", "-s", "gate_identity", "-I",
                   str(helpers.parent), "-o", str(binary), *map(str, (udp, cells, netlist, bench))]
    commands = [compile_cmd, [simulator, str(binary)]]
    write(out / "inputs.json", {"commands": commands, "expected": expected,
          "inputs_sha256": {str(p): sha(p) for p in (udp, cells, netlist, bench, helpers)}})
    for command, name in zip(commands, ("compile.log", "pins.log")):
        with (out / name).open("x") as log:
            subprocess.run(command, check=True, cwd=out, stdout=log, stderr=subprocess.STDOUT, timeout=120)
    records = re.findall(r"^IDENTITY (\d+) (\d+) ([0-9a-f]{4})$",
                         (out / "pins.log").read_text(), re.MULTILINE)
    if [(int(e), int(i)) for e, i, word in records] != [(e, i) for e in range(2) for i in range(6)]:
        raise ValueError("missing or malformed public identity observations")
    actual = [dict(zip(REGISTERS, (int(w, 16) for e, _, w in records if int(e) == bank))) for bank in range(2)]
    passed = actual == [expected, expected]
    record = {"status": "passed" if passed else "failed", "mode": "functional gates, no SDF",
              "netlist_sha256": sha(netlist), "expected": expected, "observed_by_engine": actual,
              "pins_log_sha256": sha(out / "pins.log")}
    write(out / "result.json", record)
    print(json.dumps(record, indent=2))
    if not passed:
        raise SystemExit("gate identity differs from requested build")


if __name__ == "__main__":
    main()
