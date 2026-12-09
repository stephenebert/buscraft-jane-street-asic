#!/usr/bin/env python3
"""Independent public-pin UART RTL replay; no instruction-model imports."""
from __future__ import annotations

import argparse
from collections import Counter
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "build/tools/oss-cad-suite/bin"
CONTRACT = ROOT / "experiments/uart_ft232r_contract.json"
PROGRAMS = ROOT / "experiments/uart_ft232r_programs.json"
KIND_IDS = {"valid": 0, "bad_stop": 1, "short_start": 2}
RATE_IDS = {"slow": 0, "nominal": 1, "fast": 2}
KEYS = ("image", "kind", "command", "rate", "phase", "offset")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def identity(row):
    return tuple(row[key] for key in KEYS)


def cases(contract, smoke=False, mutation=False):
    if mutation:
        m = contract["stimulus_mutation"]
        return [dict(image=m["image"], kind=m["kind"], command=m["command"], rate=m["rate"],
                     phase=m["phase_sixteenths"], offset=m["launch_offset_clocks"])]
    rows = []
    def add(images, kind, commands, rates, phases):
        for image in images:
            for command in commands:
                for rate in rates:
                    for phase in phases:
                        for offset in contract["launch_offsets_clocks"]:
                            rows.append(dict(image=image, kind=kind, command=command, rate=rate,
                                             phase=phase, offset=offset))
    phases = contract["phase_sixteenths"]
    add(contract["primary_images"], "valid", contract["control_bytes"] if smoke else contract["valid_bytes"],
        contract["rates"], phases)
    add(contract["bad_stop_images"], "bad_stop", contract["control_bytes"], contract["rates"], phases)
    add(contract["short_start_images"], "short_start", [0], ["nominal"], phases)
    m = contract["mutation_positive"]
    add([m["image"]], "valid", contract["control_bytes"], [m["rate"]], [m["phase_sixteenths"]])
    if len({identity(row) for row in rows}) != len(rows):
        raise ValueError("Duplicate declared case identities")
    if not smoke and len(rows) != contract["expected_rtl_cases"]:
        raise ValueError("Declared matrix count differs from contract")
    return rows


def round_ps(exact):
    return (2*exact.numerator+exact.denominator)//(2*exact.denominator)


def waveform(case, contract):
    period = contract["core_period_ps"]
    start = Fraction(case["offset"]*period) + Fraction(case["phase"]*period, 16)
    if case["kind"] == "short_start":
        exact = [[start, 14], [start+contract["short_start_low_clocks"]*period, 15]]
    else:
        bit = Fraction(*contract["rates"][case["rate"]]["bit_period_ps"])
        raw = [14] + [14 | ((case["command"] >> i) & 1) for i in range(8)]
        raw += [14 if case["kind"] == "bad_stop" else 15, 15]
        exact = [[start+i*bit, value] for i, value in enumerate(raw)]
    rounded = [[round_ps(t), raw] for t, raw in exact]
    transitions, previous = [[0, 15]], 15
    for t, raw in rounded:
        if raw != previous:
            transitions.append([t, raw])
            previous = raw
    # Event rounding must preserve the first observing core edge and exact ties.
    for (t, _), (r, _) in zip(exact, rounded):
        units = t/period
        exact_ceil = -(-units.numerator//units.denominator)
        if exact_ceil != (r+period-1)//period or (units.denominator == 1) != (r % period == 0):
            raise ValueError("Rounding changes capture order or coincidence: " + repr(case))
    exact_end = exact[-1][0] + contract["end_guard_clocks"]*period
    rounded_end = rounded[-1][0] + contract["end_guard_clocks"]*period
    end_units = exact_end/period
    if end_units.numerator//end_units.denominator != rounded_end//period:
        raise ValueError("Rounding changes last observation core edge")
    return rounded, transitions, rounded_end


def assess(raw, case, contract, words):
    for key in ("image", "command", "phase", "offset"):
        if raw[key] != case[key]:
            raise ValueError("Misidentified observation: " + key)
    if raw["kind_id"] != KIND_IDS[case["kind"]] or raw["rate_id"] != RATE_IDS[case["rate"]]:
        raise ValueError("Misidentified observation kind/rate")
    events, transitions, end = waveform(case, contract)
    waveform_ok = raw["events"] == events and raw["transitions"] == transitions
    if (raw["origin_ps"] != raw["start_ack_ps"]+contract["core_period_ps"]
            or raw["observation_end_ps"] != end or raw["capture_ps"] != end+1):
        raise ValueError("START origin or observation end is inconsistent")
    if raw["load_host_acks"] != 1+2*len(words):
        raise ValueError("Incomplete public program loading")
    status = raw["status"]
    if type(status) is not int or not 0 <= status <= 255:
        raise ValueError("Invalid public status")
    running = bool(status & 16)
    paused = bool(status & 32) and running
    done = bool(status & 32) and not running
    readback = None if raw["readback"] == -1 else raw["readback"]
    if (readback is None) != (running and not paused):
        raise ValueError("Readback availability disagrees with public status")
    if readback is not None and (type(readback) is not int or not 0 <= readback <= 255):
        raise ValueError("Invalid readback byte")
    if raw["frame_host_acks"] != (1 if readback is None else 3):
        raise ValueError("Unexpected per-frame host operations")
    if any(type(raw[k]) is not int or raw[k] not in (0, 1) for k in ("ownership", "released", "error")):
        raise ValueError("Nonbinary status observation")
    result = dict(readback=readback, paused=paused, fault=bool(status & 64), done=done,
                  running=running, released=bool(raw["released"]), ownership=bool(raw["ownership"]))
    violations = []
    if not waveform_ok:
        violations.append("waveform")
    if raw["error"] or status & 128:
        violations.append("error")
    if case["kind"] == "valid":
        if readback != case["command"]:
            violations.append("data")
        if not (paused and running and not result["fault"] and not done):
            violations.append("completion")
    elif not (result["fault"] and not paused and not running and not done):
        violations.append("framing")
    if not (result["released"] and result["ownership"]):
        violations.append("ownership")
    return {**case, "id": raw["id"], "result": result, "error": raw["error"],
            "waveform_ok": waveform_ok, "events": raw["events"], "transitions": raw["transitions"],
            "violations": violations, "observation_end_ps": end,
            "start_ack_ps": raw["start_ack_ps"], "origin_ps": raw["origin_ps"],
            "capture_ps": raw["capture_ps"], "frame_host_acks": raw["frame_host_acks"],
            "load_host_acks": raw["load_host_acks"]}


def run(command, log, timeout=600):
    command = [str(x) for x in command]
    started = time.monotonic()
    with log.open("w") as stream:
        proc = subprocess.Popen(command, cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT,
                                start_new_session=True)
        try:
            returncode = proc.wait(timeout=timeout)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
            stream.write("\nRunner interrupted or timed out; no compatibility conclusion.\n")
            raise
    if returncode:
        raise RuntimeError(f"Tool exit {returncode}; see {log}")
    return dict(command=command, exit_code=returncode, elapsed_seconds=time.monotonic()-started,
                log=log.name, log_sha256=digest(log))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--smoke", action="store_true", help="Restrict only primary valid bytes")
    parser.add_argument("--stimulus-mutation", action="store_true", help="One declared mistimed-input control")
    parser.add_argument("--iverilog", type=Path, default=TOOLS/"iverilog")
    parser.add_argument("--vvp", type=Path, default=TOOLS/"vvp")
    args = parser.parse_args()
    if args.smoke and args.stimulus_mutation:
        parser.error("Use smoke and stimulus mutation in separate output directories")
    out = args.output.resolve()
    if out.exists():
        parser.error("Output exists; choose a fresh directory")
    out.mkdir(parents=True)
    inputs = [Path(__file__).resolve(), CONTRACT, PROGRAMS, ROOT/"experiments/rtl/uart_ft232r_tb.v",
              ROOT/"src/project.v", ROOT/"src/programmable_output.v", ROOT/"docs/uart-ft232r-plan.md"]
    report = dict(schema="uart-ft232r-independent-rtl-v1", status="running", smoke=args.smoke,
                  stimulus_mutation=args.stimulus_mutation, commands=[], groups={}, case_count=0,
                  scope="Fixed ideal-digital isolated UART frames; no instruction model or internal DUT probes.")
    started = time.monotonic()
    code = 2
    def save():
        report["elapsed_seconds"] = time.monotonic()-started
        report["artifacts"] = {str(p.relative_to(out)): digest(p) for p in sorted(out.rglob("*"))
                               if p.is_file() and p.name != "report.json"}
        (out/"report.json").write_text(json.dumps(report, indent=2)+"\n")
    try:
        report["source_hashes"] = {str(p.relative_to(ROOT)): digest(p) for p in inputs}
        contract = json.loads(CONTRACT.read_text())
        programs = json.loads(PROGRAMS.read_text())
        if (contract["core_period_ps"] != 50000 or contract["short_start_low_clocks"] != 1
                or contract["protocol_pin"] != 0):
            raise ValueError("Bench constants disagree with frozen contract")
        matrix = cases(contract, args.smoke, args.stimulus_mutation)
        for index, case in enumerate(matrix):
            case["id"] = index
            waveform(case, contract)
        report["expected_cases"] = len(matrix)
        report["rounding_audit"] = dict(passed=True, cases=len(matrix),
            rule="Nearest picosecond, half upward, each boundary from exact rational start+index*period",
            checks=["first capturing core edge", "exact coincidence", "last core edge before observation end"])
        report["tool_versions"] = {}
        for name, executable in (("iverilog", args.iverilog), ("vvp", args.vvp)):
            log = out/(name+"-version.log")
            report["commands"].append(run([executable, "-V"], log, 30))
            report["tool_versions"][name] = dict(path=str(executable.resolve()), output=log.read_text())
        compiled = out/"simulation.vvp"
        report["commands"].append(run([args.iverilog, "-g2012", "-s", "uart_ft232r_tb", "-o", compiled,
            ROOT/"src/project.v", ROOT/"src/programmable_output.v", ROOT/"experiments/rtl/uart_ft232r_tb.v"], out/"compile.log", 60))
        seen = set()
        waveform_failures = repair_failures = mutation_positive_failures = 0
        baseline_short_start_failures = 0
        mutation_bad_stop_rejections = 0
        with (out/"observations.jsonl").open("w") as observations:
            for image in programs:
                image_cases = [c for c in matrix if c["image"] == image]
                if not image_cases:
                    continue
                words = programs[image]
                if not 1 <= len(words) <= 64 or any(type(w) is not int or not 0 <= w <= 65535 for w in words):
                    raise ValueError("Invalid program")
                hex_path = out/(image+".hex")
                hex_path.write_text("".join(f"{w:04x}\n" for w in words))
                case_path = out/(image+".cases")
                lines = []
                for c in image_cases:
                    numerator, denominator = contract["rates"][c["rate"]]["bit_period_ps"]
                    mutation = contract["stimulus_mutation"]
                    boundary = mutation["symbol_boundary"] if args.stimulus_mutation else -1
                    shift = mutation["shift_clocks"]*contract["core_period_ps"] if args.stimulus_mutation else 0
                    values = [c["id"], KIND_IDS[c["kind"]], c["command"], RATE_IDS[c["rate"]],
                              c["phase"], c["offset"], numerator, denominator,
                              contract["end_guard_clocks"], boundary, shift]
                    lines.append(" ".join(str(v) for v in values)+"\n")
                case_path.write_text("".join(lines))
                raw_path = out/(image+".raw.jsonl")
                report["commands"].append(run([args.vvp, compiled, "+hex="+str(hex_path),
                    "+cases="+str(case_path), "+raw="+str(raw_path), "+image="+image,
                    "+words="+str(len(words))], out/(image+".log")))
                raw_rows = [json.loads(line) for line in raw_path.read_text().splitlines()]
                if len(raw_rows) != len(image_cases):
                    raise ValueError("Missing or extra public observations")
                expected = {c["id"]: c for c in image_cases}
                for raw in raw_rows:
                    case = expected.get(raw["id"])
                    if case is None or raw["id"] in seen:
                        raise ValueError("Unknown/duplicate observation ID")
                    seen.add(raw["id"])
                    row = assess(raw, case, contract, words)
                    observations.write(json.dumps(row, separators=(",", ":"))+"\n")
                    report["case_count"] += 1
                    waveform_failures += not row["waveform_ok"]
                    repair_failures += image == "aligned7_repair" and bool(row["violations"])
                    baseline_short_start_failures += image == "integer7" and case["kind"] == "short_start" and bool(row["violations"])
                    mutation_positive_failures += image == "mutated_stop_check" and case["kind"] == "valid" and bool(row["violations"])
                    mutation_bad_stop_rejections += image == "mutated_stop_check" and case["kind"] == "bad_stop" and "framing" in row["violations"]
                    group = report["groups"].setdefault(image+"/"+case["kind"], dict(cases=0, passed=0, failures_by_requirement={}, examples=[]))
                    group["cases"] += 1
                    group["passed"] += not row["violations"]
                    for failure in row["violations"]:
                        group["failures_by_requirement"][failure] = group["failures_by_requirement"].get(failure, 0)+1
                    if row["violations"] and len(group["examples"]) < 8:
                        group["examples"].append({k: row[k] for k in (*KEYS, "result", "violations")})
                observations.flush()
                print(image, {k: {q: v[q] for q in ("cases", "passed", "failures_by_requirement")}
                              for k, v in report["groups"].items() if k.startswith(image+"/")}, flush=True)
                save()
        if seen != set(range(len(matrix))):
            raise ValueError("Incomplete matrix")
        report.update(waveform_failures=waveform_failures, repair_failures=repair_failures,
                      baseline_short_start_failures=baseline_short_start_failures,
                      mutation_positive_failures=mutation_positive_failures,
                      mutation_bad_stop_rejections=mutation_bad_stop_rejections)
        if waveform_failures:
            report["status"] = "waveform_error"
        elif repair_failures or baseline_short_start_failures or mutation_positive_failures or not mutation_bad_stop_rejections:
            report["status"] = "witness_or_control_failed"
        else:
            report["status"] = "complete"
            code = 0
        report["source_hashes_after"] = {str(p.relative_to(ROOT)): digest(p) for p in inputs}
        report["sources_unchanged"] = report["source_hashes_after"] == report["source_hashes"]
        if not report["sources_unchanged"]:
            raise ValueError("Source input changed during run")
    except BaseException as error:
        report.update(status="error", error={"type": type(error).__name__, "message": str(error)})
        code = 2
    finally:
        save()
    print(f"UART RTL: {report['status']}; {report['case_count']} observations; {out/'report.json'}", flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
