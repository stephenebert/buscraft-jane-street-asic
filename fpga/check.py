#!/usr/bin/env python3
"""Simulate pad behavior and synthesize the board-neutral FPGA wrapper."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]


def tool_default(name: str, subdir: str = "bin") -> str:
    bundled = ROOT / "build/tools/oss-cad-suite" / subdir / name
    return str(bundled) if bundled.is_file() else (shutil.which(name) or name)


def yosys_path(path: Path) -> str:
    return '"' + str(path).replace("\\", "\\\\").replace('"', '\\"') + '"'


def hashes(paths: list[Path]) -> dict[str, str]:
    return {
        str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in paths
    }


def run(command: list[str], log: Path) -> str:
    result = subprocess.run(
        command, cwd=ROOT, text=True, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, check=False,
    )
    log.write_text(result.stdout)
    if result.returncode:
        raise SystemExit(f"Failed ({result.returncode}); see {log}\n{result.stdout[-6000:]}")
    return result.stdout


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iverilog", default=tool_default("iverilog"))
    # The OSS CAD Suite bin/vvp launcher may override Python settings. The
    # libexec binary also works for this standalone Verilog testbench.
    parser.add_argument("--vvp", default=tool_default("vvp", "libexec"))
    parser.add_argument("--yosys", default=tool_default("yosys"))
    parser.add_argument("--output-dir", type=Path, default=ROOT / "build/fpga-wrapper")
    args = parser.parse_args()
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    sources = [ROOT / name for name in (
        "src/programmable_output.v", "src/project.v", "fpga/protocol_fpga.v",
    )]
    testbench = ROOT / "fpga/tb_protocol_fpga.v"
    initial_hashes = hashes(sources + [testbench, Path(__file__).resolve()])
    binary = output / "simulation.vvp"
    run([
        args.iverilog, "-g2012", "-s", "tb_protocol_fpga", "-o", str(binary),
        *(str(path) for path in sources), str(testbench),
    ], output / "compile.log")
    simulation = run([args.vvp, str(binary)], output / "simulation.log")
    if "PASS: FPGA wrapper electrical resolution, loader and feedback" not in simulation:
        raise SystemExit("The wrapper testbench did not report success.")
    print(simulation.strip())

    netlist = output / "generic.json"
    script = output / "synth.ys"
    script.write_text(
        "read_verilog " + " ".join(yosys_path(path) for path in sources) + "\n"
        "tribuf\n"
        "synth -top protocol_fpga -flatten\n"
        "check -assert\n"
        "stat\n"
        f"write_json {yosys_path(netlist)}\n"
    )
    run([args.yosys, "-s", str(script)], output / "synthesis.log")
    module = json.loads(netlist.read_text())["modules"]["protocol_fpga"]
    ports = module["ports"]
    expected = {
        "clk20": ("input", 1), "reset_n": ("input", 1),
        "enable": ("input", 1), "loader_data": ("input", 8),
        "loader_command": ("input", 2), "loader_request": ("input", 1),
        "loader_acknowledge": ("output", 1), "status": ("output", 8),
        "protocol": ("inout", 4),
    }
    actual = {name: (port["direction"], len(port["bits"])) for name, port in ports.items()}
    if actual != expected:
        raise SystemExit(f"Unexpected top-level interface: {actual}")
    cells = module["cells"]
    tristates = [cell for cell in cells.values() if cell["type"] == "$_TBUF_"]
    destinations = [bit for cell in tristates for bit in cell["connections"]["Y"]]
    if len(tristates) != 4 or sorted(destinations) != sorted(ports["protocol"]["bits"]):
        raise SystemExit("Expected exactly one retained tristate buffer per physical pad.")
    if any("LATCH" in cell["type"].upper() for cell in cells.values()):
        raise SystemExit("Unexpected inferred latch in the wrapper design.")
    if initial_hashes != hashes(sources + [testbench, Path(__file__).resolve()]):
        raise SystemExit("Sources changed during validation; run the check again.")
    result = {
        "simulation": "pass",
        "generic_synthesis": "pass",
        "physical_pad_tristates": len(tristates),
        "generic_cell_count": len(cells),
        "source_sha256": initial_hashes,
        "scope": "Board-neutral elaboration and generic synthesis only; no FPGA fit or timing claim.",
    }
    (output / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(f"PASS: generic synthesis retains {len(tristates)} physical pad tristates.")
    print(f"Results: {output / 'result.json'}")


if __name__ == "__main__":
    main()
