"""Replay a reachable seven-context witness against unchanged R5/P6/P7 kernels.

This is a finite capacity counterexample, not a universal equivalence proof or
an area/power measurement. The independent per-receiver deadline oracle creates
the expected states. The existing file-driven RTL bench checks all contexts,
resolved pins, enabled-program-write rejection, and expected sticky faults.
Only a generated bench copy exposes the interner's existing P parameter.
"""

import argparse
import json
from pathlib import Path

from byte_population_reference import simulate, unpack
from check_byte_population import ROOT, RTL, digest, first_fault, run, write_fixture


HOST_RUNS = ((1, 17), (0, 34), (3, 36), (0, 62), (1, 52))
WORD = 0x1080  # Every accepted transition shifts in data and decrements count.


def context_runs(contexts):
    result = []
    for theta, context in enumerate(contexts, 1):
        if result and result[-1]["context"] == context:
            result[-1]["theta_last"] = theta
        else:
            result.append({"theta_first": theta, "theta_last": theta,
                           "context": context, "context_hex": hex(context),
                           "decoded": unpack(context)})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tool-bin", type=Path,
                        default=ROOT / "build/tools/oss-cad-suite/bin")
    parser.add_argument("--build", type=Path,
                        default=ROOT / "build/frontier-capacity-witness")
    parser.add_argument("--output", type=Path,
                        default=ROOT / "results/frontier_capacity_witness.json")
    args = parser.parse_args()
    folder = args.build.resolve()
    tools = args.tool_bin.resolve()
    sources = [Path(__file__).resolve(), ROOT / "experiments/byte_population_reference.py",
               ROOT / "experiments/check_byte_population.py",
               RTL / "byte_population_tb.v", RTL / "byte_frontier.v",
               RTL / "byte_interned.v", RTL / "byte_callback.vh"]
    initial_hashes = {str(path.relative_to(ROOT)): digest(path) for path in sources}
    host = [release for release, ticks in HOST_RUNS for _ in range(ticks)]
    program = [WORD] * 64
    records = simulate(host, 64, xor=0, l=2, d=2, tw=16, program=program)
    changes = [{"tick": row["tick"], "sample": row["sample"],
                "context_runs": row["regions"],
                "distinct_contexts": len(set(row["contexts"]))}
               for row in records if row["sample_changed"]]
    peak = max(len(set(row["contexts"])) for row in records)
    witness = next(row for row in records if len(set(row["contexts"])) == 7)
    assert peak == 7 and witness["tick"] == 152
    assert len(set(records[151]["contexts"])) == 5
    assert max(change["context_runs"] for change in changes) == 5
    assert not any(row["drive"] or row["fault_time"] for row in records)
    fixture = {"program": program, "host": host, "expected": records}
    write_fixture(fixture, folder)

    # Keep the checked-in testbench and all kernels unchanged. Expose P only
    # in a scratch bench used for interner runs; the frontier uses the original.
    original_bench = (RTL / "byte_population_tb.v").read_text()
    parameter_anchor = "parameter N=8, R=4, TW=16, L=2, D=1, MAX_TICKS=100000;"
    instance_anchor = "#(.N(N),.R(R),.TW(TW),.L(L)) dut("
    assert original_bench.count(parameter_anchor) == 1
    assert original_bench.count(instance_anchor) == 1
    interner_bench = folder / "byte_population_tb_with_pool.v"
    interner_bench.write_text(original_bench.replace(
        parameter_anchor,
        "parameter N=8, R=4, TW=16, L=2, D=1, P=8, MAX_TICKS=100000;")
        .replace(instance_anchor, "#(.N(N),.R(R),.TW(TW),.L(L),.P(P)) dut("))
    outcomes = []
    for kernel, capacity in (("byte_frontier", 5), ("byte_interned", 6),
                             ("byte_interned", 7)):
        ident = kernel + ("-r" if kernel == "byte_frontier" else "-p") + str(capacity)
        binary = folder / (ident + ".vvp")
        bench = RTL / "byte_population_tb.v" if kernel == "byte_frontier" else interner_bench
        command = [tools / "iverilog", "-g2012", "-I", RTL, "-s", "tb",
                   "-D", "DUT_MODULE=" + kernel, "-P", "tb.N=64",
                   "-P", "tb.R=5", "-P", "tb.TW=16", "-P", "tb.L=2",
                   "-P", "tb.D=2"]
        if kernel == "byte_interned":
            command += ["-P", "tb.P=%d" % capacity]
        command += ["-o", binary, RTL / (kernel + ".v"), bench]
        run(command)
        fault_at, fault_kind = first_fault(records, kernel, r=5, p=capacity)
        assert fault_at == (152 if ident == "byte_interned-p6" else -1)
        output = run([tools / "vvp", binary,
                      "+PROGRAM=" + str(folder / "program.hex"),
                      "+HOST=" + str(folder / "host.hex"),
                      "+EXPECTED=" + str(folder / "expected.hex"),
                      "+TICKS=%d" % len(host), "+XOR=0",
                      "+FAULT_AT=%d" % fault_at, "+FAULT_KIND=%d" % fault_kind])
        if not output.startswith("PASS "):
            raise RuntimeError("missing success: " + output)
        outcomes.append({"id": ident, "expected_fault_tick": fault_at,
                         "expected_fault_kind": fault_kind,
                         "valid_ticks_compared": fault_at if fault_at >= 0 else len(host),
                         "result": output})
        print(ident + ": " + output, flush=True)

    final_hashes = {str(path.relative_to(ROOT)): digest(path) for path in sources}
    if initial_hashes != final_hashes:
        raise RuntimeError("source changed during replay; rerun on stable files")
    report = {
        "scope": "Finite N64 D2 L2 TW16 kernel-port capacity witness; no new mapping or physical timing claim",
        "source_sha256": initial_hashes,
        "tools": {"iverilog": run([tools / "iverilog", "-V"]).splitlines()[0]},
        "configuration": {"n": 64, "d": 2, "l": 2, "tw": 16, "xor": 0},
        "program": {"all_64_words": WORD, "hex": hex(WORD),
                    "behavior": "Shift in data, decrement count modulo8, select phase0, retain saved byte and released drives"},
        "host_runs": [{"release": release, "ticks": ticks} for release, ticks in HOST_RUNS],
        "fixture_ticks": len(host), "raw_changes": changes,
        "peak_materialized_runs_at_raw_change": 5,
        "peak_distinct_contexts": peak,
        "witness_tick": witness["tick"],
        "previous_tick_contexts": context_runs(records[witness["tick"] - 1]["contexts"]),
        "witness_contexts": context_runs(witness["contexts"]),
        "rtl_replays": outcomes,
        "bound_argument": [
            "At most R materialized intervals plus two global maturity cuts yield at most min(N,R+2) live context runs between raw changes.",
            "Stored speculative first/second versions are not necessarily live; the interner need not retain them.",
            "The current allocator computes both callback results from old state, releases both outgoing references, then allocates and coalesces both results. Its intermediate occupied sets are subsets of the final live set, so no extra pool slots beyond the live bound are required.",
            "Thus P7 is sufficient for R5's nonoverflowing traces under this fixed-program two-wire contract; this witness proves P6 is not sufficient. This is a code-based argument plus finite replay, not a machine-checked universal equivalence proof."
        ],
        "limitations": [
            "Coverage implication applies to defined fixed firmware/configuration, uniform reset, two global inertial-filter anchors, thresholds1..N, common output delay, and execution before timestamp fault; it does not extend to arbitrary protocol-state machines or per-receiver delays.",
            "The interner can continue on some traces where the frontier faults; fault behavior on those traces is not equivalent.",
            "The kernel debug_region_count signals have different meanings and are not equivalent; the public population_readout wrapper does not expose them.",
            "This replay checks direct kernel debug contexts and resolved pins, not public host-loading/snapshot timing or a mapped netlist.",
            "P7 mapped area, timing, and power cannot be inferred from either the older P6 full-readout results or P8 measurements without readout."
        ],
        "artifacts": {name: {"path": str((folder / name).relative_to(ROOT))
                                  if (folder / name).is_relative_to(ROOT) else str(folder / name),
                              "sha256": digest(folder / name)}
                      for name in ("program.hex", "host.hex", "expected.hex",
                                   "byte_population_tb_with_pool.v")},
        "complete": True,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print("Saved " + str(args.output), flush=True)


if __name__ == "__main__":
    main()
