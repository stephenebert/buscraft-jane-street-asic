"""Map the complete programmable top to pinned CMOS5L cells.

This is a synthesis cell-area measurement, not routed area or timing signoff.
All physical-interface inputs and outputs remain live. Program storage is
synthesized into standard-cell flip-flops and logic, not an SRAM macro.
Python 3.9 and the native OSS CAD Suite are sufficient for this check.
"""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import subprocess


ROOT = Path(__file__).resolve().parents[1]
TOP = "tt_um_stephen_ebert_protocol"
PDK_REV = "2bbec755dc67ca3db0261c3d6163e15735d66710"
LIB_NAME = "sg13cmos5l_stdcell_typ_1p20V_25C.lib"
LIB_SHA256 = "34163f3e7de9f854afac57332ba06f1739b78e7ac35660a8a5ddd39c570124ad"
SOURCES = (ROOT / "src/programmable_output.v", ROOT / "src/project.v")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(command):
    result = subprocess.run([str(value) for value in command], cwd=ROOT,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True)
    if result.returncode:
        raise RuntimeError("command failed: %r\n%s" % (command, result.stdout))
    return result.stdout.strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tool-bin", type=Path,
                        default=ROOT / "build/tools/oss-cad-suite/bin")
    parser.add_argument("--liberty", type=Path,
                        default=ROOT / "build/tools" / LIB_NAME)
    parser.add_argument("--output", type=Path,
                        default=ROOT / "results/uart_baseline_area.json")
    parser.add_argument("--build-dir", type=Path,
                        default=ROOT / "build/uart-baseline-area")
    args = parser.parse_args()
    liberty = args.liberty.resolve()
    if digest(liberty) != LIB_SHA256:
        raise RuntimeError("Liberty SHA256 differs from the pinned CMOS5L library")
    hashes = {str(path.relative_to(ROOT)): digest(path) for path in SOURCES}
    yosys = args.tool_bin.resolve() / "yosys"
    build = args.build_dir.resolve()
    build.mkdir(parents=True, exist_ok=True)
    log = build / "yosys.log"
    netlist = build / "mapped.json"
    # JSON quoting is used for Yosys arguments, never for a shell command.
    quote = lambda path: json.dumps(str(path))
    script = (
        "read_verilog " + " ".join(quote(path) for path in SOURCES) + "; "
        "synth -top " + TOP + " -flatten; delete t:$scopeinfo; check -assert; "
        "select -assert-none t:$dlatch t:$adlatch t:$_DLATCH_*; "
        "dfflibmap -liberty " + quote(liberty) + "; "
        "abc -liberty " + quote(liberty) + "; clean; "
        "stat -liberty " + quote(liberty) + "; "
        "write_json " + quote(netlist)
    )
    (build / "map.ys").write_text(script + "\n")
    run([yosys, "-Q", "-T", "-q", "-l", log, "-s", build / "map.ys"])
    for path in SOURCES:
        if digest(path) != hashes[str(path.relative_to(ROOT))]:
            raise RuntimeError("source changed during mapping; rerun: " + str(path))
    module = json.loads(netlist.read_text())["modules"][TOP]
    counts = Counter(cell["type"] for cell in module["cells"].values())
    unmapped = [kind for kind in counts if not kind.startswith("sg13cmos5l_")]
    if unmapped:
        raise RuntimeError("unmapped cells: " + ", ".join(unmapped))
    expected_ports = {
        "ui_in": ("input", 8), "uo_out": ("output", 8),
        "uio_in": ("input", 8), "uio_out": ("output", 8),
        "uio_oe": ("output", 8), "ena": ("input", 1),
        "clk": ("input", 1), "rst_n": ("input", 1),
    }
    actual_ports = {name: (port["direction"], len(port["bits"]))
                    for name, port in module["ports"].items()}
    if actual_ports != expected_ports:
        raise RuntimeError("mapped top-level port contract changed")
    area = re.search(r"Chip area for module .*?:\s+([0-9.]+)", log.read_text())
    if area is None:
        raise RuntimeError("missing cell-area result: " + str(log))
    program_words = {name: net["bits"]
                     for name, net in module.get("netnames", {}).items()
                     if re.search(r"\bprogram_memory\[\d+\]$", name)}
    program_bits = [bit for bits in program_words.values() for bit in bits]
    valid_bits = module["netnames"]["core.program_valid"]["bits"]
    flop_outputs = {bit for cell in module["cells"].values()
                    if cell["type"].startswith("sg13cmos5l_df")
                    for bit in cell["connections"]["Q"]}
    if (len(program_words) != 64 or any(len(bits) != 16 for bits in program_words.values())
            or len(set(program_bits)) != 1024 or len(set(valid_bits)) != 64
            or not set(program_bits + valid_bits).issubset(flop_outputs)
            or set(program_bits).intersection(valid_bits)):
        raise RuntimeError("writable program or validity storage was unexpectedly optimized")
    report = {
        "scope": "complete programmable top; mapped cell area only, no routed area or timing",
        "top_module": TOP,
        "sources_sha256": hashes,
        "mapping_script_sha256": digest(build / "map.ys"),
        "runner_sha256": digest(Path(__file__)),
        "yosys": run([yosys, "-V"]),
        "pdk_revision": PDK_REV,
        "liberty": liberty.name,
        "liberty_sha256": digest(liberty),
        "clock_target_ns": 50,
        "timing_analyzed": False,
        "program_storage": "64x16 writable program plus validity; standard-cell storage, no SRAM macro",
        "all_top_ports_preserved": True,
        "mapped_cells": sum(counts.values()),
        "cell_area_um2": float(area.group(1)),
        "cell_types": dict(sorted(counts.items())),
        "program_storage_flop_bits": 1024,
        "program_validity_flop_bits": 64,
        "log": str(log.relative_to(ROOT)),
        "netlist": str(netlist.relative_to(ROOT)),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"output": str(args.output), "mapped_cells": report["mapped_cells"],
                      "cell_area_um2": report["cell_area_um2"]}, indent=2))


if __name__ == "__main__":
    main()
