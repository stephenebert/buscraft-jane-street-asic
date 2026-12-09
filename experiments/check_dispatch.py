"""Run the independent RTL testbench and map the small dispatcher to CMOS5L.

This measures the dispatcher alone. It excludes context storage/execution,
synchronizers, output logic, placement, routing, and clock-tree overhead.
It does not measure maximum clock frequency or prove the complete chip fits.
"""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess


ROOT = Path(__file__).resolve().parents[1]
PDK_REV = "2bbec755dc67ca3db0261c3d6163e15735d66710"
LIB_NAME = "sg13cmos5l_stdcell_typ_1p20V_25C.lib"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(args):
    result = subprocess.run([str(x) for x in args], cwd=ROOT, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.returncode:
        raise RuntimeError("command failed: %r\n%s" % (args, result.stdout))
    return result.stdout.strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tool-bin", type=Path,
                        default=ROOT / "build/tools/oss-cad-suite/bin")
    parser.add_argument("--liberty", type=Path,
                        default=ROOT / "build/tools" / LIB_NAME)
    parser.add_argument("--output", type=Path,
                        default=ROOT / "build/dispatch-results.json")
    args = parser.parse_args()
    args.tool_bin = args.tool_bin.resolve()
    args.liberty = args.liberty.resolve()
    output_dir = ROOT / "build/dispatch"
    output_dir.mkdir(parents=True, exist_ok=True)
    rtl = ROOT / "experiments/rtl/threshold_dispatch.v"
    bench = ROOT / "experiments/rtl/threshold_dispatch_tb.v"
    report = {
        "scope": "dispatcher only; mapped cell area, no physical timing or full-chip result",
        "pdk_revision": PDK_REV,
        "liberty": args.liberty.name,
        "liberty_sha256": digest(args.liberty),
        "rtl_sha256": digest(rtl),
        "bench_sha256": digest(bench),
        "yosys": run([args.tool_bin / "yosys", "-V"]),
        "iverilog": run([args.tool_bin / "iverilog", "-V"]).splitlines()[0],
        "measurements": [],
    }
    for n in (1, 4, 8, 32, 64):
        simulation = output_dir / ("n%d.vvp" % n)
        run([args.tool_bin / "iverilog", "-g2012", "-s", "tb",
             "-P", "tb.N=%d" % n,
             "-P", "tb.EXHAUSTIVE=%d" % (n == 4),
             "-o", simulation, rtl, bench])
        test_output = run([args.tool_bin / "vvp", simulation])
        log = output_dir / ("n%d.log" % n)
        netlist = output_dir / ("n%d.json" % n)
        # These filenames are tool arguments, not shell commands.
        script = (f'read_verilog "{rtl}"; '
                  f'chparam -set N {n} threshold_dispatch; '
                  'synth -top threshold_dispatch; '
                  f'dfflibmap -liberty "{args.liberty}"; '
                  f'abc -liberty "{args.liberty}"; clean; '
                  f'stat -liberty "{args.liberty}"; '
                  f'write_json "{netlist}"')
        run([args.tool_bin / "yosys", "-Q", "-T", "-q", "-l", log,
             "-p", script])
        text = log.read_text()
        area = re.search(r"Chip area for module .*?:\s+([0-9.]+)", text)
        if area is None:
            raise RuntimeError("missing cell-area result: " + str(log))
        cells = json.loads(netlist.read_text())["modules"]["threshold_dispatch"]["cells"]
        counts = {}
        for cell in cells.values():
            kind = cell["type"]
            if not kind.startswith("sg13cmos5l_"):
                raise RuntimeError("unmapped cell: " + kind)
            counts[kind] = counts.get(kind, 0) + 1
        report["measurements"].append({
            "receivers": n, "test": test_output,
            "mapped_cells": len(cells), "cell_area_um2": float(area.group(1)),
            "cell_types": counts,
        })
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"output": str(args.output), "measurements": [
        {k: row[k] for k in ("receivers", "mapped_cells", "cell_area_um2", "test")}
        for row in report["measurements"]]}, indent=2))


if __name__ == "__main__":
    main()
