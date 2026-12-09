#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Independent observer for the frozen robust-trigger qualification.

This file imports neither the traffic generator nor either recipe compiler.
It reconstructs complete I2C frames from resolved public-wire transitions;
case labels alone never establish that the intended traffic was exercised.
The digital fixture is not a model of analog rise times or manufactured I/O.
"""

import argparse
import csv
import hashlib
import itertools
import json
from pathlib import Path


PLAN_SHA256 = "9de9c1c701de2488504257006c74116369d40b550a8807a20c34e71c1d98d01b"
PRODUCTION = {
    "src/project.v": "d761b29cf37bff2ba279a21dd6c356adc9a19d249278ea2dc0afb794e704904c",
    "src/programmable_output.v": "c8301dd599873c0a52191b9777cffdf721e52d1c5760f30e5cb931a39f891f7a",
}
TEMPO = {
    "tt_um_protocol_emulator.v": "9fe37c88a66fe2d29199c7369414f09d7de2386c08071b1d5f0356340ff7ffbc",
    "tempo_core.v": "bebf84addbd0ed6131f4051b37f2668e27a4d363a180b98699dd395591578447",
    "tempo_fifo.v": "bdc3ef57493d891d0cef0525be956996d7d98d51688739dfdba6d85bf77cc183",
}
SPEC_FIELDS = ("prefix", "recipe", "half_period_ps", "phase_ps", "target_present")
ROW_FIELDS = ("t_ps", "sda", "scl", "event", "irq_n", "stimulus_drive", "output_mask",
              "output_value", "ui_in", "uio_in", "uo_out", "uio_out", "uio_oe",
              "rst_n", "ena", "host")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def decode(rows):
    """Return START-delimited byte frames, ACK bits and exact data edges.

    A START/STOP setup rise can leave one incomplete pulse after a complete
    byte's ACK fall. Only that final, unclosed framing pulse is removed.
    Every transmitted data/ACK pulse must have both edges.
    """
    frames, active = [], None
    for a, b in zip(rows, rows[1:]):
        t = b["t_ps"]
        start = a["scl"] == b["scl"] == 1 and a["sda"] == 1 and b["sda"] == 0
        stop = a["scl"] == b["scl"] == 1 and a["sda"] == 0 and b["sda"] == 1
        if start or stop:
            if active is not None:
                pulses = active["pulses"]
                if len(pulses) % 9 == 1:
                    trailer = pulses.pop()
                    require("fall_ps" not in trailer, "partial data byte before framing edge")
                    require(trailer["sda"] == int(start), "wrong START/STOP setup level")
                require(pulses and len(pulses) % 9 == 0, "frame is not whole bytes plus ACKs")
                require(all("fall_ps" in p for p in pulses), "unclosed data/ACK clock")
                values, acks = [], []
                for i in range(0, len(pulses), 9):
                    value = 0
                    for pulse in pulses[i:i + 8]:
                        value = (value << 1) | pulse["sda"]
                    values.append(value)
                    acks.append(pulses[i + 8]["sda"])
                active.update(end_ps=t, terminated_by="restart" if start else "stop",
                              bytes=values, acks=acks)
                frames.append(active)
            else:
                require(start, "STOP without an active frame")
            active = dict(begin_ps=t, pulses=[]) if start else None
        elif a["scl"] == 0 and b["scl"] == 1:
            require(active is not None, "SCL data rise outside a transfer")
            active["pulses"].append(dict(rise_ps=t, sda=b["sda"]))
        elif a["scl"] == 1 and b["scl"] == 0:
            require(active is not None, "SCL data fall outside a transfer")
            if active["pulses"]:
                require("fall_ps" not in active["pulses"][-1], "duplicate SCL fall")
                active["pulses"][-1]["fall_ps"] = t
        require(not (a["scl"] == 0 and b["scl"] == 1 and a["sda"] != b["sda"]),
                "SDA changed on its sampling SCL rise")
    require(active is None, "unfinished I2C frame")
    return frames


def frame_signature(frame):
    return dict(bytes=frame["bytes"], acks=frame["acks"],
                terminated_by=frame["terminated_by"])


def expected_frames(recipe, prefix, present):
    """Expected framing independently expressed from the frozen plan.

    The generator's declared data fixture is checked by the caller. Here
    register addresses, ACKs, direction and frame boundaries are mandatory.
    A ``None`` byte is read payload, not an address/pointer wildcard.
    """
    address, pointer = recipe["address"], recipe["pointer"]

    def frame(values, acks, end):
        return dict(bytes=values, acks=acks, terminated_by=end)

    def transfer(write_address, register, read_address=None):
        if read_address is None:
            read_address = write_address
        return [frame([write_address << 1, register], [0, 0], "restart"),
                frame([(read_address << 1) | 1, None, None], [0, 0, 1], "stop")]

    if prefix == "none":
        result = []
    elif prefix == "other_address":
        result = transfer(address ^ 2, pointer)
    elif prefix == "other_register":
        result = transfer(address, pointer ^ 1)
    elif prefix == "address_nack":
        result = [frame([address << 1], [1], "stop")]
    elif prefix == "pointer_nack":
        result = [frame([address << 1, pointer], [0, 1], "stop")]
    elif prefix == "partial_stop":
        result = [frame([address << 1], [0], "stop")]
    elif prefix == "restart_other_address":
        result = transfer(address, pointer, address ^ 2)
    else:
        raise ValueError("unknown prefix")
    if present:
        result += transfer(address, pointer)
    return result


def check_frame_identity(frames, recipe, prefix, present):
    expected = expected_frames(recipe, prefix, present)
    require(len(frames) == len(expected), "wrong number of observed frames")
    for observed, wanted in zip(frames, expected):
        require(len(observed["bytes"]) == len(wanted["bytes"]), "wrong byte count")
        require(all(w is None or o == w for o, w in zip(observed["bytes"], wanted["bytes"])),
                "address or pointer does not match declared case")
        require(observed["acks"] == wanted["acks"], "ACK/NACK identity changed")
        require(observed["terminated_by"] == wanted["terminated_by"],
                "STOP/repeated START identity changed")
    for index, observed in enumerate(frames):
        if len(observed["bytes"]) == 3:
            target = present and index == len(frames) - 1
            payload = [0, 0] if target else [recipe["address"] << 1, recipe["pointer"]]
            require(observed["bytes"][1:] == payload, "declared read payload changed")
    return expected


def audit_case(case, implementation, recipe):
    spec, rows = case["spec"], case["rows"]
    require(rows and rows[0]["t_ps"] == 0, "trace does not start at arming")
    require(all(type(r["t_ps"]) is int for r in rows), "noninteger timestamp")
    require(all(a["t_ps"] < b["t_ps"] for a, b in zip(rows, rows[1:])),
            "timestamps are not strictly increasing")
    require(rows[0]["sda"] == rows[0]["scl"] == rows[0]["irq_n"] == 1 and
            rows[0]["event"] == 0, "wrong initial bus or event state")
    host = rows[0]["host"], rows[0]["ui_in"]
    for r in rows:
        for field in ("sda", "scl", "event", "irq_n", "rst_n", "ena"):
            require(type(r[field]) is int and r[field] in (0, 1), "nonbinary public line")
        for field in ("ui_in", "uio_in", "uo_out", "uio_out", "uio_oe"):
            require(type(r[field]) is int and 0 <= r[field] <= 255, "invalid public port")
        require(r["rst_n"] == r["ena"] == 1, "reset/enable changed after arming")
        require((r["host"], r["ui_in"]) == host, "host mutation after arming")
        require(r["output_mask"] == 4, "missing event ownership or SDA/SCL/IRQ drive")
        require(type(r["output_value"]) is int and 0 <= r["output_value"] <= 15,
                "invalid normalized output")
        require(r["stimulus_drive"] in (8, 9, 10, 11), "invalid external driver value")
        require(r["sda"] == r["stimulus_drive"] & 1 and
                r["scl"] == (r["stimulus_drive"] >> 1) & 1,
                "bus timing/level changed by device")
        require(r["event"] == (r["output_value"] >> 2) & 1,
                "event did not come from enabled public output")
        require(r["irq_n"] == 1, "qualification IRQ is not inactive")
        resolved = r["sda"] | r["scl"] << 1 | r["event"] << 2 | r["irq_n"] << 3
        if implementation == "ours":
            require(r["uio_in"] == (resolved << 4) | r["host"], "input port binding changed")
            require(r["uio_oe"] == 0x48 and r["output_mask"] == r["uio_oe"] >> 4,
                    "raw ownership differs from normalized pins")
            require(r["output_value"] == r["uio_out"] >> 4,
                    "raw output differs from normalized pins")
            require(r["uo_out"] & 0xF0 == 0x10, "early halt, fault, pause or loader error")
        else:
            require(r["uio_in"] == resolved and r["host"] == r["ui_in"],
                    "Tempo input/host port binding changed")
            require(r["uio_oe"] == r["output_mask"] == 4,
                    "Tempo drove an undeclared public pin")
            require(r["uio_out"] & 15 == r["output_value"], "Tempo output binding changed")
            require(r["uo_out"] & 128 == 0, "Tempo public combined fault flag asserted")
    frames = decode(rows)
    check_frame_identity(frames, recipe, spec["prefix"], spec["target_present"])
    half, phase = spec["half_period_ps"], spec["phase_ps"]
    if frames:
        first = 20_000_000 + phase + (4 * half if spec["prefix"] == "none" else 0) + 1
        require(frames[0]["begin_ps"] == first, "initial bus phase/delay changed")
        for i, frame in enumerate(frames):
            require(frame["pulses"][0]["rise_ps"] - frame["begin_ps"] == 2 * half,
                    "START setup/hold cadence changed")
            for j, pulse in enumerate(frame["pulses"]):
                require(pulse["fall_ps"] - pulse["rise_ps"] == half, "SCL HIGH cadence changed")
                if j:
                    require(pulse["rise_ps"] - frame["pulses"][j - 1]["fall_ps"] == half,
                            "SCL LOW cadence changed")
            require(frame["end_ps"] - frame["pulses"][-1]["fall_ps"] == 2 * half,
                    "framing setup cadence changed")
            if i:
                previous = frames[i - 1]
                gap = frame["begin_ps"] - previous["end_ps"]
                require(gap == (0 if previous["terminated_by"] == "restart" else 5 * half),
                        "inter-frame idle gap changed")
        require(rows[-1]["t_ps"] - frames[-1]["end_ps"] == 11 * half + 1,
                "final observation hold changed")
    else:
        require(rows[-1]["t_ps"] == 20_000_000 + phase + 10 * half + 2,
                "idle negative control duration changed")
    require(rows[-1]["sda"] == rows[-1]["scl"] == 1, "bus did not finish idle")
    rises = [b["t_ps"] for a, b in zip(rows, rows[1:]) if a["event"] == 0 and b["event"] == 1]
    require(not any(a["event"] == 1 and b["event"] == 0 for a, b in zip(rows, rows[1:])),
            "event did not stay asserted")
    present = spec["target_present"]
    require(len(rises) == int(present), "wrong event count")
    require(rows[-1]["event"] == int(present), "wrong final event level")
    latency, window = None, None
    if present:
        pulses = frames[-1]["pulses"]
        index = 9 + recipe["data_byte"] * 9 + recipe["fall_in_byte"] - 1
        lower, upper = pulses[index]["fall_ps"], pulses[index + 1]["rise_ps"]
        require(lower < rises[0] < upper, "event is outside selected target data-edge window")
        latency, window = rises[0] - lower, [lower, upper]
    return dict(id=case["id"], status="passed", frames=len(frames),
                observed_frames=[frame_signature(f) for f in frames],
                event_count=len(rises), event_ps=rises[0] if rises else None,
                latency_ps=latency, event_window_ps=window, public_rows=len(rows))


def audit_provenance(directory, implementation):
    require(sha(directory / "plan.json") == PLAN_SHA256, "frozen plan changed")
    manifest = json.loads((directory / "source-manifest.json").read_text())
    require(isinstance(manifest, dict) and manifest, "empty source manifest")
    for name, expected in manifest.items():
        path = Path(name)
        require(not path.is_absolute() and ".." not in path.parts, "unsafe source path")
        require(sha(directory / "source" / path) == expected, "source snapshot hash mismatch: " + name)
    require(manifest.get("experiments/robust_trigger/plan.json") == PLAN_SHA256,
            "source snapshot did not bind frozen plan")
    required = PRODUCTION if implementation == "ours" else {"vendor/src/" + n: h for n, h in TEMPO.items()}
    for name, expected in required.items():
        require(manifest.get(name) == expected, "production RTL changed: " + name)
    execution = json.loads((directory / "execution.json").read_text())
    require(execution["status"] == "simulation_complete" and execution["source_unchanged"] is True,
            "simulation incomplete or source mutation reported")
    require(execution["implementation"] == implementation and execution["cases"] == 112,
            "execution identity/count mismatch")
    require(execution["network"] == "none", "simulation was not declared offline")
    if (directory / "runtime.json").exists():
        runtime = json.loads((directory / "runtime.json").read_text())
        require(runtime["Os"] == "linux" and runtime["Architecture"] == "arm64",
                "unexpected local runtime platform")
        require(execution["image"] == runtime["Id"] and runtime["Id"].startswith("sha256:"),
                "execution runtime was not bound by immutable image ID")
    expected_commands = [
        ["/opt/oss-cad-suite/bin/iverilog", "-g2012", "-s", "bench", "-o",
         "/work/simulation.vvp", "/work/bench.v"] + ["/work/source/" + n for n in required],
        ["/opt/oss-cad-suite/bin/vvp", "/work/simulation.vvp"],
    ]
    require(execution["commands"] == expected_commands, "unexpected compiled simulator inputs")
    require("MATRIX_COMPLETE" in (directory / "simulation.log").read_text(), "matrix completion missing")
    firmware = json.loads((directory / "firmware.json").read_text())
    require(set(firmware) == {"mcp", "changed"}, "wrong recipe image set")
    for rid, program in firmware.items():
        bare = {k: v for k, v in program.items() if k != "program_sha256"}
        encoded = hashlib.sha256(json.dumps(bare, sort_keys=True).encode()).hexdigest()
        require(program["program_sha256"] == encoded, "firmware digest mismatch")
        bits = 16 if implementation == "ours" else 24
        require(program["bits_per_word"] == bits, "wrong instruction width")
        require(1 <= len(program["engines"]) <= (1 if implementation == "ours" else 2),
                "too many engines")
        for i, engine in enumerate(program["engines"]):
            words = engine["words"]
            require(1 <= len(words) <= 64 and all(type(w) is int and 0 <= w < 2**bits for w in words),
                    "firmware exceeds declared program budget")
            loaded = [int(line, 16) for line in (directory / "programs" / f"{rid}-{i}.hex").read_text().splitlines()]
            require(loaded == words, "actual loader hex differs from firmware record")
    return firmware, manifest


def audit(directory):
    directory = Path(directory)
    observations = json.loads((directory / "observations.json").read_text())
    implementation = observations["implementation"]
    require(implementation in ("ours", "tempo"), "unknown implementation")
    firmware, manifest = audit_provenance(directory, implementation)
    plan = json.loads((directory / "plan.json").read_text())
    recipes = {r["id"]: r for r in plan["recipes"]}
    expected = set(itertools.product(plan["prefixes"], recipes, plan["controller_half_period_ps"],
                                     plan["source_phase_ps"], plan["target_present"]))
    cases = observations["cases"]
    keys = [tuple(c["spec"][field] for field in SPEC_FIELDS) for c in cases]
    require(len(cases) == plan["qualification_case_count"] == 112 and len(set(keys)) == 112 and
            set(keys) == expected, "missing, duplicate or undeclared qualification cases")
    require(len({c["id"] for c in cases}) == 112, "duplicate case identifiers")
    results = []
    raw_hashes = {}
    for case in cases:
        try:
            rid = case["spec"]["recipe"]
            require(Path(case["id"]).name == case["id"], "unsafe case identifier")
            raw_path = directory / "raw" / (case["id"] + ".csv")
            with raw_path.open() as source:
                raw = []
                for values in csv.reader(source):
                    require(len(values) == len(ROW_FIELDS), "raw CSV column count changed")
                    raw.append(dict(zip(ROW_FIELDS, map(int, values))))
            require(raw == case["rows"], "observations differ from simulator CSV")
            raw_hashes[case["id"]] = sha(raw_path)
            require(type(case["spec"]["target_present"]) is bool, "target-present flag is not Boolean")
            require(case["program_sha256"] == firmware[rid]["program_sha256"],
                    "case used a different program image")
            results.append(audit_case(case, implementation, recipes[rid]))
        except (ValueError, KeyError, IndexError, TypeError) as error:
            results.append(dict(id=case.get("id"), status="failed", error=str(error)))
    passed = sum(r["status"] == "passed" for r in results)
    latencies = [r["latency_ps"] for r in results if r["status"] == "passed" and r["latency_ps"] is not None]
    return dict(schema="robust-trigger-independent-audit-v1", status="passed" if passed == 112 else "failed",
                implementation=implementation, passed_cases=passed, failed_cases=112 - passed,
                observations_sha256=sha(directory / "observations.json"), plan_sha256=PLAN_SHA256,
                auditor_sha256=sha(__file__), firmware_sha256=sha(directory / "firmware.json"),
                source_manifest_sha256=sha(directory / "source-manifest.json"),
                bench_sha256=sha(directory / "bench.v"),
                execution_sha256=sha(directory / "execution.json"),
                compile_log_sha256=sha(directory / "compile.log"),
                simulation_log_sha256=sha(directory / "simulation.log"),
                runtime_sha256=sha(directory / "runtime.json") if (directory / "runtime.json").exists() else None,
                raw_csv_sha256=raw_hashes,
                latency_ps_range=[min(latencies), max(latencies)] if latencies else None,
                program_bits={rid: sum(len(e["words"]) for e in p["engines"]) * p["bits_per_word"]
                              for rid, p in firmware.items()},
                source_snapshot_count=len(manifest), cases=results,
                limitations=["Qualification uses deterministic digital external bus levels, not a coupled native driver.",
                             "No analog, SDF, fabricated-silicon, usability or overall superiority conclusion.",
                             "Only the frozen single-prefix matrix and two recipes are assessed."])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = audit(args.directory)
    destination = args.output or args.directory / "audit.json"
    require(not destination.exists(), "refusing to replace an existing audit")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: report[k] for k in ("status", "implementation", "passed_cases", "failed_cases")}))
    raise SystemExit(0 if report["status"] == "passed" else 1)


if __name__ == "__main__":
    main()
