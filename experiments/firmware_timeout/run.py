#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare timeout certificates with fresh public-port core RTL observations."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.stalled_host.flex_program import firmware
from tools.firmware_timeout import analyze_timeout
from tools.protocol_program import spi_master_program


def save(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cases():
    """Raw encodings and clock expectations are independent of checker helpers."""
    rows = []

    def add(name, words, proven, terminal=None, fault=False, resume=-1,
            observation=600, drive=1, bound=None, note="", spi_tx=None,
            final_paused=None):
        rows.append(dict(name=name, words=words, expected_proven=proven,
                         terminal_cycle=terminal, terminal_fault=fault,
                         resume_cycle=resume, observation_cycles=observation,
                         active_directions=drive, expected_bound=bound, note=note,
                         spi_tx=spi_tx, expected_final_paused=final_paused))

    add("bounded-waitpin", [0xb001, 0xe001, 0x8004, 0], True, 258, True, bound=258)
    add("bounded-pause", [0xb001, 0xe001, 0xd000, 0], True, 258, True, bound=258)
    add("delayed-resume", [0xb001, 0xe001, 0xd000, 0], True, 101,
        resume=100, bound=258)
    add("resume-at-expiry", [0xb001, 0xe001, 0xd000, 0], True, 258, True,
        resume=258, bound=258)
    add("long-wait-truncated", [0xb001, 0xe001, 0x2fff, 0], True, 258, True, bound=258)
    add("armed-jump-loop", [0xb001, 0xe001, 0x3002], True, 258, True, bound=258)
    add("missing-limit-waitpin", [0xb001, 0x8004, 0], False)
    add("missing-limit-pause", [0xb001, 0xd000, 0], False)
    add("missing-limit-jump", [0xb001, 0x3001], False)
    add("zero-limit", [0xb001, 0xe000, 0x8004, 0], False)
    add("disabled-limit", [0xb001, 0xe001, 0xe000, 0x8004, 0], False)
    add("renewal-loop", [0xb001, 0xe001, 0x3001], False)
    add("branch-bypasses-limit", [0xb001, 0xc003, 0xe001, 0x8004, 0], False)
    add("finite-without-watchdog", [0xb001, 0x6003, 0x2002, 0x7002, 0], True,
        15, bound=15)
    add("reload-one-edge-before-expiry", [0xb001, 0xe001, 0x20fd, 0xe001, 0x8004],
        True, 513, True, bound=513)
    add("reload-at-expiry", [0xb001, 0xe001, 0x20fe, 0xe001, 0x8004],
        True, 258, True, bound=258)
    high = [0xb001, 0xe001, 0xc224] + [0] * 97 + [0x8004, 0]
    add("high-pc-pin-branch", high, True, 258, True, bound=258)
    spi = spi_master_program(0x55, profile="flex-v3")
    add("generated-spi-master", spi, True, 65539, True,
        observation=65542, drive=13, bound=65539, spi_tx=0x55,
        note="Unchanged 17-word shipped generator with default timing and watchdog; no host readback/RESUME.")
    no_limit = [0xe000 if word >> 12 == 0xe else word for word in spi]
    add("generated-spi-master-disabled-limit", no_limit, False,
        observation=65542, drive=13, spi_tx=0x55, final_paused=1,
        note="Only the generated LIMIT operand becomes zero; SPI completes, then PAUSE remains active past the original deadline.")
    shipped = firmware()["engines"]
    add("shipped-uart-continuous", shipped[0]["words"], False,
        note="Continuous UART is intentional; opt-in analysis must not certify termination.")
    ack = shipped[1]["words"]
    add("shipped-ack-before-request", ack, False, drive=0,
        note="The unchanged 50-word target may wait before its first hold; whole-START release is unproved.")
    checkpoint = ack.copy()
    checkpoint[0] = 0x300b  # Real START executes JMP 11, then original DIR/LIMIT/PAUSE.
    add("ack-hold-checkpoint-shim", checkpoint, True, 320003, True,
        observation=320006, drive=2, bound=320003,
        note="Modified 50-word program: word 0 is JMP 11. This certifies only the shim, not the original START path.")
    return rows


def check_trace(spec, path):
    with path.open() as handle:
        trace = [{k: int(v) for k, v in row.items()} for row in csv.DictReader(handle)]
    errors = []
    expected_cycles = list(range(spec["observation_cycles"] + 1))
    if [r["cycle"] for r in trace] != expected_cycles:
        return dict(passed=False, errors=["Missing or duplicate observed cycles"])
    terminal = next((r for r in trace if not r["running"]), None)
    observed_terminal = None if terminal is None else terminal["cycle"]
    if observed_terminal != spec["terminal_cycle"]:
        errors.append(f"Terminal cycle: expected {spec['terminal_cycle']}, got {observed_terminal}")
    if any(r["resume"] != int(r["cycle"] == spec["resume_cycle"]) for r in trace):
        errors.append("RESUME stimulus differs from declared cycle")
    if terminal is not None:
        if terminal["fault"] != int(spec["terminal_fault"]):
            errors.append("Wrong terminal fault state")
        if terminal["done"] != int(not spec["terminal_fault"]):
            errors.append("Wrong terminal done state")
        if any(r["running"] or r["directions"] or r["paused"] for r in trace[terminal["cycle"]:]):
            errors.append("Termination did not remain released and stopped")
    elif any(r["fault"] or r["done"] for r in trace):
        errors.append("Unexpected fault/done during bounded observation")
    # All these fixtures drive continuously after cycle 2 (the shim's DIR),
    # except the original target, which is deliberately waiting with no drive.
    active = trace[2:observed_terminal] if terminal else trace[2:]
    if not active or any(r["directions"] != spec["active_directions"] for r in active):
        errors.append("Active output direction differs from declared fixture")
    if spec["expected_final_paused"] is not None and trace[-1]["paused"] != spec["expected_final_paused"]:
        errors.append("Final paused state differs from declared fixture")
    spi_observation = None
    if spec["spi_tx"] is not None:
        bits = [current["pins"] & 1 for previous, current in zip(trace, trace[1:])
                if (previous["pins"] & 4) == 0 and (current["pins"] & 4) != 0
                and (current["pins"] & 8) == 0 and current["directions"] == 13]
        byte = 0
        for bit in bits:
            byte = (byte << 1) | bit
        spi_observation = dict(clock_edges=len(bits), transmitted_byte=byte)
        if len(bits) != 8 or byte != spec["spi_tx"]:
            errors.append("Public SPI pins did not send the expected eight-bit transaction")
    return dict(passed=not errors, errors=errors, observed_terminal_cycle=observed_terminal,
                observed_final=trace[-1], observed_cycles=len(trace),
                spi=spi_observation,
                scope="Public core ports; no SDF delays, pad model, board or silicon")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--iverilog", default="iverilog")
    parser.add_argument("--vvp", default="vvp")
    parser.add_argument("--runtime-id", default=None,
                        help="Optional externally verified container image ID")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    versions = {}
    for tool in (args.iverilog, args.vvp):
        version = subprocess.run([tool, "-V"], capture_output=True, text=True)
        versions[tool] = dict(returncode=version.returncode,
                              output=version.stdout + version.stderr)
    save(output / "runtime.json", dict(container_image=args.runtime_id, tools=versions))
    sources = ["src/flex_core.v", "tools/firmware_timeout.py", "tools/protocol_program.py",
               "tools/hardware_profile.py", "experiments/stalled_host/flex_program.py",
               "experiments/firmware_timeout/run.py", "experiments/firmware_timeout/testbench.v"]
    identities = {}
    for name in sources:
        source = ROOT / name
        target = output / "source" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        identities[name] = sha(source)
    declared = cases()
    save(output / "declaration.json", dict(schema="firmware-timeout-rtl-v1", clock_hz=20_000_000,
         source_sha256=identities, cases=declared,
         initial_state="Public synchronous reset, program load, START at PC 0, watchdog 0",
         host_contract="Only the specified RESUME is permitted; no PC/count/TX writes, reload, reset, STOP or clock interruption"))
    compiled = output / "sim.vvp"
    command = [args.iverilog, "-g2012", "-s", "firmware_timeout_tb", "-o", str(compiled),
               str(output / "source/src/flex_core.v"),
               str(output / "source/experiments/firmware_timeout/testbench.v")]
    result = subprocess.run(command, capture_output=True, text=True)
    (output / "compile.log").write_text(result.stdout + result.stderr)
    save(output / "compile.json", dict(command=command, returncode=result.returncode))
    if result.returncode:
        raise SystemExit("RTL compilation failed; logs retained")
    reports = []
    for spec in declared:
        folder = output / spec["name"]
        folder.mkdir()
        (folder / "program.hex").write_text("".join(f"{w:04x}\n" for w in spec["words"]))
        certificate = analyze_timeout(spec["words"])
        save(folder / "certificate.json", certificate)
        checker_errors = []
        if certificate["proven"] != spec["expected_proven"]:
            checker_errors.append("Certificate verdict differs from independent fixture expectation")
        if spec["expected_bound"] is not None and certificate["bound_cycles"] != spec["expected_bound"]:
            checker_errors.append(f"Expected bound {spec['expected_bound']}, got {certificate['bound_cycles']}")
        command = [args.vvp, str(compiled), "+PROGRAM=" + str(folder / "program.hex"),
                   "+TRACE=" + str(folder / "trace.csv"), "+WORDS=" + str(len(spec["words"])),
                   "+CYCLES=" + str(spec["observation_cycles"]), "+RESUME=" + str(spec["resume_cycle"])]
        result = subprocess.run(command, capture_output=True, text=True, timeout=120)
        (folder / "simulation.log").write_text(result.stdout + result.stderr)
        save(folder / "execution.json", dict(command=command, returncode=result.returncode))
        observed = check_trace(spec, folder / "trace.csv") if result.returncode == 0 else dict(
            passed=False, errors=["Simulation failed; see retained log"])
        terminal = observed.get("observed_terminal_cycle")
        if certificate["proven"] and (terminal is None or terminal > certificate["bound_cycles"]):
            checker_errors.append("RTL did not terminate within its certified worst-case bound")
        report = dict(name=spec["name"], passed=observed["passed"] and not checker_errors,
                      checker_errors=checker_errors, observation=observed,
                      trace_sha256=sha(folder / "trace.csv") if (folder / "trace.csv").exists() else None,
                      certificate_sha256=sha(folder / "certificate.json"))
        save(folder / "check.json", report)
        reports.append(report)
        unchanged = all(sha(ROOT / n) == h for n, h in identities.items())
        save(output / "result.json", dict(passed=len(reports) == len(declared)
             and all(r["passed"] for r in reports) and unchanged,
             completed=len(reports), declared_cases=len(declared), checks=reports,
             source_unchanged=unchanged))
        print(f"{spec['name']}: {'PASS' if report['passed'] else 'FAIL'}", flush=True)
    return 0 if all(r["passed"] for r in reports) and unchanged else 1


if __name__ == "__main__":
    raise SystemExit(main())
