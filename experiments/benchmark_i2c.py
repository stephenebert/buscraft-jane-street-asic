"""Reproducible host benchmark. No RTL, acquisition, or USB speed claims.

Run: python3 experiments/benchmark_i2c.py --output experiments/i2c_results.json
"""

import argparse
from collections import deque
import gc
import hashlib
import json
import platform
from pathlib import Path
import statistics
import struct
import subprocess
import sys
import tempfile
import time
import tracemalloc

from i2c_agreement import analyze, fragmentation_trace, signature, validate, write_trace
from i2c_reference import reference


MAGIC = b"I2CTR01\0"
HEADER = struct.Struct("<8sIIQ")  # magic, tick_ns, record count, observed end tick
RECORD = struct.Struct("<QB")  # absolute uint64 tick, SCL bit 1 and SDA bit 0


def encode_capture(changes, end_tick, tick_ns=10):
    validate(changes, 1)
    if type(end_tick) is not int or end_tick < 0 or (changes and end_tick < changes[-1][0]):
        raise ValueError("invalid observed end tick")
    if type(tick_ns) is not int or tick_ns < 1:
        raise ValueError("invalid tick duration")
    return HEADER.pack(MAGIC, tick_ns, len(changes), end_tick) + b"".join(
        RECORD.pack(tick, scl * 2 + sda) for tick, (scl, sda) in changes
    )


def decode_capture(data, maximum):
    if len(data) < HEADER.size:
        raise ValueError("truncated header")
    magic, tick_ns, count, end_tick = HEADER.unpack_from(data)
    if magic != MAGIC or tick_ns == 0 or len(data) != HEADER.size + count * RECORD.size:
        raise ValueError("invalid capture header or length")
    changes = []
    for tick, pins in RECORD.iter_unpack(memoryview(data)[HEADER.size:]):
        if pins > 3:
            raise ValueError("invalid pin bits")
        changes.append((tick, (pins >> 1, pins & 1)))
    validate(changes, maximum)
    if changes and end_tick - changes[-1][0] < maximum:
        raise ValueError("capture lacks the observed stable tail needed to flush filters")
    return changes, end_tick, tick_ns


def execute(data, maximum, method, thresholds=None):
    changes, _, _ = decode_capture(data, maximum)
    if method == "masked":
        from i2c_masked import analyze_masked
        return analyze_masked(changes, maximum)
    return analyze(changes, maximum, method=method, thresholds=thresholds)


def measure(call, repeats, minimum_seconds):
    """Warm up, then batch every sample consistently with GC left enabled."""
    started = time.perf_counter()
    warm_result = call()
    warm_seconds = time.perf_counter() - started
    batch = max(1, min(64, int(minimum_seconds / max(warm_seconds, 1e-9)) + 1))
    samples = []
    for _ in range(repeats):
        gc.collect()
        started = time.perf_counter()
        for _ in range(batch):
            result = call()
        samples.append((time.perf_counter() - started) / batch)
    assert signature(result) == signature(warm_result)
    # Allocation tracing is a separate run; its overhead is never timed.
    gc.collect()
    tracemalloc.start()
    memory_result = call()
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert signature(memory_result) == signature(warm_result)
    return warm_result, {"median_seconds": statistics.median(samples),
                         "min_seconds": min(samples), "max_seconds": max(samples),
                         "samples_seconds": samples, "batch_repetitions": batch,
                         "peak_python_allocated_bytes": peak_bytes}


def window_peak(changes, window):
    pending, peak = deque(), 0
    for tick, _ in changes:
        while pending and pending[0] <= tick - window:
            pending.popleft()
        pending.append(tick)
        peak = max(peak, len(pending))
    return peak


def digest(result):
    return hashlib.sha256(json.dumps(signature(result), separators=(",", ":")).encode()).hexdigest()


def summarize(result):
    return {"peak_adjacent_regions": result["peak_groups"],
            "peak_distinct_states": result.get("peak_states"),
            "final_adjacent_regions": len(result["groups"]),
            "distinct_final_states": len({s for _, _, s in result["groups"]}),
            "decoder_state_visits": result["state_visits"],
            "event_receipts": len(result["events"]),
            "event_receipts_json_bytes": len(json.dumps(result["events"], separators=(",", ":")).encode()),
            "first_disagreement": result["first_split"],
            "complete_output_sha256": digest(result)}


def oracle_check(changes, maximum, result):
    for theta in range(1, maximum + 1):
        expected = reference(changes, theta)
        actual = [(t, k, v) for t, m, k, v in result["events"] if m & (1 << (theta - 1))]
        assert actual == expected["events"], (theta, actual, expected["events"])
        state = next(s for lo, hi, s in result["groups"] if lo <= theta <= hi)
        assert tuple(state) == expected["state"]


def split_context(changes, result):
    """Raw runs ending at the split, useful context rather than a causal proof."""
    split = result["first_split"]
    if split is None:
        return []
    previous, since = (1, 1), [None, None]
    for tick, pins in changes:
        ended = []
        for wire, level in enumerate(pins):
            if level != previous[wire]:
                if since[wire] is not None:
                    ended.append({"wire": "SCL" if wire == 0 else "SDA",
                                  "level": previous[wire], "start_tick": since[wire],
                                  "end_tick": tick, "width_ticks": tick - since[wire]})
                since[wire] = tick
        previous = pins
        if tick == split["normalized_tick"]:
            return ended
    return []


def compiled_result(data, maximum, repeats, minimum_seconds, executable, expected):
    with tempfile.TemporaryDirectory(prefix="i2c-benchmark-") as directory:
        path = Path(directory) / "trace.capture"
        path.write_bytes(data)
        completed = subprocess.run([str(executable), str(path), str(maximum), str(repeats), str(minimum_seconds)],
                                   check=True, capture_output=True, text=True)
    result = json.loads(completed.stdout)
    # Round-trip Python tuples so complete outputs can be compared to JSON.
    assert result["groups"] == json.loads(json.dumps(expected["groups"]))
    assert result["events"] == json.loads(json.dumps(expected["events"]))
    split = expected["first_split"]
    assert result["first_split_tick"] == (split["normalized_tick"] if split else None)
    assert result["first_split_regions"] == json.loads(json.dumps(split["regions"] if split else []))
    for key in ("peak_groups", "state_visits", "raw_batches"):
        assert result[key] == expected[key], (key, result[key], expected[key])
    return result


def benchmark_case(name, changes, end_tick, maximum, repeats, minimum_seconds, executable=None):
    data = encode_capture(changes, end_tick)
    decoded, observed_end, tick_ns = decode_capture(data, maximum)
    assert decoded == changes and observed_end == end_tick
    duration = end_tick * tick_ns / 1e9
    edge_rate = len(changes) / duration
    methods = {}
    results = {}
    choices = [("grouped", "grouped", None), ("masked", "masked", None), ("normalized_bank", "bank", None)]
    if maximum == 8:
        choices.append(("two_known_receivers", "bank", (5, 7)))
    for label, method, thresholds in choices:
        result, timing = measure(lambda: execute(data, maximum, method, thresholds), repeats, minimum_seconds)
        results[label] = result
        timing.update({"edge_batches_per_second": len(changes) / timing["median_seconds"],
                       "processing_to_capture_duration_ratio": timing["median_seconds"] / duration})
        methods[label] = {"receiver_thresholds": list(thresholds) if thresholds else [1, maximum],
                          "threshold_description": "explicit list" if thresholds else "inclusive range",
                          "timing": timing, "output": summarize(result)}
    assert signature(results["grouped"]) == signature(results["normalized_bank"])
    assert signature(results["masked"]) == signature(results["normalized_bank"])
    oracle_check(changes, maximum, results["grouped"])
    if executable:
        compiled = compiled_result(data, maximum, repeats, minimum_seconds, executable, results["normalized_bank"])
        timing = compiled["timing"]
        timing.update({"edge_batches_per_second": len(changes) / timing["median_seconds"],
                       "processing_to_capture_duration_ratio": timing["median_seconds"] / duration,
                       "peak_python_allocated_bytes": None})
        methods["compiled_bank"] = {"receiver_thresholds": [1, maximum], "threshold_description": "inclusive range",
                                     "timing": timing, "output": summarize(results["normalized_bank"]),
                                     "complete_output_matches_python": True}
    if "two_known_receivers" in results:
        for theta in (5, 7):
            assert [(t, k, v) for t, m, k, v in results["two_known_receivers"]["events"]
                    if m & (1 << (theta - 1))] == reference(changes, theta)["events"]
    one_us_ticks = max(1, 1000 // tick_ns)
    lookahead = window_peak(changes, maximum)
    return {"case": name, "threshold_count": maximum, "raw_edge_batches": len(changes),
            "assumed_tick_ns": tick_ns, "observed_duration_seconds": duration,
            "capture_sha256": hashlib.sha256(data).hexdigest(), "encoded_capture_bytes": len(data),
            "average_edge_batches_per_second": edge_rate,
            "peak_edge_batches_in_1us_window": window_peak(changes, one_us_ticks),
            "required_transport_bytes_per_second_for_this_encoding": len(data) / duration,
            "lookahead_ticks": maximum, "lookahead_edge_record_peak": lookahead,
            "lookahead_edge_record_bytes_only": lookahead * RECORD.size,
            "eight_region_capacity_result": {
                k: v for k, v in analyze(changes, maximum, capacity=8).items()
                if k in ("status", "capacity", "overflow_tick", "peak_groups")
            },
            "grouped_speedup_over_bank": methods["normalized_bank"]["timing"]["median_seconds"] /
                                           methods["grouped"]["timing"]["median_seconds"],
            "methods": methods}


def causal_report(output_dir):
    from i2c_bus import simulate
    cases = []
    for name, width in (("clean", None), ("false_clock", 6)):
        fixture = simulate(glitch_width=width)
        changes = [(t, tuple(p)) for t, p in fixture["raw_changes"]]
        # End time is a measured simulator horizon, not inferred from EOF.
        data = encode_capture(changes, fixture["elapsed_ticks"])
        result = execute(data, 8, "grouped")
        oracle_check(changes, 8, result)
        target_threshold = fixture["target_threshold"]
        actual_target_bytes = [(entry["tick"] - target_threshold, entry["value"])
                               for entry in fixture["target"]["received"]]
        predicted_target_bytes = [(t, value) for t, members, kind, value in result["events"]
                                  if kind == "byte" and members & (1 << (target_threshold - 1))]
        assert predicted_target_bytes == actual_target_bytes
        path = output_dir / ("i2c_" + name + ".capture")
        path.write_bytes(data)
        fixtures_path = output_dir / ("i2c_" + name + ".json")
        fixtures_path.write_text(json.dumps(fixture, indent=2) + "\n")
        cases.append({"case": name, "fixture": fixtures_path.name, "capture": path.name,
                      "capture_sha256": hashlib.sha256(data).hexdigest(),
                      "injection": fixture["injection"], "final_bus": fixture["final_bus"],
                      "endpoint_assertions": fixture["assertions"],
                      "target_actual_bytes": [v for _, v in actual_target_bytes],
                      "actual_target_events_match_passive_prediction": True,
                      "raw_runs_ending_at_first_disagreement": split_context(changes, result),
                      "analysis": summarize(result),
                      "bytes_by_threshold": {
                          str(theta): [v for _, m, k, v in result["events"]
                                       if k == "byte" and m & (1 << (theta - 1))]
                          for theta in range(1, 9)
                      }})
    return cases


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="experiments/i2c_results.json")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--frames", type=int, default=8)
    parser.add_argument("--minimum-seconds", type=float, default=0.05)
    parser.add_argument("--skip-cpp", action="store_true", help="Explicitly omit compiled baseline if no C++17 compiler is available.")
    args = parser.parse_args()
    if args.repeats < 3 or args.frames < 1 or args.minimum_seconds <= 0:
        parser.error("use at least three repetitions, positive frames and sample duration")
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    executable, compiler = None, None
    if not args.skip_cpp:
        root = Path(__file__).resolve().parent.parent
        executable = root / "build" / "i2c_bank"
        executable.parent.mkdir(exist_ok=True)
        command = ["c++", "-std=c++17", "-O3", "-Wall", "-Wextra", "-pedantic",
                   str(root / "experiments" / "i2c_bank.cpp"), "-o", str(executable)]
        subprocess.run(command, check=True)
        compiler = {"version": subprocess.check_output(["c++", "--version"], text=True).splitlines()[0],
                    "flags": "-std=c++17 -O3 -Wall -Wextra -pedantic",
                    "source_sha256": hashlib.sha256((root / "experiments" / "i2c_bank.cpp").read_bytes()).hexdigest()}
    report = {
        "scope": "Sampled digital simulation and Python host processing only; no physical, RTL, or transport measurements.",
        "environment": {"python": sys.version.split()[0], "implementation": platform.python_implementation(),
                        "os": platform.system(), "os_release": platform.release(), "machine": platform.machine()},
        "compiled_baseline": compiler,
        "parameters": vars(args),
        "methodology": {
            "measured_path": "Deserialize captured bytes, validate tail, classify dwell, decode and retain equal event receipts and first disagreement.",
            "not_timed": "Waveform generation, binary encoding, independent oracle checks, hashing, JSON reporting, and physical acquisition/transport.",
            "baseline": "Flat explicit banks in Python and C++ receive the same normalization and dwell classification; neither performs interval splitting. C++ implements the decoder independently.",
            "masked": "State-keyed membership bitmasks also share nonadjacent threshold regions; same full outputs as intervals and bank.",
            "two_receiver_baseline": "Additional smaller task for two known thresholds (5,7), not an equivalent-output substitute for an unknown family.",
            "gc": "Enabled during all timings, collected before each sample; tracemalloc only in separate memory run.",
            "capture_format": "24-byte header plus 9 bytes per changed pin batch; absolute uint64 tick and packed SCL/SDA. This is a specified encoding, not a lower bound.",
            "tail": "Header records observed capture end. Final levels must be observed unchanged for at least maximum ticks.",
            "tick_ns": "10 ns is a simulation unit, not an attainable ASIC resolution or analog timing guarantee.",
            "threshold_range": "1..8 is the narrow experiment; 1..64 is a scaling stress study, not 64 validated real-device settings.",
            "lookahead": "Calculated recent-edge occupancy only; excludes classifier state, groups, receipts and queues. Implementation materializes full capture.",
            "unmeasured": ["Capture acquisition and USB transport", "Device receiver/filter accuracy", "Compiled grouped or SIMD/bit-parallel decoders", "Mapped RTL area, power and timing", "C++ peak allocated memory"],
        }, "causal_cases": causal_report(output.parent), "benchmarks": []}
    from i2c_bus import simulate
    report["causal_pulse_width_sweep"] = []
    for width in range(1, 11):
        fixture = simulate(width)
        report["causal_pulse_width_sweep"].append({"width_ticks": width,
            "target_data": fixture["target"]["received"][-1]["value"],
            "bus_released": fixture["assertions"]["bus_released"],
            "target_holds_sda": fixture["assertions"]["target_holds_sda"]})
    for maximum in (8, 64):
        datasets = [
            ("clean_writes", write_trace(maximum, args.frames)),
            ("extra_clock_pulses", write_trace(maximum, args.frames, glitch=True)),
            ("increasing_pulse_widths", fragmentation_trace(maximum, args.frames)),
            ("seeded_dense_pulses", fragmentation_trace(maximum, args.frames, random_widths=True)),
        ]
        for name, (changes, end_tick) in datasets:
            case = benchmark_case(name, changes, end_tick, maximum, args.repeats, args.minimum_seconds, executable)
            report["benchmarks"].append(case)
            print("%s N=%d: grouped %.1f kbatch/s, bank %.1f kbatch/s, ratio %.2fx, peak %d" % (
                name, maximum, case["methods"]["grouped"]["timing"]["edge_batches_per_second"] / 1000,
                case["methods"]["normalized_bank"]["timing"]["edge_batches_per_second"] / 1000,
                case["grouped_speedup_over_bank"], case["methods"]["grouped"]["output"]["peak_adjacent_regions"]), flush=True)
    if executable:
        report["decision_check"] = {
            "rule": "Withdraw host decoder throughput as the reason for dedicated monitor RTL if compiled 64-receiver processing is faster than each modeled capture duration.",
            "compiled_bank_faster_than_capture_all_64_receiver_workloads": all(
                c["methods"]["compiled_bank"]["timing"]["processing_to_capture_duration_ratio"] < 1
                for c in report["benchmarks"] if c["threshold_count"] == 64),
            "scope": "A CPU-stage result on these synthetic traces only. It cannot prove acquisition/USB streaming, device fidelity, silicon advantage, or novelty.",
        }
    output.write_text(json.dumps(report, indent=2) + "\n")
    print("Report written to", output)


if __name__ == "__main__":
    main()
