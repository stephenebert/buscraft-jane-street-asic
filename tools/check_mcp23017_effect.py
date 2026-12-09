#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Run the bounded native Linux diagnostic path through public ASIC RTL pins.

Offline dependencies: local cc, cocotb/Icarus, and hash-pinned Linux source cache.
Every invocation requires a new output directory; failed runs remain inspectable.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
INPUTS = (
    "tools/check_mcp23017_effect.py", "test/test_mcp23017_effect_integration.py",
    "experiments/mcp23017_effect_firmware.py", "experiments/mcp23017_effect_model.py",
    "experiments/mcp23017_debugfs_source.py", "experiments/mcp23017_debugfs_shim.c",
    "experiments/mcp23x17_source.py", "test/test_eeprom_breakpoint.py",
    "test/test_programmable_output.py", "experiments/eeprom_breakpoint.py",
    "tools/protocol_program.py", "tools/uart_program.py",
    "test/tb.v", "src/project.v", "src/programmable_output.v",
)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def workload():
    cases = []
    for driver in ("old", "fixed"):
        for selected in ("read_clears_irq", "nonclearing_mock"):
            for mode, delay in (("fixed", 0), ("paired", 0), ("paired", 500)):
                cases.append(dict(id=f"{driver}_{selected}_{mode}_{delay}", driver=driver,
                    selected=selected, mode=mode, delay=delay, dump="dump", event="event"))
    for driver in ("old", "fixed"):
        for name in ("no_dump", "no_event"):
            cases.append(dict(id=f"{driver}_{name}", driver=driver,
                selected="read_clears_irq", mode="paired", delay=0,
                dump="no_dump" if name == "no_dump" else "dump",
                event="no_event" if name == "no_event" else "event"))
    cases.append(dict(id="stale_effect_rejected", driver="old", selected="read_clears_irq",
        mode="paired", delay=500, dump="dump", event="event", control="stale"))
    return dict(schema="mcp23017-public-effect-v1", cases=cases,
        acceptance=[
            "Old diagnostic dump loses the event under the clearing model; fixed range delivers exactly one event and deasserts IRQ.",
            "Old diagnostic bytes agree across models while IRQ effects differ; a nonclearing mock remains invalid after legitimate service.",
            "Selected paired continuations and ordinary fixed-model callbacks agree on native results, bus bytes and IRQ effects.",
            "No-extra-decision-hold run already reproduces the bug; inserting a 500-cycle decision hold does not change its application result.",
            "Each selected clear follows the eighth falling edge by at most12 core cycles; no IRQ-enable loss or unauthorized early effect.",
            "An input change during the held identical-data proposal rejects authorization with no response launch or interrupt clear.",
            "No-event and no-dump controls pass; a legitimate handler read may also be an effect disagreement, which is not itself a bug verdict."
        ],
        limits=[
            "Exact C excerpts and native cache/scheduling shims, not a Linux kernel or physical target.",
            "Host-assisted I2C framing with declared holds; no extra decision hold is not a claim that all framing is uninstrumented.",
            "One configured GPA0 input; no input changes after successful byte launch; P3 is a debugger policy input.",
            "Fixed phase 20MHz core and 100cycle controller half-period; analog timing and arbitrary phase untested.",
            "Shared-engine capable callback baseline; no developer-productivity or exclusive-capability claim."
        ])


def assess(output, rows):
    checks, traces = [], {}

    def check(name, actual, expected):
        checks.append(dict(name=name, actual=actual, expected=expected, passed=actual == expected))

    for row in rows:
        spec, final = row["spec"], row["final"]
        name = spec["id"]
        t = json.loads((output / row["trace"]).read_text())
        traces[name] = t
        check(name + ":execution", row["failure"], None)
        check(name + ":wire", t["wire_violations"], [])
        summaries = [x["payload"] for x in t["native_ipc"] if x["direction"] == "request"
                     and x["payload"]["kind"] == "summary"]
        check(name + ":summary_binding", [t["native_final"], summaries],
              [final, [] if final is None else [final]])
        clears = [e for e in t["effect_edges"] if e["effect"]["irq_before"]
                  and not e["effect"]["irq_after"]]
        rising = [e for e in t["irq_edges"] if e["level"] == 1]
        check(name + ":clear_count", len(rising), len(clears))
        check(name + ":unexplained_irq_assertions", [e for e in t["irq_edges"]
              if e["level"] == 0 and not e["initializing"]], [])
        for i, (actual, intended) in enumerate(zip(rising, clears)):
            check(name + f":ordered_clear_timing_{i}",
                  0 <= actual["cycle"] - intended["cycle"] <= 12, True)
        if spec.get("control") == "stale":
            check(name + ":rejected", [row["expected_rejection"], final], [True, None])
            pending = t["responses"][-1]
            check(name + ":no_launch", "launch_cycle" in pending, False)
            check(name + ":no_clear", [e for e in t["irq_edges"] if e["level"] == 1], [])
            check(name + ":same_data", pending["data_divergent"], False)
            continue
        check(name + ":complete", final is not None, True)
        if final is None:
            continue
        check(name + ":case_identity", [final["variant"], final["dump"], final["events"]],
              [spec["driver"], int(spec["dump"] == "dump"), int(spec["event"] == "event")])
        event = spec["event"] == "event"
        expected_delivery = int(event and not (spec["driver"] == "old" and
            spec["dump"] == "dump" and spec["selected"] == "read_clears_irq"))
        check(name + ":delivered", final["delivered"], expected_delivery)
        check(name + ":irq", final["irq_pending"],
              int(event and spec["selected"] == "nonclearing_mock"))
        check(name + ":locks", [final["lock_held"], final["lock_acquisitions"]],
              [[0, 0, 0], final["lock_releases"]])
        native_reads = [x["payload"] for x in t["native_ipc"] if
                        x["direction"] == "request" and x["payload"]["kind"] == "bus_read"]
        check(name + ":native_reads", len(native_reads), len(t["transfers"]))
        check(name + ":summary_reads", final["reads"], len(t["transfers"]))
        notifications = [x for x in t["native_ipc"] if x["direction"] == "request"
                         and x["payload"]["kind"] == "notification"]
        check(name + ":notification_count", len(notifications), final["delivered"])
        replies = [x["payload"] for x in t["native_ipc"] if x["direction"] == "reply"]
        requests = [x["payload"] for x in t["native_ipc"] if x["direction"] == "request"
                    and x["payload"]["kind"] == "bus_read_request"]
        check(name + ":request_binding", requests, [x["request"] for x in t["transfers"]])
        check(name + ":wire_replies", replies,
              [x["sampled_bytes"] + [x["irq_pending"]] for x in t["transfers"]])
        if t["transfers"]:
            check(name + ":summary_irq", final["irq_pending"], t["transfers"][-1]["irq_pending"])
        for i, (native, transfer) in enumerate(zip(native_reads, t["transfers"])):
            # Native transport must consume actual sampled bytes and resolved IRQ.
            value = transfer["sampled_bytes"][0] | (transfer["sampled_bytes"][1] << 8)
            check(name + f":native_wire_value_{i}", native["value"], value)
            check(name + f":native_wire_read_{i}",
                  [native["bytes"], native["irq_after"], native["register"], native["phase"]],
                  [transfer["sampled_bytes"], transfer["irq_pending"],
                   transfer["request"]["register"], transfer["request"]["phase"]])
        for i, edge in enumerate(t["effect_edges"]):
            effect = edge["effect"]
            if effect["irq_before"] and not effect["irq_after"]:
                clears = [e for e in t["irq_edges"] if e["level"] == 1 and
                          0 <= e["cycle"] - edge["cycle"] <= 12]
                check(name + f":irq_timing_{i}", len(clears), 1)
        dump_reads = [r["register"] for r in native_reads if r["phase"] == "dump"]
        expected_regs = ([] if spec["dump"] == "no_dump" else
                         [14, 16] if spec["driver"] == "old" else [14])
        check(name + ":dump_registers", dump_reads, expected_regs)
        dump_transfers = [x for x in t["transfers"] if x["request"]["phase"] == "dump"]
        check(name + ":after_dump_irq", final["after_dump_irq"],
              dump_transfers[-1]["irq_pending"] if dump_transfers else int(event))

    def semantics(t):
        return dict(final=t["native_final"], reads=[
            [x["request"]["phase"], x["request"]["register"], x["sampled_bytes"], x["irq_pending"]]
            for x in t["transfers"]], effects=[x["effect"] for x in t["effect_edges"]])

    for driver in ("old", "fixed"):
        for selected in ("read_clears_irq", "nonclearing_mock"):
            base = f"{driver}_{selected}_fixed_0"
            for delay in (0, 500):
                paired = f"{driver}_{selected}_paired_{delay}"
                if base in traces and paired in traces:
                    check(paired + ":capable_baseline", semantics(traces[paired]), semantics(traces[base]))
    def dump_outputs(t):
        return [x["payload"]["hex"] for x in t["native_ipc"] if x["direction"] == "request"
                and x["payload"]["kind"] == "dump_output"]
    for mode, delay in (("fixed", 0), ("paired", 0), ("paired", 500)):
        clear = traces.get(f"old_read_clears_irq_{mode}_{delay}")
        mock = traces.get(f"old_nonclearing_mock_{mode}_{delay}")
        if clear is not None and mock is not None:
            check(f"old_{mode}_{delay}:identical_dump_bytes", dump_outputs(clear), dump_outputs(mock))
            if clear["native_final"] is not None and mock["native_final"] is not None:
                check(f"old_{mode}_{delay}:different_irq_effects",
                      [clear["native_final"]["after_dump_irq"], mock["native_final"]["after_dump_irq"]], [0, 1])
    return checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source-dir", type=Path, default=ROOT / "build/auto-regression-sources")
    parser.add_argument("--license", type=Path, default=ROOT / "build/application-search-20261002/Linux-GPL-2.0.txt")
    parser.add_argument("--icarus-bin", type=Path,
                        help="Directory containing the vvp launcher (for the pinned Linux reviewer runtime)")
    args = parser.parse_args()
    output = args.output.resolve()
    if ROOT / "build" not in output.parents:
        parser.error("Use a fresh output inside this repository's build/")
    output.mkdir(parents=True, exist_ok=False)
    plan = workload()
    write(output / "plan.json", plan)
    inputs = {name: sha(ROOT / name) for name in INPUTS}
    write(output / "source_hashes.json", inputs)
    for name in INPUTS:
        path = output / "source" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((ROOT / name).read_bytes())
    sys.path.insert(0, str(ROOT))
    from experiments.mcp23017_debugfs_source import build_native
    from experiments.mcp23017_effect_firmware import firmware
    _, manifest = build_native(args.source_dir, args.license, output / "native")
    native_before = {str(p.relative_to(output)): sha(p) for p in (output / "native").rglob("*") if p.is_file()}
    makefile = output / "Makefile"
    makefile.write_text("\n".join([
        "SIM=icarus", "TOPLEVEL_LANG=verilog", "TOPLEVEL=tb",
        "COCOTB_TEST_MODULES=test_mcp23017_effect_integration",
        "VERILOG_SOURCES=" + " ".join(str(ROOT / p) for p in ("src/programmable_output.v", "src/project.v", "test/tb.v")),
        "COMPILE_ARGS += -g2012", "include $(shell cocotb-config --makefiles)/Makefile.sim", ""]))
    env = os.environ.copy()
    for key in ("COCOTB_TESTCASE", "TESTCASE", "COCOTB_TEST_FILTER", "COCOTB_TEST_MODULES", "MODULE", "TOPLEVEL", "SIM", "GATES", "VERILOG_SOURCES", "SIM_BUILD", "COCOTB_RESULTS_FILE"):
        env.pop(key, None)
    env.update(PATH=str(Path(sys.executable).parent)+os.pathsep+env.get("PATH", ""),
        PYTHONPATH=os.pathsep.join((str(ROOT), str(ROOT / "test"))),
        MCP_EFFECT_OUTPUT=str(output), COCOTB_RANDOM_SEED="20261002", PYTHONDONTWRITEBYTECODE="1")
    suite = ROOT / "build/tools/oss-cad-suite"
    icarus_bin = args.icarus_bin.resolve() if args.icarus_bin else suite / "libexec"
    if not (icarus_bin / "vvp").is_file():
        parser.error("Icarus launcher missing: " + str(icarus_bin / "vvp"))
    command = ["make", "-C", str(output), "-f", str(makefile), "sim", "PYTHON="+sys.executable,
        "CMD="+str(suite / "bin/iverilog"), "ICARUS_BIN_DIR="+str(icarus_bin)]
    record = dict(schema=plan["schema"], status="running", plan_sha256=sha(output / "plan.json"),
        input_sha256=inputs, native_manifest=manifest, firmware=dataclass_program(firmware()),
        command=command, limits=plan["limits"], comparative_advantage_established=False)
    write(output / "report.json", record)
    start = time.monotonic()
    with (output / "simulation.log").open("w") as log:
        process = subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            process.wait(timeout=600)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            record["error"] = "Simulation interrupted or exceeded600seconds"
    record["elapsed_seconds"] = round(time.monotonic()-start, 3)
    record["process_returncode"] = process.returncode
    rows = json.loads((output / "observations.json").read_text()) if (output / "observations.json").exists() else []
    checks = assess(output, rows)
    complete = [r["spec"] for r in rows] == plan["cases"]
    checks.append(dict(name="complete_frozen_workload", passed=complete))
    source_equal = inputs == {name: sha(ROOT / name) for name in INPUTS}
    checks.append(dict(name="source_unchanged_during_run", passed=source_equal))
    checks.append(dict(name="native_artifacts_unchanged", passed=all(sha(output/n)==h for n,h in native_before.items())))
    try:
        tests = list(ET.parse(output / "results.xml").iter("testcase"))
        xml_ok = len(tests) == 1 and tests[0].get("name") == "diagnostic_read_effect_public_pins" and not any(tests[0].find(tag) is not None for tag in ("failure", "error", "skipped"))
    except (OSError, ET.ParseError):
        xml_ok = False
    checks.append(dict(name="simulation_completed", passed=process.returncode == 0 and xml_ok))
    record.update(status="passed" if all(x["passed"] for x in checks) else "failed",
                  checks=checks, cases=rows)
    record["artifacts"] = {str(p.relative_to(output)):sha(p) for p in output.rglob("*")
        if p.is_file() and p.name != "report.json" and "sim_build" not in p.parts}
    write(output / "report.json", record)
    print(json.dumps(dict(status=record["status"], cases=len(rows), checks=len(checks),
                         report=str(output / "report.json"))), flush=True)
    return 0 if record["status"] == "passed" else 1


def dataclass_program(program):
    return dict(words=program.words, labels=program.labels, word_count=len(program.words))


if __name__ == "__main__":
    raise SystemExit(main())
