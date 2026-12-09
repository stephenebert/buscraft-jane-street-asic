"""Map the byte-population architectures under identical CMOS5L constraints.

Reported area is the sum of mapped standard-cell areas. ABC's stime value is
an unrouted combinational estimate, not static timing analysis or timing closure.
The wrapper retains writable program storage, sampled-pad registers, and a
disabled-only XOR configuration register while removing debug-only ports.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
from pathlib import Path
import re
import subprocess
import time


ROOT = Path(__file__).resolve().parents[1]
KERNELS = ("byte_indexed", "byte_interned", "byte_frontier")
LIB_NAME = "sg13cmos5l_stdcell_typ_1p20V_25C.lib"
PDK_REV = "2bbec755dc67ca3db0261c3d6163e15735d66710"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(command):
    outcome = subprocess.run([str(arg) for arg in command], cwd=ROOT,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True)
    if outcome.returncode:
        raise RuntimeError("command failed: %r\n%s" % (command, outcome.stdout[-12000:]))
    return outcome.stdout.strip()


def relative(path):
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def liberty_cells(path):
    """Extract area and sequential classification from balanced cell blocks."""
    source = path.read_text()
    cells = {}
    for match in re.finditer(r"\bcell\s*\(\s*([^\s)]+)\s*\)\s*\{", source):
        depth, end = 1, match.end()
        while depth:
            if end >= len(source):
                raise RuntimeError("unterminated Liberty cell")
            if source[end] == "{":
                depth += 1
            elif source[end] == "}":
                depth -= 1
            end += 1
        body = source[match.end():end - 1]
        area = re.search(r"\barea\s*:\s*([0-9.eE+-]+)\s*;", body)
        cells[match.group(1).strip('"')] = {
            "area": float(area.group(1)) if area else 0.0,
            "ff": bool(re.search(r"\bff\s*\(", body)),
            "latch": bool(re.search(r"\blatch\s*\(", body)),
        }
    return cells


def wrapper(kernel, receivers):
    return """module kernel_area(
    input wire clk, rst_n, enable, cfg_we,
    input wire [5:0] cfg_addr,
    input wire [15:0] cfg_data,
    input wire [7:0] cfg_xor,
    input wire [1:0] pad_pins,
    output wire [1:0] drive_low,
    output wire fault, fault_capacity, fault_time
);
    // One sampler register; effective post-edge feedback delay is two ticks.
    reg [1:0] sampled_pins;
    reg [7:0] cfg_xor_q;
    always @(posedge clk) begin
        if (!rst_n || !enable) sampled_pins <= 2'b11;
        else sampled_pins <= pad_pins;
        if (!rst_n) cfg_xor_q <= 0;
        else if (!enable) cfg_xor_q <= cfg_xor;
    end
    %s #(.N(%d),.R(4),.TW(16),.L(2)) dut (
        .clk(clk),.rst_n(rst_n),.enable(enable),.cfg_we(cfg_we),
        .cfg_addr(cfg_addr),.cfg_data(cfg_data),.cfg_xor(cfg_xor_q),
        .sample_pins(sampled_pins),.debug_theta(16'd1),
        .drive_low(drive_low),.raw(),.fault(fault),
        .fault_capacity(fault_capacity),.fault_time(fault_time),
        .debug_tick(),.debug_region_count(),.debug_valid(),.debug_context()
    );
endmodule
""" % (kernel, receivers)


def mapping(args, kernel, receivers, library):
    started = time.monotonic()
    rtl = ROOT / "experiments/rtl" / (kernel + ".v")
    callback = ROOT / "experiments/rtl/byte_callback.vh"
    source_hashes = {relative(p): digest(p) for p in (rtl, callback)}
    folder = args.build_dir / ("%s-n%d" % (kernel, receivers))
    folder.mkdir(parents=True, exist_ok=True)
    wrapper_path = folder / "wrapper.v"
    wrapper_path.write_text(wrapper(kernel, receivers))
    constraints = folder / "abc.constr"
    constraints.write_text("set_driving_cell sg13cmos5l_buf_4\nset_load 5\n")
    log = folder / "yosys.log"
    netlist = folder / "mapped.json"
    verilog = folder / "mapped.v"
    script_path = folder / "map.ys"
    script = '\n'.join((
        'read_verilog -sv -I"%s" "%s" "%s"' % (rtl.parent, rtl, wrapper_path),
        'synth -top kernel_area -flatten',
        'delete t:$scopeinfo',
        'check -assert',
        'select -assert-none t:$dlatch t:$adlatch t:$_DLATCH_*',
        'dfflibmap -liberty "%s"' % args.liberty,
        'abc -liberty "%s" -constr "%s" -D 50000' % (args.liberty, constraints),
        'clean',
        'read_liberty -lib "%s"' % args.liberty,
        'check -assert',
        'stat -liberty "%s"' % args.liberty,
        'write_json "%s"' % netlist,
        'write_verilog -noattr -noexpr -nodec "%s"' % verilog,
        '',
    ))
    script_path.write_text(script)
    print("Mapping %s N%d" % (kernel, receivers), flush=True)
    run([args.tool_bin / "yosys", "-Q", "-T", "-q", "-l", log, "-s", script_path])
    log_text = log.read_text()
    top = json.loads(netlist.read_text())["modules"]["kernel_area"]
    cell_types = {}
    for cell in top["cells"].values():
        kind = cell["type"]
        if kind not in library:
            raise RuntimeError("unmapped cell in %s: %s" % (folder, kind))
        if library[kind]["latch"]:
            raise RuntimeError("mapped latch in %s: %s" % (folder, kind))
        cell_types[kind] = cell_types.get(kind, 0) + 1
    ff_types = {kind: number for kind, number in cell_types.items()
                if library[kind]["ff"]}
    area = sum(library[kind]["area"] * number for kind, number in cell_types.items())
    logged_area = re.findall(r"Chip area for module .*?:\s+([0-9.]+)", log_text)
    if not logged_area or abs(area - float(logged_area[-1])) > 0.02:
        raise RuntimeError("Liberty-summed and Yosys areas disagree: %s" % folder)
    program_nets = {name: record["bits"] for name, record in top["netnames"].items()
                    if re.fullmatch(r"dut\.program_mem\[\d+\]", name)}
    program_bits = [bit for bits in program_nets.values() for bit in bits]
    ff_outputs = {bit for cell in top["cells"].values()
                  if library[cell["type"]]["ff"]
                  for port, bits in cell["connections"].items()
                  if cell["port_directions"].get(port) == "output"
                  for bit in bits}
    retained_program_bits = set(program_bits) & ff_outputs
    if not retained_program_bits:
        raise RuntimeError("no mapped runtime program storage: %s" % folder)
    stime_lines = [line.strip() for line in log_text.splitlines()
                   if "ABC:" in line and "Delay" in line and "Area" in line]
    delay = None
    if stime_lines:
        found = re.search(r"Delay\s*=\s*([0-9.]+)", stime_lines[-1])
        if found:
            delay = float(found.group(1))
    if delay is None:
        raise RuntimeError("missing ABC stime delay estimate: %s" % folder)
    for path in (rtl, callback):
        if digest(path) != source_hashes[relative(path)]:
            raise RuntimeError("source changed during mapping: %s" % path)
    result = {
        "kernel": kernel, "receivers": receivers,
        "region_capacity": 4 if kernel == "byte_frontier" else None,
        "pool_capacity": 8 if kernel == "byte_interned" else None,
        "source_sha256": source_hashes,
        "sampler_register_stages": 1, "effective_post_edge_input_delay_ticks": 2,
        "output_latency_ticks": 2, "timestamp_bits": 16,
        "declared_program_words": 64, "declared_program_bits": 1024,
        "reachable_event_addresses": 40,
        "runtime_program_bits": len(retained_program_bits),
        "runtime_program_storage_kept": False,
        "program_storage_note": "Event codes 5, 6, and 7 are unreachable; dead program bits may be optimized out. Netnames alone can include undriven dead aliases, so this count includes only bits driven by mapped flip-flops.",
        "debug_outputs_removed": True,
        "common_pad_and_xor_registers_included": True,
        "mapped_cells": len(top["cells"]), "cell_area_um2": round(area, 6),
        "cell_types": dict(sorted(cell_types.items())),
        "flip_flop_cells": sum(ff_types.values()),
        "flip_flop_types": dict(sorted(ff_types.items())),
        "abc_stime_delay_ps": delay, "abc_stime_output": stime_lines,
        "no_unmapped_cells": True, "no_latches": True,
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "artifacts": {name: {"path": relative(path), "sha256": digest(path)}
                      for name, path in (("wrapper", wrapper_path), ("constraints", constraints),
                                         ("script", script_path), ("log", log),
                                         ("netlist_json", netlist), ("netlist_verilog", verilog))},
    }
    (folder / "measurement.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({key: result[key] for key in
                      ("kernel", "receivers", "mapped_cells", "cell_area_um2",
                       "flip_flop_cells", "abc_stime_delay_ps")}), flush=True)
    return result


def finalize_report(report, output):
    """Refresh reporting metadata without changing or relabeling mapped files."""
    execution_hash = report.get("mapping_execution_script_sha256", report["script_sha256"])
    current_hash = digest(Path(__file__).resolve())
    report["mapping_execution_script_sha256"] = execution_hash
    report["report_writer_script_sha256"] = current_hash
    report["script_sha256"] = current_hash
    report["contract_sha256"] = digest(ROOT / "experiments/rtl/byte_population_contract.md")
    if execution_hash != current_hash:
        report["metadata_revision_note"] = (
            "Sampling-delay terminology and provenance were updated after mapping. "
            "The RTL, Liberty, constraints, synthesis scripts, mapped netlists, and "
            "execution logs retain their original verified hashes. Generated wrappers "
            "from that execution used the old D=1 comment to denote one sampler register; "
            "the effective delay between post-edge pad resolution and ingestion is two ticks."
        )
    for row in report["measurements"]:
        row.pop("sample_delay_ticks", None)
        row["sampler_register_stages"] = 1
        row["effective_post_edge_input_delay_ticks"] = 2
        top = json.loads((ROOT / row["artifacts"]["netlist_json"]["path"]).read_text())["modules"]["kernel_area"]
        ff_outputs = {bit for cell in top["cells"].values()
                      if cell["type"] in row["flip_flop_types"]
                      for port, bits in cell["connections"].items()
                      if cell["port_directions"].get(port) == "output"
                      for bit in bits}
        for address in range(64):
            if address % 8 >= 5:
                continue
            bits = top["netnames"].get("dut.program_mem[%d]" % address, {}).get("bits", [])
            if len(bits) != 16 or not set(bits).issubset(ff_outputs):
                raise RuntimeError("reachable program word was removed: %s address %d" %
                                   (row["kernel"], address))
        row["reachable_runtime_program_bits"] = 640
        row["unreachable_runtime_program_bits"] = row["runtime_program_bits"] - 640
        folder = (ROOT / row["artifacts"]["wrapper"]["path"]).parent
        (folder / "measurement.json").write_text(json.dumps(row, indent=2) + "\n")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n")
    print("Wrote", relative(output.resolve()), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tool-bin", type=Path, default=ROOT / "build/tools/oss-cad-suite/bin")
    parser.add_argument("--liberty", type=Path, default=ROOT / "build/tools" / LIB_NAME)
    parser.add_argument("--build-dir", type=Path, default=ROOT / "build/byte-population/map")
    parser.add_argument("--output", type=Path, default=ROOT / "build/byte-population/measurements.json")
    parser.add_argument("--kernel", choices=KERNELS, action="append")
    parser.add_argument("--receivers", choices=(8, 64), type=int, action="append")
    parser.add_argument("--workers", choices=(1, 2), type=int, default=2)
    parser.add_argument("--refresh-report", type=Path,
                        help="verify existing artifacts and update metadata without remapping")
    args = parser.parse_args()
    args.tool_bin = args.tool_bin.resolve()
    args.liberty = args.liberty.resolve()
    args.build_dir = args.build_dir.resolve()
    if args.refresh_report:
        report = json.loads(args.refresh_report.read_text())
        if report["errors"]:
            raise RuntimeError("cannot finalize a failed mapping report")
        if digest(ROOT / report["liberty"]) != report["liberty_sha256"]:
            raise RuntimeError("Liberty changed after mapping")
        for row in report["measurements"]:
            for path, expected in row["source_sha256"].items():
                if digest(ROOT / path) != expected:
                    raise RuntimeError("RTL source changed after mapping: " + path)
            for artifact in row["artifacts"].values():
                if digest(ROOT / artifact["path"]) != artifact["sha256"]:
                    raise RuntimeError("mapped artifact changed: " + artifact["path"])
        finalize_report(report, args.output)
        return
    library = liberty_cells(args.liberty)
    report = {
        "scope": "mapped CMOS5L cell area and ABC unrouted estimate; not STA, routed timing, or power",
        "yosys": run([args.tool_bin / "yosys", "-V"]),
        "script_sha256": digest(Path(__file__).resolve()),
        "pdk_revision": PDK_REV, "liberty": relative(args.liberty),
        "liberty_sha256": digest(args.liberty),
        "constraints": {"driver": "sg13cmos5l_buf_4", "load_ff": 5, "target_delay_ps": 50000},
        "measurements": [], "errors": [],
    }
    jobs = [(kernel, n) for kernel in (args.kernel or KERNELS)
            for n in (args.receivers or (8, 64))]
    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        futures = {executor.submit(mapping, args, kernel, n, library): (kernel, n)
                   for kernel, n in jobs}
        for future in as_completed(futures):
            try:
                report["measurements"].append(future.result())
            except Exception as error:
                kernel, n = futures[future]
                row = {"kernel": kernel, "receivers": n, "error": str(error)}
                report["errors"].append(row)
                print(json.dumps(row), flush=True)
    report["measurements"].sort(key=lambda row: (row["kernel"], row["receivers"]))
    finalize_report(report, args.output)
    if report["errors"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
