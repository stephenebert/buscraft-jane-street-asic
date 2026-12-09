"""Replay independent byte-population reference traces against three RTL kernels.

Every receiver context is checked on every valid tick. Frontier overflow and
interner exhaustion are checked against the unbounded reference, then required
to release outputs, remain sticky, and clear when disabled. This validates a
digital sample-delay model, not analog pad timing or metastability.
"""

import argparse
import hashlib
import json
from pathlib import Path
import random
import subprocess

from byte_population_reference import fixtures, simulate


ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "experiments/rtl"
BUILD = ROOT / "build/byte-population/check"
KERNELS = ("byte_indexed", "byte_interned", "byte_frontier")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(command):
    result = subprocess.run([str(x) for x in command], cwd=ROOT, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.returncode:
        raise RuntimeError("%r\n%s" % (command, result.stdout))
    return result.stdout.strip()


def first_fault(records, kernel, r=4, p=8):
    for tick, row in enumerate(records):
        if row["fault_time"]:
            return tick, 2
        if kernel == "byte_frontier" and row["sample_changed"] and row["regions"] > r:
            return tick, 1
        if kernel == "byte_interned" and len(set(row["contexts"])) > p:
            return tick, 1
    return -1, 0


def write_fixture(fixture, folder):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "program.hex").write_text("".join("%04x\n" % word for word in fixture["program"]))
    (folder / "host.hex").write_text("".join("%x\n" % word for word in fixture["host"]))
    with (folder / "expected.hex").open("w") as stream:
        for row in fixture["expected"]:
            packed = (row["sample"] << 4) | (row["drive"] << 2) | row["pad"]
            for index, context in enumerate(row["contexts"]):
                packed |= context << (6 + 26 * index)
            stream.write("%x\n" % packed)


def random_fixtures(n, d, latency):
    """Exercise writable action fields beyond the echo firmware."""
    for seed in range(8):
        rng = random.Random(2026092000 + n * 100 + seed)
        program = [rng.randrange(65536) for _ in range(64)]
        mask = rng.randrange(256)
        host = []
        for _ in range(64):
            host.extend([rng.randrange(4)] * rng.randrange(1, 12))
        expected = simulate(host, n, xor=mask, l=latency, d=d, tw=16, program=program)
        yield {"name": "random_program_%d" % seed, "xor": mask, "program": program,
               "host": host, "expected": expected, "n": n, "l": latency,
               "d": d, "tw": 16, "capacity": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tool-bin", type=Path, default=ROOT / "build/tools/oss-cad-suite/bin")
    parser.add_argument("--kernel", choices=KERNELS + ("all",), default="all")
    parser.add_argument("--n", nargs="+", type=int, default=[8, 64])
    parser.add_argument("--fixture", help="only names containing this string")
    parser.add_argument("--output", type=Path, default=ROOT / "results/byte_population_checks.json")
    args = parser.parse_args()
    tools = args.tool_bin.resolve()
    kernels = KERNELS if args.kernel == "all" else (args.kernel,)
    BUILD.mkdir(parents=True, exist_ok=True)
    paths = [Path(__file__), ROOT / "experiments/byte_population_reference.py",
             ROOT / "experiments/test_byte_population_reference.py",
             RTL / "byte_callback.vh", RTL / "byte_population_tb.v"]
    paths += [RTL / (kernel + ".v") for kernel in kernels]
    initial_hashes = {str(p.relative_to(ROOT)): digest(p) for p in paths}
    report = {"scope": "finite digital sampled-pad feedback checks, no analog timing claim",
              "iverilog": run([tools / "iverilog", "-V"]).splitlines()[0],
              "source_sha256": initial_hashes, "tests": []}
    binaries = {}
    for n in args.n:
        # Primary kernel contract, alternate delay, and the mapped wrapper's
        # one sampler plus engine ingestion (effective post-tick D=2).
        for d, latency in ((1, 2), (2, 1), (2, 2)):
            suite = list(fixtures(n, l=latency, d=d))
            if (d, latency) == (1, 2):
                suite.extend(random_fixtures(n, d, latency))
            for fixture in suite:
                if args.fixture and args.fixture not in fixture["name"]:
                    continue
                # Full primary suite; alternate latency checks focus on a
                # clean transfer and a representable divergence/recovery.
                if (d, latency) != (1, 2):
                    selected = ("clean_xor_a5", "partial_diverge_recover") if latency == 1 else (
                        "clean_xor_00", "clean_xor_a5", "cancel_and_recover", "partial_diverge_recover")
                    if fixture["name"] not in selected:
                        continue
                folder = BUILD / ("n%d-d%d-l%d-%s" % (n, d, latency, fixture["name"]))
                write_fixture(fixture, folder)
                for kernel in kernels:
                    extra_capacity = (fixture["name"] == "glitch_diverge_recover" or
                                      (n == 8 and fixture["name"].startswith("random_program_")))
                    capacities = (4, 8) if kernel == "byte_frontier" and extra_capacity else (4,)
                    for capacity in capacities:
                        key = (kernel, n, capacity, fixture["tw"], latency, d)
                        if key not in binaries:
                            binary = BUILD / ("%s-n%d-r%d-tw%d-l%d-d%d.vvp" % key)
                            run([tools / "iverilog", "-g2012", "-I", RTL,
                                 "-s", "tb", "-D", "DUT_MODULE=" + kernel,
                                 "-P", "tb.N=%d" % n, "-P", "tb.R=%d" % capacity,
                                 "-P", "tb.TW=%d" % fixture["tw"],
                                 "-P", "tb.L=%d" % latency, "-P", "tb.D=%d" % d,
                                 "-o", binary, RTL / (kernel + ".v"), RTL / "byte_population_tb.v"])
                            binaries[key] = binary
                        fault_at, fault_kind = first_fault(fixture["expected"], kernel, capacity)
                        outcome = run([tools / "vvp", binaries[key],
                                       "+PROGRAM=" + str(folder / "program.hex"),
                                       "+HOST=" + str(folder / "host.hex"),
                                       "+EXPECTED=" + str(folder / "expected.hex"),
                                       "+TICKS=%d" % len(fixture["host"]),
                                       "+XOR=%d" % fixture["xor"],
                                       "+FAULT_AT=%d" % fault_at,
                                       "+FAULT_KIND=%d" % fault_kind])
                        if not outcome.startswith("PASS "):
                            raise RuntimeError("missing success: " + outcome)
                        valid_ticks = fault_at if fault_at >= 0 else len(fixture["host"])
                        row = {"kernel": kernel, "receivers": n, "fixture": fixture["name"],
                               "region_capacity": capacity if kernel == "byte_frontier" else None,
                               "pool_capacity": 8 if kernel == "byte_interned" else None,
                               "input_delay": d, "output_delay": latency, "timestamp_bits": fixture["tw"],
                               "fixture_ticks": len(fixture["host"]), "valid_ticks_compared": valid_ticks,
                               "context_comparisons": valid_ticks * n,
                               "expected_fault_tick": fault_at, "expected_fault_kind": fault_kind,
                               "peak_reference_regions": max(x["regions"] for x in fixture["expected"]),
                               "peak_reference_contexts": max(len(set(x["contexts"])) for x in fixture["expected"]),
                               "result": outcome}
                        report["tests"].append(row)
                        print("%s N%d R%d %s D%d L%d: %s" %
                              (kernel, n, capacity, fixture["name"], d, latency, outcome), flush=True)
    final_hashes = {str(p.relative_to(ROOT)): digest(p) for p in paths}
    if final_hashes != initial_hashes:
        raise RuntimeError("source changed during checks; rerun on stable files")
    report["total_context_comparisons"] = sum(x["context_comparisons"] for x in report["tests"])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print("Saved " + str(args.output), flush=True)


if __name__ == "__main__":
    main()
