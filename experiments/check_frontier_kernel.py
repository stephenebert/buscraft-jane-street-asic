"""Independent deadline-bank RTL checks and optional CMOS5L cell mapping.

All selected kernels receive the same deterministic testbench stimuli. Frontier
variants have bounded interval capacity; the indexed kernel stores all N contexts.
Area wrappers drop debug outputs so measurement does not charge instrumentation.
This is a four-state programmable callback experiment, not a protocol ISA or
complete chip. Cell area is not placement area, routed timing, or maximum clock
frequency. One logical tick per clock is a functional contract, not timing closure.
The digital environment supplies external release intent separately from the
emulator's drives. A physical open-drain pad does not expose that hidden intent;
this test and area wrapper do not implement or validate a physical pad interface.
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


def run(command):
    result = subprocess.run([str(value) for value in command], cwd=ROOT,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if result.returncode:
        raise RuntimeError("command failed: %r\n%s" % (command, result.stdout))
    return result.stdout.strip()


def area_wrapper(kernel, n):
    return """module kernel_area(
      input clk, rst_n, enable, cfg_we,
      input [5:0] cfg_addr, input [3:0] cfg_data,
      input [1:0] cfg_initial_state, ext_release,
      output [1:0] drive_low, raw,
      output fault, fault_capacity, fault_time);
      %s #(.N(%d),.R(4),.TW(12),.L(1)) dut(
        .clk(clk),.rst_n(rst_n),.enable(enable),.cfg_we(cfg_we),
        .cfg_addr(cfg_addr),.cfg_data(cfg_data),.cfg_initial_state(cfg_initial_state),
        .ext_release(ext_release),.debug_theta(12'd1),
        .drive_low(drive_low),.raw(raw),.fault(fault),
        .fault_capacity(fault_capacity),.fault_time(fault_time));
    endmodule
    """ % (kernel, n)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tool-bin", type=Path, default=ROOT / "build/tools/oss-cad-suite/bin")
    parser.add_argument("--liberty", type=Path, default=ROOT / "build/tools" / LIB_NAME)
    parser.add_argument("--kernel", choices=("frontier", "frontier_compact", "indexed", "both"), default="both")
    parser.add_argument("--no-map", action="store_true")
    parser.add_argument("--quick", action="store_true", help="small smoke run, not full validation")
    parser.add_argument("--reuse-simulation", type=Path,
                        help="reuse a completed report only when bench, source hashes, and cases match")
    parser.add_argument("--output", type=Path, default=ROOT / "build/frontier-kernel-results.json")
    args = parser.parse_args()
    tools, liberty = args.tool_bin.resolve(), args.liberty.resolve()
    build = ROOT / "build/frontier-kernel"
    build.mkdir(parents=True, exist_ok=True)
    bench = ROOT / "experiments/rtl/frontier_kernel_tb.v"
    report = {"scope": "four-state callback kernels; finite digital simulation; mapped cell area only",
              "quick": args.quick, "bench_sha256": digest(bench),
              "iverilog": run([tools / "iverilog", "-V"]).splitlines()[0],
              "tests": [], "measurements": []}
    cached = None
    if args.reuse_simulation:
        cached = json.loads(args.reuse_simulation.read_text())
        if cached.get("bench_sha256") != report["bench_sha256"]:
            raise RuntimeError("cached simulation used a different testbench")
        report["simulation_source"] = str(args.reuse_simulation)
        report["simulation_source_sha256"] = digest(args.reuse_simulation)
    names = ("frontier", "indexed") if args.kernel == "both" else (args.kernel,)
    configs = ((4, 1, 0, 4), (64, 1, 0, 4)) if args.quick else (
        (4, 1, 1, 64), (4, 3, 0, 64), (8, 2, 0, 48), (64, 1, 0, 24), (64, 7, 0, 24))
    for name in names:
        kernel = name + "_kernel"
        bounded = name in ("frontier", "frontier_compact")
        rtl = ROOT / "experiments/rtl" / (kernel + ".v")
        if not rtl.exists():
            raise RuntimeError("missing kernel: " + str(rtl))
        source_hash = digest(rtl)
        for n, latency, exhaustive, random_cases in configs:
            if cached is not None:
                matches = [row for row in cached["tests"] if row["kernel"] == kernel
                           and row["rtl_sha256"] == source_hash and row["receivers"] == n
                           and row["region_capacity"] == (4 if bounded else None)
                           and row["latency"] == latency and row["random_luts"] == random_cases
                           and row["exhaustive_five_tick_histories"] == bool(exhaustive)]
                if len(matches) != 1 or not matches[0]["result"].startswith("PASS "):
                    raise RuntimeError("missing matching successful simulation for %s N%d L%d" % (kernel, n, latency))
                report["tests"].append(matches[0])
                continue
            simulation = build / ("%s-n%d-l%d.vvp" % (name, n, latency))
            run([tools / "iverilog", "-g2012", "-s", "tb", "-D", "DUT_MODULE=" + kernel,
                 "-P", "tb.N=%d" % n, "-P", "tb.R=4", "-P", "tb.TW=12",
                 "-P", "tb.L=%d" % latency, "-P", "tb.BOUNDED=%d" % bounded,
                 "-P", "tb.EXHAUSTIVE=%d" % exhaustive,
                 "-P", "tb.RANDOM_CASES=%d" % random_cases,
                 "-o", simulation, rtl, bench])
            outcome = run([tools / "vvp", simulation])
            if "PASS " not in outcome:
                raise RuntimeError("testbench did not report success: " + outcome)
            row = {"kernel": kernel, "rtl_sha256": source_hash, "receivers": n,
                   "region_capacity": 4 if bounded else None,
                   "latency": latency, "exhaustive_five_tick_histories": bool(exhaustive),
                   "random_luts": random_cases, "result": outcome}
            report["tests"].append(row)
            print(outcome, flush=True)
        if digest(rtl) != source_hash:
            raise RuntimeError("kernel changed during checks; rerun on a stable version: " + str(rtl))
        if args.no_map:
            continue
        for n in (8, 64):
            prefix = build / ("%s-n%d" % (name, n))
            wrapper = prefix.with_suffix(".v")
            log, netlist = prefix.with_suffix(".log"), prefix.with_suffix(".json")
            wrapper.write_text(area_wrapper(kernel, n))
            script = (f'read_verilog "{rtl}" "{wrapper}"; '
                      'synth -top kernel_area -flatten; delete t:$scopeinfo; check -assert; '
                      'select -assert-none t:$dlatch t:$adlatch; '
                      f'dfflibmap -liberty "{liberty}"; abc -liberty "{liberty}"; clean; '
                      f'stat -liberty "{liberty}"; write_json "{netlist}"')
            run([tools / "yosys", "-Q", "-T", "-q", "-l", log, "-p", script])
            area = re.search(r"Chip area for module .*?:\s+([0-9.]+)", log.read_text())
            if area is None:
                raise RuntimeError("missing cell area: " + str(log))
            cells = json.loads(netlist.read_text())["modules"]["kernel_area"]["cells"]
            counts = {}
            for cell in cells.values():
                kind = cell["type"]
                if not kind.startswith("sg13cmos5l_"):
                    raise RuntimeError("unmapped cell: " + kind)
                counts[kind] = counts.get(kind, 0) + 1
            row = {"kernel": kernel, "rtl_sha256": source_hash, "receivers": n,
                   "region_capacity": 4 if bounded else None,
                   "latency": 1, "timestamp_bits": 12, "mapped_cells": len(cells),
                   "cell_area_um2": float(area.group(1)), "cell_types": counts,
                   "debug_outputs_removed": True, "log": str(log.relative_to(ROOT))}
            report["measurements"].append(row)
            print(json.dumps({k: row[k] for k in ("kernel", "receivers", "mapped_cells", "cell_area_um2")}), flush=True)
        if digest(rtl) != source_hash:
            raise RuntimeError("kernel changed during checks; rerun on a stable version: " + str(rtl))
    if not args.no_map:
        report.update({"yosys": run([tools / "yosys", "-V"]), "pdk_revision": PDK_REV,
                       "liberty": liberty.name, "liberty_sha256": digest(liberty)})
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"output": str(args.output)}))


if __name__ == "__main__":
    main()
